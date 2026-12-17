from datetime import datetime, timedelta
from django.test import TestCase
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone

from billing.services import calculate_bill, forecast_month
from monitoring.models import Device, Household, Sensor, WaterReading
from monitoring.services.aggregation import liters_between


class CowdBillTests(TestCase):
    """The three worked examples from the paper (business rule 6)."""

    def test_minimum_charge(self):
        self.assertEqual(float(calculate_bill(10)["total"]), 218.40)

    def test_15_cubic_meters(self):
        self.assertEqual(float(calculate_bill(15)["total"]), 371.15)

    def test_27_cubic_meters(self):
        self.assertEqual(float(calculate_bill(27)["total"]), 746.85)

    def test_top_tier(self):
        # 218.40 + 30.55*10 + 31.85*10 + 33.65*10 + 36.00*5
        self.assertEqual(float(calculate_bill(45)["total"]), 1358.90)

    def test_forecast_includes_bill_to_date_using_actual_consumption(self):
        owner = get_user_model().objects.create_user(
            email="billing-owner@example.com", password="test-password")
        household = Household.objects.create(owner=owner, name="Test Home")
        now = timezone.make_aware(datetime(2026, 12, 5, 12))

        with patch("billing.services.liters_between", side_effect=(15000.0, 0.0)):
            result = forecast_month(household, persist=False, now=now)

        self.assertEqual(result["current_bill"], Decimal("371.15"))
        self.assertEqual(
            [row["amount"] for row in result["current_bill_breakdown"]],
            [row["amount"] for row in calculate_bill(15)["breakdown"]],
        )

    def test_forecast_uses_meter_counter_deltas_and_handles_counter_reset(self):
        owner = get_user_model().objects.create_user(
            email="meter-billing-owner@example.com", password="test-password")
        household = Household.objects.create(owner=owner, name="Meter Home")
        device = Device.objects.create(household=household, device_name="Meter")
        sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)
        readings = [
            (datetime(2026, 11, 30, 23, 59), 20000.0, 0.01, 60),
            (datetime(2026, 12, 5, 11, 57), 35000.0, 0.01, 60),
            (datetime(2026, 12, 5, 11, 58), 0.0, 1.0, 60),
            (datetime(2026, 12, 5, 11, 59), 5.0, 0.0, 60),
        ]
        for timestamp, total_liters, flow_rate, interval in readings:
            WaterReading.objects.create(
                sensor=sensor, household=household,
                timestamp=timezone.make_aware(timestamp), water_volume=total_liters,
                flow_rate=flow_rate, sampling_interval=interval)

        result = forecast_month(
            household, persist=False,
            now=timezone.make_aware(datetime(2026, 12, 5, 12)))

        self.assertEqual(result["consumed_to_date"], 15.006)
        self.assertEqual(result["current_bill"], Decimal("371.33"))
        self.assertGreater(result["predicted_bill"], result["current_bill"])

    def test_liters_between_keeps_sensor_counters_and_households_isolated(self):
        owner = get_user_model().objects.create_user(
            email="aggregation-owner@example.com", password="test-password")
        household = Household.objects.create(owner=owner, name="Aggregation Home")
        other_owner = get_user_model().objects.create_user(
            email="aggregation-other@example.com", password="test-password")
        other_household = Household.objects.create(owner=other_owner, name="Other Home")
        start = timezone.make_aware(datetime(2026, 12, 5, 12))
        end = start + timedelta(minutes=1)

        def create_flow_sensor(home, name):
            device = Device(household=home, device_name=name)
            device.generate_key()
            device.save()
            return Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)

        sensor_one = create_flow_sensor(household, "Meter 1")
        sensor_two = create_flow_sensor(household, "Meter 2")
        other_sensor = create_flow_sensor(other_household, "Other meter")

        readings = [
            (sensor_one, start - timedelta(seconds=5), 100.0, 0.0, 5),
            (sensor_one, start, 105.0, 1.0, 60),
            (sensor_one, start + timedelta(seconds=5), 2.0, 2.0, 60),
            (sensor_one, start + timedelta(seconds=10), 5.0, 0.0, 60),
            (sensor_two, start, 0.0, 6.0, 10),
            (sensor_two, start + timedelta(seconds=5), 5.0, 1.0, 60),
            (other_sensor, start - timedelta(seconds=5), 10000.0, 0.0, 5),
            (other_sensor, start, 20000.0, 0.0, 60),
        ]
        WaterReading.objects.bulk_create([
            WaterReading(
                sensor=sensor, household=sensor.device.household, timestamp=timestamp,
                water_volume=volume, flow_rate=flow, sampling_interval=interval)
            for sensor, timestamp, volume, flow, interval in readings
        ])

        self.assertAlmostEqual(liters_between(household, start, end), 16.0)
        self.assertEqual(liters_between(household, end, end + timedelta(minutes=1)), 0.0)

    def test_forecast_flags_pressure_drop_without_changing_volume_based_bill(self):
        owner = get_user_model().objects.create_user(
            email="pressure-billing-owner@example.com", password="test-password")
        household = Household.objects.create(owner=owner, name="Pressure Home")
        device = Device.objects.create(household=household, device_name="Meter")
        sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)
        now = timezone.make_aware(datetime(2026, 12, 5, 12))
        readings = [
            (datetime(2026, 12, 5, 9, 0), 100.0),
            (datetime(2026, 12, 5, 9, 30), 100.0),
            (datetime(2026, 12, 5, 10, 50), 100.0),
            (datetime(2026, 12, 5, 11, 15), 80.0),
            (datetime(2026, 12, 5, 11, 35), 80.0),
            (datetime(2026, 12, 5, 11, 55), 80.0),
        ]
        for index, (timestamp, pressure) in enumerate(readings):
            WaterReading.objects.create(
                sensor=sensor, household=household,
                timestamp=timezone.make_aware(timestamp), flow_rate=1.0,
                sampling_interval=60, water_volume=float(index),
                pressure_level=pressure)

        result = forecast_month(household, persist=False, now=now)

        self.assertEqual(result["pressure_signal"], {
            "possible_leak": True, "drop_percent": 20.0})
        self.assertEqual(result["current_bill"], Decimal("218.40"))
        self.assertEqual(result["predicted_bill"], Decimal("218.40"))

    def test_zero_decimal_and_every_tier_boundary(self):
        cases = {
            0: Decimal("218.40"),
            9.99: Decimal("218.40"),
            10: Decimal("218.40"),
            10.01: Decimal("218.7055").quantize(Decimal("0.01")),
            11: Decimal("248.95"),
            20: Decimal("523.90"),
            20.01: Decimal("524.2185").quantize(Decimal("0.01")),
            30: Decimal("842.40"),
            30.01: Decimal("842.7365").quantize(Decimal("0.01")),
            40: Decimal("1178.90"),
            40.01: Decimal("1179.26"),
            45: Decimal("1358.90"),
        }
        for volume, expected in cases.items():
            with self.subTest(volume=volume):
                actual = calculate_bill(volume)["total"]
                self.assertEqual(actual, expected)

    def test_admin_can_update_cowd_rates_and_non_admin_is_forbidden(self):
        from rest_framework.test import APIClient

        User = get_user_model()
        homeowner = User.objects.create_user(email="user@example.com", password="password123456")
        admin = User.objects.create_superuser(email="admin@example.com", password="password123456")

        payload = {
            "name": "COWD 2027 Residential (1/2 inch)",
            "minimum_volume": "10.00",
            "minimum_charge": "230.00",
            "tiers": [
                {"lower_bound": "10.00", "upper_bound": "20.00", "rate_per_cubic_meter": "32.00"},
                {"lower_bound": "20.00", "upper_bound": None, "rate_per_cubic_meter": "35.00"},
            ],
        }

        client = APIClient()
        client.force_authenticate(user=homeowner)
        forbidden = client.put("/api/billing/rates/", payload, format="json")
        self.assertEqual(forbidden.status_code, 403)

        client.force_authenticate(user=admin)
        updated = client.put("/api/billing/rates/", payload, format="json")
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data["minimum_charge"], "230.00")
        self.assertEqual(calculate_bill(10)["total"], Decimal("230.00"))
        self.assertEqual(calculate_bill(15)["total"], Decimal("390.00"))
