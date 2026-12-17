from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import ConsumptionSummary, Device, Household, Sensor, SystemLog, WaterReading
from .services.ingest import touch_device


class RolePermissionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.homeowner = User.objects.create_user(email="home@example.com", password="test-password")
        self.household = Household.objects.create(owner=self.homeowner, name="Home")
        self.other_user = User.objects.create_user(
            email="other@example.com", password="test-password", role="maintenance")
        self.other_household = Household.objects.create(owner=self.other_user, name="Other home")
        self.legacy_admin = User.objects.create_user(
            email="legacy-admin@example.com", password="test-password", role="admin")
        self.legacy_admin_household = Household.objects.create(owner=self.legacy_admin, name="Legacy admin home")
        self.superuser = User.objects.create_superuser(email="admin@example.com", password="test-password")
        self.client = APIClient()

    def test_homeowner_is_limited_to_own_household_and_cannot_administer(self):
        self.client.force_authenticate(self.homeowner)

        response = self.client.get("/api/households/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.data["results"]], [self.household.id])
        self.assertFalse(self.client.get("/api/auth/me/").data["is_superuser"])
        self.assertEqual(self.client.post("/api/households/", {"name": "Another"}).status_code, 403)
        self.assertEqual(self.client.get("/api/logs/").status_code, 403)
        self.assertEqual(self.client.get("/api/ml/evaluations/").status_code, 403)

    def test_non_superuser_role_labels_do_not_grant_admin_access(self):
        for user, household in (
            (self.other_user, self.other_household),
            (self.legacy_admin, self.legacy_admin_household),
        ):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user)
                response = self.client.get("/api/households/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual([item["id"] for item in response.data["results"]], [household.id])
                self.assertEqual(self.client.get("/api/logs/").status_code, 403)

    def test_superuser_can_access_global_households_and_create_devices(self):
        self.client.force_authenticate(self.superuser)

        response = self.client.get("/api/households/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 3)
        self.assertTrue(self.client.get("/api/auth/me/").data["is_superuser"])
        device_response = self.client.post(
            "/api/devices/", {"household": self.household.id, "device_name": "ESP32"})
        self.assertEqual(device_response.status_code, 201)
        self.assertTrue(device_response.data["api_key"])

    def test_reading_filter_rejects_sql_injection_like_household_value(self):
        self.client.force_authenticate(self.homeowner)

        response = self.client.get("/api/readings/?household=1%20OR%201%3D1")

        self.assertEqual(response.status_code, 400)

    def test_django_admin_rejects_staff_who_are_not_superusers(self):
        self.other_user.is_staff = True
        self.other_user.save(update_fields=["is_staff"])

        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get("/admin/").status_code, 302)

        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get("/admin/").status_code, 200)


class DeviceStatusTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(email="device-owner@example.com", password="test-password")
        self.household = Household.objects.create(owner=self.user, name="Device home")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def make_stale_online_device(self):
        device = Device(
            household=self.household,
            device_name="ESP32",
            status=Device.Status.ONLINE,
            last_seen=timezone.now() - timedelta(
                minutes=settings.AQUATRACK["DEVICE_OFFLINE_MINUTES"] + 1),
        )
        device.generate_key()
        device.save()
        return device

    def test_stale_device_is_reported_offline_in_api_and_dashboard(self):
        device = self.make_stale_online_device()

        device_response = self.client.get(f"/api/devices/?household={self.household.id}")
        dashboard_response = self.client.get(f"/api/households/{self.household.id}/dashboard/")

        self.assertEqual(device_response.data["results"][0]["status"], Device.Status.OFFLINE)
        self.assertEqual(dashboard_response.data["devices"][0]["status"], Device.Status.OFFLINE)
        device.refresh_from_db()
        self.assertEqual(device.status, Device.Status.ONLINE)

    def test_stale_device_is_marked_online_when_sensor_reports_again(self):
        device = self.make_stale_online_device()

        touch_device(device)

        device.refresh_from_db()
        self.assertEqual(device.status, Device.Status.ONLINE)
        self.assertLess(
            timezone.now() - device.last_seen,
            timedelta(minutes=settings.AQUATRACK["DEVICE_OFFLINE_MINUTES"]),
        )

    def test_sensor_connection_status_uses_recent_data_and_pressure_faults(self):
        device = Device.objects.create(
            household=self.household,
            device_name="ESP32 with sensors",
            status=Device.Status.ONLINE,
            last_seen=timezone.now(),
        )
        flow_sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)
        pressure_sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.PRESSURE)
        self.assertEqual(flow_sensor.connection_status, Sensor.Status.FAULTY)
        self.assertEqual(pressure_sensor.connection_status, Sensor.Status.FAULTY)

        now = timezone.now()
        for seconds_ago in range(3):
            WaterReading.objects.create(
                sensor=flow_sensor,
                household=self.household,
                timestamp=now - timedelta(seconds=seconds_ago * 5),
                flow_rate=0,
                sampling_interval=5,
                pressure_level=None,
            )

        self.assertEqual(flow_sensor.connection_status, Device.Status.ONLINE)
        self.assertEqual(pressure_sensor.connection_status, Sensor.Status.FAULTY)

        device_response = self.client.get(f"/api/devices/?household={self.household.id}")
        dashboard_response = self.client.get(f"/api/households/{self.household.id}/dashboard/")
        device_sensor_statuses = {
            sensor["sensor_type"]: sensor["connection_status"]
            for sensor in device_response.data["results"][0]["sensors"]
        }
        dashboard_sensor_statuses = {
            sensor["sensor_type"]: sensor["connection_status"]
            for sensor in dashboard_response.data["devices"][0]["sensors"]
        }
        self.assertEqual(device_sensor_statuses[Sensor.SensorType.PRESSURE], Sensor.Status.FAULTY)
        self.assertEqual(dashboard_sensor_statuses[Sensor.SensorType.PRESSURE], Sensor.Status.FAULTY)

        device.last_seen = now - timedelta(
            minutes=settings.AQUATRACK["DEVICE_OFFLINE_MINUTES"] + 1)
        device.save(update_fields=["last_seen"])
        self.assertEqual(flow_sensor.connection_status, Device.Status.OFFLINE)
        self.assertEqual(pressure_sensor.connection_status, Device.Status.OFFLINE)

    def test_fresh_sensor_readings_are_online_even_when_flow_is_zero(self):
        device = Device.objects.create(
            household=self.household,
            device_name="ESP32 only",
            status=Device.Status.ONLINE,
            last_seen=timezone.now(),
        )
        flow_sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)
        pressure_sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.PRESSURE)
        WaterReading.objects.create(
            sensor=flow_sensor,
            household=self.household,
            timestamp=timezone.now(),
            flow_rate=0,
            pressure_level=6.5,
            pressure_pin_voltage_v=2.1,
            pressure_sensor_voltage_v=3.15,
            flow_pulse_count=0,
            sampling_interval=5,
        )

        self.assertEqual(flow_sensor.connection_status, Device.Status.ONLINE)
        self.assertEqual(pressure_sensor.connection_status, Device.Status.ONLINE)

        response = self.client.get(f"/api/households/{self.household.id}/dashboard/")
        statuses = {
            sensor["sensor_type"]: sensor["connection_status"]
            for sensor in response.data["devices"][0]["sensors"]
        }
        self.assertEqual(statuses[Sensor.SensorType.FLOW], Device.Status.ONLINE)
        self.assertEqual(statuses[Sensor.SensorType.PRESSURE], Device.Status.ONLINE)

    def test_dashboard_returns_zero_flow_and_pressure_when_readings_are_stale_or_future(self):
        device = Device.objects.create(
            household=self.household,
            device_name="ESP32 offline",
            status=Device.Status.OFFLINE,
            last_seen=timezone.now() - timedelta(hours=2),
        )
        flow_sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)
        now = timezone.now()
        WaterReading.objects.create(
            sensor=flow_sensor,
            household=self.household,
            timestamp=now - timedelta(minutes=settings.AQUATRACK["DEVICE_OFFLINE_MINUTES"] + 5),
            flow_rate=6.2,
            pressure_level=38.0,
            water_volume=120.0,
            sampling_interval=5,
        )
        WaterReading.objects.create(
            sensor=flow_sensor,
            household=self.household,
            timestamp=now + timedelta(days=5),
            flow_rate=9.9,
            pressure_level=45.0,
            water_volume=999.0,
            sampling_interval=5,
        )

        response = self.client.get(f"/api/households/{self.household.id}/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["current_flow_rate"], 0.0)
        self.assertEqual(response.data["current_pressure"], 0.0)
        self.assertEqual(response.data["current_water_volume_liters"], 120.0)


class MonthlyMetricsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.homeowner = User.objects.create_user(email="metrics@example.com", password="test-password")
        self.household = Household.objects.create(owner=self.homeowner, name="Metrics home")
        self.device = Device(household=self.household, device_name="Metrics sensor")
        self.device.generate_key()
        self.device.save()
        self.sensor = Sensor.objects.create(device=self.device, sensor_type=Sensor.SensorType.FLOW)
        self.client = APIClient()
        self.client.force_authenticate(self.homeowner)

    def test_monthly_metrics_include_total_flow_pressure_and_estimated_bill(self):
        timestamp = timezone.now()
        WaterReading.objects.create(
            sensor=self.sensor, household=self.household, timestamp=timestamp,
            flow_rate=6, sampling_interval=30, pressure_level=30)
        WaterReading.objects.create(
            sensor=self.sensor, household=self.household, timestamp=timestamp - timedelta(minutes=1),
            flow_rate=3, sampling_interval=60, pressure_level=42)

        response = self.client.get(f"/api/households/{self.household.id}/monthly-metrics/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        metric = response.data[0]
        self.assertEqual(metric["total_consumption_liters"], 6)
        self.assertEqual(metric["average_flow_rate_lpm"], 4.5)
        self.assertEqual(metric["average_pressure_psi"], 36)
        self.assertEqual(metric["estimated_bill_php"], 218.4)
        self.assertEqual(metric["reading_count"], 2)

    def test_monthly_bill_uses_cumulative_meter_volume(self):
        timestamp = timezone.now()
        WaterReading.objects.create(
            sensor=self.sensor, household=self.household, timestamp=timestamp - timedelta(minutes=1),
            flow_rate=0.01, sampling_interval=60, water_volume=0)
        WaterReading.objects.create(
            sensor=self.sensor, household=self.household, timestamp=timestamp,
            flow_rate=0.01, sampling_interval=60, water_volume=15000)

        response = self.client.get(f"/api/households/{self.household.id}/monthly-metrics/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["total_consumption_liters"], 15000.01)
        self.assertEqual(response.data[0]["estimated_bill_php"], 371.15)

    def test_monthly_metrics_can_include_historical_months_in_date_range(self):
        timezone_info = timezone.get_current_timezone()
        WaterReading.objects.create(
            sensor=self.sensor, household=self.household,
            timestamp=timezone.make_aware(datetime(2024, 3, 12, 9), timezone_info),
            flow_rate=4, sampling_interval=60, pressure_level=35)

        response = self.client.get(
            f"/api/households/{self.household.id}/monthly-metrics/",
            {"start_date": "2024-03-01", "end_date": "2024-03-31"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["month"], "2024-03-01")
        self.assertEqual(response.data[0]["total_consumption_liters"], 4)
        self.assertEqual(response.data[0]["average_flow_rate_lpm"], 4)
        self.assertEqual(response.data[0]["average_pressure_psi"], 35)

    def test_monthly_metrics_reject_reversed_date_range(self):
        response = self.client.get(
            f"/api/households/{self.household.id}/monthly-metrics/",
            {"start_date": "2024-04-01", "end_date": "2024-03-31"})

        self.assertEqual(response.status_code, 400)

    def test_usage_can_filter_historical_summaries_by_inclusive_dates(self):
        timezone_info = timezone.get_current_timezone()
        for day, liters in ((6, 100), (7, 200), (8, 300)):
            start = timezone.make_aware(datetime(2026, 1, day), timezone_info)
            ConsumptionSummary.objects.create(
                household=self.household, period_type="daily", period_start=start,
                period_end=start + timedelta(days=1), total_consumption=liters)

        response = self.client.get(
            f"/api/households/{self.household.id}/usage/",
            {"period": "daily", "start_date": "2026-01-06", "end_date": "2026-01-07"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["total_consumption"] for row in response.data], [100, 200])

    def test_usage_rejects_reversed_date_range(self):
        response = self.client.get(
            f"/api/households/{self.household.id}/usage/",
            {"start_date": "2026-01-07", "end_date": "2026-01-06"})

        self.assertEqual(response.status_code, 400)

    def test_hourly_usage_returns_day_buckets_and_excludes_other_dates(self):
        timezone_info = timezone.get_current_timezone()
        for timestamp, flow_rate, interval in (
            (datetime(2026, 1, 6, 9, 15), 6, 30),
            (datetime(2026, 1, 6, 9, 45), 3, 60),
            (datetime(2026, 1, 7, 9, 15), 60, 60),
        ):
            WaterReading.objects.create(
                sensor=self.sensor, household=self.household,
                timestamp=timezone.make_aware(timestamp, timezone_info),
                flow_rate=flow_rate, sampling_interval=interval)

        response = self.client.get(
            f"/api/households/{self.household.id}/hourly-usage/",
            {"date": "2026-01-06"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 24)
        self.assertEqual(response.data[9], {
            "hour": "09:00", "total_consumption_liters": 6})
        self.assertEqual(response.data[10]["total_consumption_liters"], 0)

    def test_metric_usage_returns_selected_daily_and_hourly_metric(self):
        timezone_info = timezone.get_current_timezone()
        for timestamp, flow_rate, interval, pressure in (
            (datetime(2026, 1, 6, 9, 15), 6, 30, 30),
            (datetime(2026, 1, 6, 10, 15), 3, 60, 42),
        ):
            WaterReading.objects.create(
                sensor=self.sensor, household=self.household,
                timestamp=timezone.make_aware(timestamp, timezone_info),
                flow_rate=flow_rate, sampling_interval=interval, pressure_level=pressure)

        daily = self.client.get(
            f"/api/households/{self.household.id}/metric-usage/",
            {"month": "2026-01", "metric": "flow"})
        hourly = self.client.get(
            f"/api/households/{self.household.id}/metric-usage/",
            {"month": "2026-01", "metric": "pressure", "date": "2026-01-06"})
        billing = self.client.get(
            f"/api/households/{self.household.id}/metric-usage/",
            {"month": "2026-01", "metric": "billing"})

        self.assertEqual(daily.status_code, 200)
        self.assertEqual(daily.data[5], {"label": "2026-01-06", "value": 4.5})
        self.assertEqual(hourly.status_code, 200)
        self.assertEqual(hourly.data[9], {"label": "09:00", "value": 30})
        self.assertEqual(hourly.data[10], {"label": "10:00", "value": 42})
        self.assertEqual(billing.status_code, 200)
        self.assertEqual(billing.data[5]["value"], 218.4)


class ESP32IngestTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.homeowner = User.objects.create_user(email="esp@example.com", password="test-password")
        self.household = Household.objects.create(owner=self.homeowner, name="ESP Home")
        self.superuser = User.objects.create_superuser(email="esp-admin@example.com", password="test-password")
        self.client = APIClient()

        self.client.force_authenticate(self.superuser)
        res = self.client.post("/api/devices/", {"household": self.household.id, "device_name": "ESP32-01"})
        self.assertEqual(res.status_code, 201)
        self.device_id = res.data["id"]
        self.device_key = res.data["api_key"]
        self.client.force_authenticate(None)

    def test_heartbeat_ingest_and_live_dashboard_readings(self):
        hb = self.client.post(
            "/api/ingest/heartbeat/",
            {"firmware_version": "1.0.0"},
            format="json",
            HTTP_X_DEVICE_KEY=self.device_key,
        )
        self.assertEqual(hb.status_code, 200)

        ingest = self.client.post(
            "/api/ingest/readings/",
            {"flow_rate": 4.5, "water_volume": 0.375, "pressure_level": 42.5,
             "pressure_pin_voltage_v": 2.2, "pressure_sensor_voltage_v": 3.3,
             "flow_pulse_count": 15, "wifi_rssi_dbm": -55, "uptime_seconds": 12345,
             "sampling_interval": 5, "edge_flag": False},
            format="json",
            HTTP_X_DEVICE_KEY=self.device_key,
        )
        self.assertEqual(ingest.status_code, 201)
        self.assertEqual(ingest.data["stored"], 1)

        self.client.force_authenticate(self.homeowner)
        dash = self.client.get(f"/api/households/{self.household.id}/dashboard/")
        self.assertEqual(dash.status_code, 200)
        self.assertEqual(dash.data["current_flow_rate"], 4.5)
        self.assertEqual(dash.data["current_water_volume_liters"], 0.375)
        self.assertEqual(dash.data["today_consumption_liters"], 0.38)
        self.assertEqual(float(dash.data["current_bill"]), 218.4)
        self.assertEqual(float(dash.data["projected_bill"]), 218.4)
        self.assertEqual(dash.data["minimum_charge_volume_cubic_meters"], 10.0)
        self.assertEqual(dash.data["devices"][0]["status"], "online")
        devices = self.client.get("/api/devices/")
        telemetry = devices.data["results"][0]["latest_telemetry"]
        self.assertEqual(telemetry["pressure_pin_voltage_v"], 2.2)
        self.assertEqual(telemetry["pressure_sensor_voltage_v"], 3.3)
        self.assertEqual(telemetry["flow_pulse_count"], 15)
        self.assertEqual(telemetry["wifi_rssi_dbm"], -55)
        self.assertEqual(telemetry["uptime_seconds"], 12345)
        self.assertTrue(SystemLog.objects.filter(
            device_id=self.device_id,
            source="device",
            message="ESP32-01 is back online.",
        ).exists())
        sensor_logs = SystemLog.objects.filter(
            device_id=self.device_id, source="sensor", level=SystemLog.Level.INFO)
        self.assertEqual(sensor_logs.count(), 2)
        self.assertEqual(
            set(sensor_logs.values_list("message", flat=True)),
            {
                "Flow (YF-S201) on ESP32-01 is receiving fresh telemetry.",
                "Pressure (DFRobot Gravity) on ESP32-01 is receiving fresh telemetry.",
            },
        )

        self.client.force_authenticate(None)
        followup = self.client.post(
            "/api/ingest/readings/",
            {"flow_rate": 4.5, "water_volume": 0.4, "pressure_level": 42.6,
             "sampling_interval": 5, "edge_flag": False},
            format="json",
            HTTP_X_DEVICE_KEY=self.device_key,
        )
        self.assertEqual(followup.status_code, 201)
        self.assertEqual(sensor_logs.count(), 2)

        self.client.force_authenticate(self.homeowner)
        readings = self.client.get(f"/api/readings/?household={self.household.id}")
        self.assertEqual(readings.status_code, 200)
        self.assertEqual(readings.data["results"][0]["flow_rate"], 4.5)
        self.assertEqual(readings.data["results"][0]["pressure_level"], 42.6)