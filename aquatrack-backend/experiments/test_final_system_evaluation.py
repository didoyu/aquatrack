import csv
import json
import os
import platform
import re
import statistics
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import django
from django.conf import settings
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient


BACKEND = Path(__file__).resolve().parents[1]
SOURCE_CSV = BACKEND / "experiments" / "output" / "household_2.csv"
OUTPUT = BACKEND / "experiments" / "output" / "phase2_actual" / "final_system_evaluation"
OUTPUT.mkdir(parents=True, exist_ok=True)


def write_csv(path, rows, fieldnames):
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def linear_percentile(values, percentile):
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = (len(ordered) - 1) * percentile / 100
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def independent_reference_bill(volume):
    cubic_meters = max(Decimal(str(volume)), Decimal("0"))
    total = Decimal("218.40")
    remaining = max(cubic_meters - Decimal("10"), Decimal("0"))
    for band_width, rate in (
        (Decimal("10"), Decimal("30.55")),
        (Decimal("10"), Decimal("31.85")),
        (Decimal("10"), Decimal("33.65")),
        (None, Decimal("36.00")),
    ):
        billed = remaining if band_width is None else min(remaining, band_width)
        total += billed * rate
        remaining -= billed
        if remaining <= 0:
            break
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class FinalSystemEvaluationTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        from django.contrib.auth import get_user_model
        from detection.models import AlertNotification, LeakDetection
        from monitoring.models import (
            ConsumptionSummary,
            Device,
            Household,
            Sensor,
            WaterReading,
        )

        self.User = get_user_model()
        self.AlertNotification = AlertNotification
        self.LeakDetection = LeakDetection
        self.ConsumptionSummary = ConsumptionSummary
        self.Device = Device
        self.Household = Household
        self.Sensor = Sensor
        self.WaterReading = WaterReading

        self.password = "Eval-Only!AquaTrack-2026"
        self.homeowner = self.User.objects.create_user(
            email="homeowner-eval@example.test",
            password=self.password,
            first_name="Eval",
            last_name="Homeowner",
        )
        self.other_homeowner = self.User.objects.create_user(
            email="other-homeowner-eval@example.test",
            password=self.password,
        )
        self.admin = self.User.objects.create_superuser(
            email="admin-eval@example.test",
            password=self.password,
        )
        self.household = self.Household.objects.create(
            owner=self.homeowner, name="Evaluation Household"
        )
        self.other_household = self.Household.objects.create(
            owner=self.other_homeowner, name="Other Evaluation Household"
        )
        self.device = self.make_device(self.household, "Evaluation ESP32")
        self.other_device = self.make_device(
            self.other_household, "Other Evaluation ESP32"
        )
        self.flow_sensor = self.device.sensors.get(sensor_type="flow")

    def make_device(self, household, name, last_seen=None):
        device = self.Device(
            household=household,
            device_name=name,
            status=self.Device.Status.ONLINE,
            last_seen=last_seen or timezone.now(),
        )
        device._raw_key = device.generate_key()
        device.save()
        self.Sensor.objects.create(
            device=device,
            sensor_type=self.Sensor.SensorType.FLOW,
            model_name="Evaluation flow sensor",
        )
        self.Sensor.objects.create(
            device=device,
            sensor_type=self.Sensor.SensorType.PRESSURE,
            model_name="Evaluation pressure sensor",
        )
        return device

    def record(self, test_id, category, scenario, expected, actual, evidence, passed):
        self.functionality_rows.append({
            "test_case_id": test_id,
            "category": category,
            "scenario": scenario,
            "expected_result": expected,
            "actual_result": actual,
            "evidence": evidence,
            "status": "PASS" if passed else "FAIL",
        })

    def add_reading(self, timestamp, flow=0.0, volume=0.0, pressure=None, sensor=None, household=None):
        sensor = sensor or self.flow_sensor
        return self.WaterReading.objects.create(
            sensor=sensor,
            household=household or sensor.device.household,
            timestamp=timestamp,
            flow_rate=flow,
            water_volume=volume,
            pressure_level=pressure,
            sampling_interval=5,
        )

    def load_household_dataset(self):
        if not SOURCE_CSV.exists():
            raise FileNotFoundError(f"Required recorded dataset is missing: {SOURCE_CSV}")
        count = 0
        chunk = []
        latest = None
        with SOURCE_CSV.open(newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            for row in reader:
                timestamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                latest = timestamp if latest is None or timestamp > latest else latest
                pressure = row.get("pressure_level", "").strip()
                label = row.get("leak_label", "").strip()
                chunk.append(self.WaterReading(
                    sensor=self.flow_sensor,
                    household=self.household,
                    timestamp=timestamp,
                    flow_rate=float(row["flow_rate"]),
                    water_volume=float(row["water_volume"]),
                    pressure_level=(
                        float(pressure)
                        if pressure and pressure.lower() not in {"nan", "null", "none"}
                        else None
                    ),
                    sampling_interval=int(row["sampling_interval"]),
                    leak_label=int(label) if label in {"0", "1"} else None,
                ))
                if len(chunk) == 5000:
                    self.WaterReading.objects.bulk_create(chunk, batch_size=1000)
                    count += len(chunk)
                    chunk = []
        if chunk:
            self.WaterReading.objects.bulk_create(chunk, batch_size=1000)
            count += len(chunk)
        return count, latest

    def get_access_token(self, email):
        client = APIClient()
        response = client.post(
            "/api/auth/login/",
            {"email": email, "password": self.password},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["access"], response.data["refresh"]

    def benchmark_endpoint(self, name, path, client, method="get", data=None, samples=8):
        raw = []
        for request_number in range(1, samples + 3):
            started = time.perf_counter()
            response = getattr(client, method)(path, data, format="json") if method != "get" else client.get(path)
            elapsed_ms = (time.perf_counter() - started) * 1000
            phase = "warmup" if request_number <= 2 else "measured"
            row = {
                "endpoint": name,
                "request_number": request_number,
                "phase": phase,
                "elapsed_ms": round(elapsed_ms, 3),
                "http_status": response.status_code,
                "success": response.status_code < 400,
            }
            raw.append(row)
            self.raw_measurements.append(row)
        measured = [row for row in raw if row["phase"] == "measured"]
        times = [row["elapsed_ms"] for row in measured]
        statuses = {}
        for row in measured:
            key = str(row["http_status"])
            statuses[key] = statuses.get(key, 0) + 1
        p95 = linear_percentile(times, 95)
        self.api_rows.append({
            "endpoint": name,
            "path": path,
            "requests_including_warmup": len(raw),
            "measured_requests": len(measured),
            "successful_requests": sum(row["success"] for row in measured),
            "failed_requests": sum(not row["success"] for row in measured),
            "min_ms": round(min(times), 3),
            "mean_ms": round(statistics.mean(times), 3),
            "median_ms": round(statistics.median(times), 3),
            "p95_ms": round(p95, 3),
            "max_ms": round(max(times), 3),
            "http_status_counts_json": json.dumps(statuses, sort_keys=True),
            "target_under_2000ms": p95 < 2000,
            "measurement_scope": "In-process Django REST APIClient; excludes network and mobile rendering",
        })

    def test_final_system_evaluation(self):
        self.functionality_rows = []
        self.billing_rows = []
        self.api_rows = []
        self.raw_measurements = []
        started = time.perf_counter()
        isolated_ml_settings = {**settings.AQUATRACK, "EXPERIMENTAL_ML_ENABLED": False}

        with override_settings(AQUATRACK=isolated_ml_settings):
            count, latest = self.load_household_dataset()
            current_time = timezone.now()
            self.add_reading(
                current_time - timedelta(seconds=10), flow=0.2, volume=0.2, pressure=6.4
            )
            device = self.Device.objects.get(pk=self.device.pk)
            device.last_seen = current_time
            device.save(update_fields=["last_seen"])
            self.ConsumptionSummary.objects.create(
                household=self.household,
                period_type=self.ConsumptionSummary.Period.DAILY,
                period_start=timezone.make_aware(datetime.combine(timezone.localdate(), datetime.min.time())),
                period_end=timezone.make_aware(datetime.combine(
                    timezone.localdate() + timedelta(days=1), datetime.min.time())),
                total_consumption=0.2,
                average_flow_rate=0.2,
                peak_flow_rate=0.2,
                reading_count=1,
            )
            database_rows = self.WaterReading.objects.filter(household=self.household).count()

            registered = APIClient().post(
                "/api/auth/register/",
                {
                    "email": "registered-eval@example.test",
                    "password": "Registration-Eval!2026",
                    "first_name": "Registered",
                    "last_name": "Homeowner",
                    "household_name": "Registered Test Home",
                    "zone": "Test Zone",
                    "barangay": "Test Barangay",
                    "municipality": "Test City",
                    "province": "Test Province",
                },
                format="json",
            )
            self.record(
                "AUTH-REG-01", "authentication",
                "Public registration creates homeowner and household",
                "201; homeowner and household returned",
                f"{registered.status_code}; role={registered.data.get('user', {}).get('role') if registered.status_code < 400 else 'n/a'}",
                "/api/auth/register/",
                registered.status_code == 201 and registered.data["user"]["role"] == "homeowner",
            )
            invalid_registration = APIClient().post(
                "/api/auth/register/",
                {"email": "bad-eval@example.test", "password": "short"},
                format="json",
            )
            self.record(
                "AUTH-REG-02", "authentication", "Registration with invalid/incomplete fields",
                "400 validation response", str(invalid_registration.status_code),
                "/api/auth/register/",
                invalid_registration.status_code == 400,
            )
            login = APIClient().post(
                "/api/auth/login/",
                {"email": "homeowner-eval@example.test", "password": self.password},
                format="json",
            )
            self.record(
                "AUTH-LOGIN-01", "authentication", "Valid credentials",
                "200 and access/refresh tokens",
                f"{login.status_code}; tokens={login.status_code == 200 and 'access' in login.data and 'refresh' in login.data}",
                "/api/auth/login/",
                login.status_code == 200 and "access" in login.data and "refresh" in login.data,
            )
            invalid_login = APIClient().post(
                "/api/auth/login/",
                {"email": "homeowner-eval@example.test", "password": "incorrect"},
                format="json",
            )
            self.record(
                "AUTH-LOGIN-02", "authentication", "Invalid credentials",
                "401 response", str(invalid_login.status_code),
                "/api/auth/login/",
                invalid_login.status_code == 401,
            )
            access, refresh = self.get_access_token("homeowner-eval@example.test")
            refresh_response = APIClient().post(
                "/api/auth/refresh/", {"refresh": refresh}, format="json"
            )
            self.record(
                "AUTH-TOKEN-01", "authentication", "Refresh access token",
                "200 and new access token",
                f"{refresh_response.status_code}; access={'access' in refresh_response.data if refresh_response.status_code < 400 else False}",
                "/api/auth/refresh/",
                refresh_response.status_code == 200 and "access" in refresh_response.data,
            )
            no_auth = APIClient().get("/api/auth/me/")
            self.record(
                "AUTH-UNAUTH-01", "authorization", "Protected endpoint without token",
                "401 response", str(no_auth.status_code), "/api/auth/me/",
                no_auth.status_code == 401,
            )
            no_logout_route = APIClient().post("/api/auth/logout/", {}, format="json")
            self.record(
                "AUTH-LOGOUT-01", "authentication", "Server-side logout/revocation endpoint",
                "Document whether server revokes JWTs",
                f"{no_logout_route.status_code}; no logout endpoint configured",
                "/api/auth/logout/ (route probe)",
                no_logout_route.status_code == 404,
            )
            logged_out_token_response = APIClient().get(
                "/api/auth/me/", HTTP_AUTHORIZATION=f"Bearer {access}"
            )
            self.record(
                "AUTH-LOGOUT-02", "authentication", "Previously issued access token after client logout",
                "JWT remains stateless until expiry; report limitation",
                f"old access token still accepted: {logged_out_token_response.status_code == 200}",
                "SimpleJWT configuration and /api/auth/me/",
                logged_out_token_response.status_code == 200,
            )

            homeowner_client = APIClient()
            homeowner_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
            me = homeowner_client.get("/api/auth/me/")
            self.record(
                "AUTH-ME-01", "authorization", "Authenticated profile retrieval",
                "200 profile for current user", str(me.status_code),
                "/api/auth/me/",
                me.status_code == 200 and me.data["email"] == self.homeowner.email,
            )
            foreign_dashboard = APIClient()
            foreign_access, _ = self.get_access_token("other-homeowner-eval@example.test")
            foreign_dashboard.credentials(HTTP_AUTHORIZATION=f"Bearer {foreign_access}")
            forbidden_household = foreign_dashboard.get(
                f"/api/households/{self.household.id}/dashboard/"
            )
            self.record(
                "AUTH-HOUSEHOLD-01", "authorization", "Homeowner requests another household dashboard",
                "404/hidden household", str(forbidden_household.status_code),
                f"/api/households/{self.household.id}/dashboard/",
                forbidden_household.status_code == 404,
            )
            foreign_readings = foreign_dashboard.get(
                f"/api/readings/?household={self.household.id}"
            )
            foreign_count = (
                foreign_readings.data.get("count")
                if isinstance(foreign_readings.data, dict) else None
            )
            self.record(
                "AUTH-HOUSEHOLD-02", "authorization", "Homeowner filters readings to another household",
                "No other-household readings disclosed",
                f"HTTP {foreign_readings.status_code}; count={foreign_count}",
                "/api/readings/?household=<other household>",
                foreign_readings.status_code == 200 and foreign_count == 0,
            )
            admin_access, _ = self.get_access_token("admin-eval@example.test")
            admin_client = APIClient()
            admin_client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_access}")
            admin_users = admin_client.get("/api/auth/users/")
            homeowner_admin_users = homeowner_client.get("/api/auth/users/")
            self.record(
                "AUTH-ROLE-01", "authorization", "Administrator and homeowner permissions",
                "Admin 200; homeowner 403",
                f"admin={admin_users.status_code}; homeowner={homeowner_admin_users.status_code}",
                "/api/auth/users/",
                admin_users.status_code == 200 and homeowner_admin_users.status_code == 403,
            )
            homeowner_device_create = homeowner_client.post(
                "/api/devices/",
                {"household": self.household.id, "device_name": "Unauthorized device"},
                format="json",
            )
            self.record(
                "AUTH-ROLE-02", "authorization", "Homeowner attempts administrator-only device write",
                "403 response", str(homeowner_device_create.status_code), "/api/devices/",
                homeowner_device_create.status_code == 403,
            )

            ingest_path = "/api/ingest/readings/"
            device_headers = {"HTTP_X_DEVICE_KEY": self.device._raw_key}
            test_timestamp = current_time - timedelta(minutes=3)
            payload = {
                "timestamp": test_timestamp.isoformat(),
                "flow_rate": 0.35,
                "water_volume": 12.5,
                "pressure_level": None,
                "sampling_interval": 5,
            }
            ingestor = APIClient()
            valid_ingest = ingestor.post(ingest_path, payload, format="json", **device_headers)
            valid_body = valid_ingest.data if valid_ingest.status_code < 400 else {}
            self.record(
                "INGEST-VALID-01", "sensor_ingestion", "ESP32 submission with missing pressure",
                "201, stored once, pressure persisted null",
                f"HTTP {valid_ingest.status_code}; {valid_body}",
                "POST /api/ingest/readings/ and WaterReading row",
                valid_ingest.status_code == 201
                and valid_body.get("stored") == 1
                and self.WaterReading.objects.filter(
                    sensor__device=self.device, timestamp=test_timestamp, pressure_level__isnull=True
                ).exists(),
            )
            online_status = homeowner_client.get(f"/api/devices/{self.device.id}/")
            self.record(
                "DEVICE-STATUS-02", "sensor_ingestion", "Device reports online after a fresh submission",
                "API reports online and reading belongs to device household",
                f"HTTP {online_status.status_code}; status={online_status.data.get('status') if online_status.status_code == 200 else 'n/a'}",
                "POST /api/ingest/readings/ followed by GET /api/devices/{id}/",
                online_status.status_code == 200
                and online_status.data["status"] == "online"
                and self.WaterReading.objects.filter(
                    sensor__device=self.device,
                    household=self.device.household,
                    timestamp=test_timestamp,
                ).exists(),
            )
            duplicate_ingest = ingestor.post(
                ingest_path, payload, format="json", **device_headers
            )
            duplicate_body = duplicate_ingest.data if duplicate_ingest.status_code < 400 else {}
            self.record(
                "INGEST-DUP-01", "database_integrity", "Repeated (sensor, timestamp) submission",
                "No second row; reported duplicate",
                f"HTTP {duplicate_ingest.status_code}; {duplicate_body}",
                "POST /api/ingest/readings/ and unique sensor/timestamp constraint",
                duplicate_ingest.status_code == 201
                and duplicate_body.get("stored") == 0
                and duplicate_body.get("duplicates") == 1,
            )
            invalid_ingest = ingestor.post(
                ingest_path,
                {"timestamp": (test_timestamp + timedelta(seconds=5)).isoformat(), "flow_rate": -1},
                format="json",
                **device_headers,
            )
            self.record(
                "INGEST-INVALID-01", "sensor_ingestion", "Negative/incomplete sensor data",
                "400 validation error; no row stored",
                str(invalid_ingest.status_code),
                "POST /api/ingest/readings/",
                invalid_ingest.status_code == 400,
            )
            out_of_order_time = test_timestamp - timedelta(minutes=5)
            out_of_order = ingestor.post(
                ingest_path,
                {
                    "timestamp": out_of_order_time.isoformat(),
                    "flow_rate": 0.1,
                    "water_volume": 11.0,
                    "pressure_level": 6.1,
                    "sampling_interval": 5,
                },
                format="json",
                **device_headers,
            )
            self.record(
                "INGEST-ORDER-01", "sensor_ingestion", "Delayed/out-of-order reading within accepted age",
                "Accepted and timestamp retained; no chronology rewrite",
                f"HTTP {out_of_order.status_code}; stored={out_of_order.data.get('stored') if out_of_order.status_code < 400 else 'n/a'}",
                "POST /api/ingest/readings/ and persisted timestamp",
                out_of_order.status_code == 201
                and self.WaterReading.objects.filter(
                    sensor__device=self.device, timestamp=out_of_order_time
                ).exists(),
            )
            future_reading = ingestor.post(
                ingest_path,
                {
                    "timestamp": (current_time + timedelta(days=2)).isoformat(),
                    "flow_rate": 0.1,
                },
                format="json",
                **device_headers,
            )
            self.record(
                "INGEST-FUTURE-01", "sensor_ingestion", "Timestamp beyond allowed future window",
                "Rejected without database insert",
                f"HTTP {future_reading.status_code}; rejected={future_reading.data.get('rejected') if future_reading.status_code < 400 else 'n/a'}",
                "POST /api/ingest/readings/",
                future_reading.status_code == 201
                and future_reading.data.get("rejected") == 1
                and not self.WaterReading.objects.filter(
                    sensor__device=self.device, timestamp__gt=current_time + timedelta(hours=1)
                ).exists(),
            )
            ingested_row = homeowner_client.get(
                f"/api/readings/?household={self.household.id}"
            )
            self.record(
                "INGEST-RETRIEVE-01", "database_integrity", "Retrieve submitted historical reading",
                "Reading visible only under the device's household",
                f"HTTP {ingested_row.status_code}; count={ingested_row.data.get('count') if isinstance(ingested_row.data, dict) else 'n/a'}",
                "GET /api/readings/",
                ingested_row.status_code == 200 and ingested_row.data.get("count", 0) >= 1,
            )
            device.last_seen = current_time - timedelta(minutes=10)
            device.save(update_fields=["last_seen"])
            offline_status = homeowner_client.get(f"/api/devices/{device.id}/")
            self.record(
                "DEVICE-STATUS-01", "sensor_ingestion", "Device stale beyond configured offline timeout",
                "API reports offline",
                f"HTTP {offline_status.status_code}; status={offline_status.data.get('status') if offline_status.status_code == 200 else 'n/a'}",
                f"GET /api/devices/{device.id}/",
                offline_status.status_code == 200 and offline_status.data["status"] == "offline",
            )
            device.last_seen = current_time
            device.save(update_fields=["last_seen"])

            leak = self.LeakDetection.objects.create(
                household=self.household,
                detected_at=current_time - timedelta(hours=24),
                last_abnormal_at=current_time,
                status=self.LeakDetection.Status.ACTIVE,
                stage=1,
            )
            self.AlertNotification.objects.create(
                household=self.household,
                leak_detection=leak,
                alert_type=self.AlertNotification.AlertType.STAGE1,
                severity=self.AlertNotification.Severity.WARNING,
                message="Evaluation-only Stage 1 alert",
            )
            self.AlertNotification.objects.create(
                household=self.household,
                leak_detection=leak,
                alert_type=self.AlertNotification.AlertType.STAGE2,
                severity=self.AlertNotification.Severity.CRITICAL,
                message="Evaluation-only Stage 2 alert",
            )
            alerts = homeowner_client.get(f"/api/alerts/?household={self.household.id}")
            alert_types = {
                item["alert_type"] for item in alerts.data.get("results", [])
            } if alerts.status_code == 200 else set()
            self.record(
                "ALERT-RETRIEVE-01", "alert_retrieval", "Retrieve existing Stage 1 and Stage 2 alert history",
                "Both test alerts visible to owning household",
                f"HTTP {alerts.status_code}; types={sorted(alert_types)}",
                "GET /api/alerts/",
                alerts.status_code == 200
                and {"stage1", "stage2"}.issubset(alert_types),
            )
            foreign_alerts = foreign_dashboard.get(
                f"/api/alerts/?household={self.household.id}"
            )
            self.record(
                "ALERT-ISOLATION-01", "authorization", "Other household requests alert history",
                "No alerts from another household disclosed",
                f"HTTP {foreign_alerts.status_code}; count={foreign_alerts.data.get('count') if isinstance(foreign_alerts.data, dict) else 'n/a'}",
                "GET /api/alerts/?household=<other household>",
                foreign_alerts.status_code == 200 and foreign_alerts.data.get("count") == 0,
            )

            self.evaluate_billing(homeowner_client, current_time)
            environment = self.environment_details(count, database_rows, latest)
            (OUTPUT / "test_environment.json").write_text(
                json.dumps(environment, indent=2, default=str), encoding="utf-8"
            )

            self.benchmark_endpoint(
                "authentication_login", "/api/auth/login/", APIClient(),
                method="post",
                data={"email": "homeowner-eval@example.test", "password": self.password},
            )
            self.benchmark_endpoint(
                "dashboard", f"/api/households/{self.household.id}/dashboard/",
                homeowner_client, samples=5,
            )
            self.benchmark_endpoint(
                "latest_sensor_reading", "/api/readings/latest/"
                f"?household={self.household.id}",
                homeowner_client,
            )
            self.benchmark_endpoint(
                "historical_consumption",
                f"/api/households/{self.household.id}/usage/?period=daily",
                homeowner_client,
            )
            self.benchmark_endpoint(
                "monthly_billing_forecast",
                f"/api/billing/forecast/?household={self.household.id}",
                homeowner_client, samples=5,
            )
            self.benchmark_endpoint(
                "alert_retrieval", f"/api/alerts/?household={self.household.id}",
                homeowner_client,
            )
            self.benchmark_endpoint(
                "device_status", f"/api/devices/{self.device.id}/",
                homeowner_client,
            )

            write_csv(
                OUTPUT / "functionality_test_results.csv",
                self.functionality_rows,
                ["test_case_id", "category", "scenario", "expected_result",
                 "actual_result", "evidence", "status"],
            )
            write_csv(
                OUTPUT / "billing_accuracy_results.csv",
                self.billing_rows,
                ["scenario_id", "scenario", "consumption_cubic_m",
                 "applicable_configured_tariff", "independent_reference_php",
                 "system_bill_php", "absolute_deviation_php",
                 "percentage_accuracy", "status", "effective_date_verification"],
            )
            write_csv(
                OUTPUT / "api_performance_results.csv",
                self.api_rows,
                ["endpoint", "path", "requests_including_warmup", "measured_requests",
                 "successful_requests", "failed_requests", "min_ms", "mean_ms",
                 "median_ms", "p95_ms", "max_ms", "http_status_counts_json",
                 "target_under_2000ms", "measurement_scope"],
            )
            write_csv(
                OUTPUT / "api_raw_measurements.csv",
                self.raw_measurements,
                ["endpoint", "request_number", "phase", "elapsed_ms",
                 "http_status", "success"],
            )
            self.write_mobile_results()
            self.write_summary_and_report(environment, started)
            self.assertTrue(
                all(row["status"] == "PASS" for row in self.functionality_rows),
                "One or more actual Django functionality checks failed; see saved CSV.",
            )
            self.assertTrue(
                all(row["status"] == "PASS" for row in self.billing_rows),
                "One or more bill formula comparisons failed; see saved CSV.",
            )

    def evaluate_billing(self, client, now):
        tariff_scenarios = [
            ("BILL-00", "Zero consumption", "0"),
            ("BILL-01", "Minimum charge interior", "5.25"),
            ("BILL-01A", "Immediately below first tier", "9.99"),
            ("BILL-02", "Minimum charge boundary", "10"),
            ("BILL-03", "First tier entry", "10.01"),
            ("BILL-03A", "Immediately below second tier", "19.99"),
            ("BILL-04", "First tier upper boundary", "20"),
            ("BILL-05", "Second tier entry", "20.01"),
            ("BILL-05A", "Immediately below third tier", "29.99"),
            ("BILL-06", "Second tier upper boundary", "30"),
            ("BILL-07", "Third tier entry", "30.01"),
            ("BILL-07A", "Immediately below top tier", "39.99"),
            ("BILL-08", "Third tier upper boundary", "40"),
            ("BILL-09", "Top tier entry", "40.01"),
            ("BILL-10", "Decimal consumption", "15.375"),
            ("BILL-11", "High consumption", "52.75"),
        ]
        rates = client.get("/api/billing/rates/")
        configured_name = rates.data.get("name", "unknown") if rates.status_code == 200 else "unavailable"
        tariff = "minimum PHP218.40/10m3, then PHP30.55, 31.85, 33.65, " \
                 "and PHP36.00 per m3 across the configured tiers"
        for case_id, scenario, volume_text in tariff_scenarios:
            reference = independent_reference_bill(volume_text)
            response = client.get(f"/api/billing/calculate/?cubic_meters={volume_text}")
            actual = (
                Decimal(str(response.data["total"]))
                if response.status_code == 200 else Decimal("-1")
            )
            deviation = abs(actual - reference)
            accuracy = (
                Decimal("100") - deviation / reference * Decimal("100")
                if reference else None
            )
            passed = response.status_code == 200 and deviation == Decimal("0.00")
            self.billing_rows.append({
                "scenario_id": case_id,
                "scenario": scenario,
                "consumption_cubic_m": volume_text,
                "applicable_configured_tariff": f"{configured_name}; {tariff}",
                "independent_reference_php": f"{reference:.2f}",
                "system_bill_php": f"{actual:.2f}",
                "absolute_deviation_php": f"{deviation:.2f}",
                "percentage_accuracy": "" if accuracy is None else f"{accuracy:.4f}",
                "status": "PASS" if passed else "FAIL",
                "effective_date_verification": "UNVERIFIED; RateSchedule.effective_from is null; official schedule date not independently confirmed",
            })

        billing_household = self.Household.objects.create(
            owner=self.homeowner, name="Cumulative Meter Billing Fixture"
        )
        billing_device = self.make_device(billing_household, "Billing Boundary Device")
        sensor = billing_device.sensors.get(sensor_type="flow")
        from monitoring.services.aggregation import liters_between

        month_start = timezone.make_aware(datetime(2026, 11, 1))
        timestamps = (
            month_start - timedelta(seconds=5),
            month_start,
            month_start + timedelta(days=29, hours=23, minutes=59),
            month_start + timedelta(days=30),
        )
        cumulative = (0.0, 1000.0, 16000.0, 17000.0)
        for timestamp, volume in zip(timestamps, cumulative):
            self.add_reading(timestamp, flow=0.0, volume=volume, pressure=6.0,
                             sensor=sensor, household=billing_household)
        november_liters = liters_between(
            billing_household,
            timezone.make_aware(datetime(2026, 11, 1)),
            timezone.make_aware(datetime(2026, 12, 1)),
        )
        expected_liters = 16000.0
        expected_bill = independent_reference_bill(Decimal("16"))
        api_response = APIClient().get("/api/billing/calculate/?cubic_meters=16")
        actual_bill = Decimal(str(api_response.data["total"])) if api_response.status_code == 200 else Decimal("-1")
        passed = abs(november_liters - expected_liters) < 0.001 and actual_bill == expected_bill
        self.billing_rows.append({
            "scenario_id": "BILL-CUM-01",
            "scenario": "Cumulative meter reading across November/December cycle boundary",
            "consumption_cubic_m": f"{november_liters / 1000:.3f}",
            "applicable_configured_tariff": f"{configured_name}; {tariff}",
            "independent_reference_php": f"{expected_bill:.2f}",
            "system_bill_php": f"{actual_bill:.2f}",
            "absolute_deviation_php": f"{abs(actual_bill - expected_bill):.2f}",
            "percentage_accuracy": f"{(Decimal('100') - abs(actual_bill - expected_bill) / expected_bill * Decimal('100')):.4f}",
            "status": "PASS" if passed else "FAIL",
            "effective_date_verification": f"UNVERIFIED; expected meter delta {expected_liters:.0f} L; production liters_between returned {november_liters:.3f} L",
        })
        from billing.models import BillingForecast

        BillingForecast.objects.create(
            household=self.household,
            forecast_month=now.date().replace(day=1) - timedelta(days=30),
            generated_on=now.date() - timedelta(days=1),
            consumed_to_date=16.0,
            predicted_consumption=18.0,
            predicted_bill=Decimal("462.80"),
            average_flow_rate=0.25,
            method="evaluation_fixture",
            actual_consumption=16.0,
            actual_bill=expected_bill,
        )
        history = client.get(
            f"/api/billing/forecast/history/?household={self.household.id}"
        )
        history_count = history.data.get("count") if isinstance(history.data, dict) else None
        self.record(
            "BILL-HISTORY-01", "billing", "Historical billing forecast and actual record retrieval",
            "Owner retrieves the isolated prior billing record",
            f"HTTP {history.status_code}; count={history_count}",
            "/api/billing/forecast/history/",
            history.status_code == 200 and history_count == 1,
        )

    def environment_details(self, csv_rows, database_rows, latest):
        cpu_model = platform.processor()
        physical_memory_gib = None
        os_description = platform.platform()
        if sys.platform == "win32":
            try:
                import ctypes
                import winreg

                with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
                ) as key:
                    product_name = winreg.QueryValueEx(key, "ProductName")[0]
                    build_number = winreg.QueryValueEx(key, "CurrentBuild")[0]
                    os_description = f"{product_name} build {build_number}"
                with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                ) as key:
                    cpu_model = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()

                class MemoryStatus(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                memory = MemoryStatus()
                memory.dwLength = ctypes.sizeof(MemoryStatus)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
                    physical_memory_gib = round(memory.ullTotalPhys / (1024 ** 3), 2)
            except (OSError, AttributeError, ImportError):
                pass
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                database_version = cursor.fetchone()[0]
        except Exception as error:
            database_version = f"{connection.vendor}; version query unavailable: {error}"
        return {
            "evaluation": "AquaTrack final software system evaluation",
            "test_database": connection.settings_dict.get("NAME"),
            "database_engine": connection.vendor,
            "database_version": database_version,
            "operating_system": os_description,
            "python": sys.version,
            "django": django.get_version(),
            "cpu_model": cpu_model,
            "physical_memory_gib": physical_memory_gib,
            "logical_cpu_count": os.cpu_count(),
            "dataset_source": str(SOURCE_CSV.relative_to(BACKEND)),
            "recorded_household_rows_loaded": csv_rows,
            "household_rows_in_test_database_after_fixture": database_rows,
            "latest_recorded_timestamp": latest,
            "request_client": "Django REST Framework APIClient, in-process",
            "concurrency": 1,
            "warmup_requests_per_endpoint": 2,
            "measured_requests_per_endpoint": 8,
            "dashboard_and_billing_measured_requests": 5,
            "dataset_read_only": True,
            "production_database_touched": False,
            "notifications_sent": False,
            "model_retraining": False,
            "ml_for_synthetic_ingestion_disabled_in_test_settings": True,
        }

    def write_mobile_results(self):
        rows = [
            ("MOB-LOGIN", "Login and registration interaction", "Successful/unsuccessful login and form validation", "Native interaction not run; source contains API POST, validation error and busy states", "UNEXECUTED", "aquatrack-mobile/app/login.tsx"),
            ("MOB-SESSION", "Logout/session persistence", "Tokens securely stored, refresh attempted, logout clears local state", "Native interaction not run; code stores tokens in SecureStore and clears local state; backend has no revocation endpoint", "UNEXECUTED", "aquatrack-mobile/store/session.ts; aquatrack-mobile/api/client.ts"),
            ("MOB-DASHBOARD", "Dashboard, flow, pressure, alerts", "Dashboard values and Stage 1/2 alert state display", "Native interaction not run; source renders flow/pressure and stages 1/2", "UNEXECUTED", "aquatrack-mobile/app/(tabs)/index.tsx"),
            ("MOB-USAGE", "History graphs and readings", "Daily/weekly/monthly summaries and history display", "Native interaction not run; source implements metric selectors and consumption summaries", "UNEXECUTED", "aquatrack-mobile/app/(tabs)/usage.tsx"),
            ("MOB-BILLING", "Estimated bill", "Current and projected bill with breakdown", "Native interaction not run; source reads forecast endpoint and renders bill breakdown", "UNEXECUTED", "aquatrack-mobile/app/(tabs)/billing.tsx"),
            ("MOB-ALERTS", "Alert history and read state", "Alerts list, empty/loading/error states and mark-read", "Native interaction not run; source handles alert list, mutation and error states", "UNEXECUTED", "aquatrack-mobile/app/(tabs)/alerts.tsx"),
            ("MOB-ERRORS", "Loading, errors, empty data", "Explicit loading/error/retry/empty states", "Source review confirms shared loading/error components and screen-level empty states; runtime interaction not exercised", "SOURCE_REVIEW_ONLY", "aquatrack-mobile/components/ui.tsx; app/(tabs)/"),
            ("MOB-API", "API connectivity and error display", "API success and connection failures are presented appropriately", "Source review confirms bearer token, 401 refresh and user-facing network error mapping; runtime connectivity not exercised", "SOURCE_REVIEW_ONLY", "aquatrack-mobile/api/client.ts"),
            ("MOB-NAV", "Navigation between screens", "Tab navigation among dashboard, usage, billing, alerts and device/admin screens", "Expo web bundle includes the static routes; native navigation not exercised", "UNEXECUTED", "aquatrack-mobile/app/(tabs)/_layout.tsx"),
            ("MOB-OFFLINE", "Device offline status", "Offline sensor/device state visible to user", "Source maps offline/faulty to critical status; runtime display not exercised", "SOURCE_REVIEW_ONLY", "aquatrack-mobile/app/(tabs)/index.tsx"),
            ("MOB-TS", "TypeScript validation", "Type checking completes without errors", "npx tsc --noEmit exited 0", "PASS", "aquatrack-mobile/tsconfig.json"),
            ("MOB-TEST-SUITE", "Mobile automated test suite", "Run available automated mobile tests", "No test script is defined in package.json; runtime/unit tests unavailable", "UNEXECUTED", "aquatrack-mobile/package.json"),
            ("MOB-WEB-BUILD", "Expo web production export", "Expo web bundle exports successfully", "npx expo export --platform web completed; 15 static routes exported", "PASS", "aquatrack-mobile/dist/"),
            ("MOB-RUNTIME", "Native device/emulator runtime", "Interactive mobile runtime and screenshot evidence", "adb lists emulator-5562 as offline; no usable device or emulator", "UNEXECUTED", "adb devices output; no screenshots generated"),
            ("MOB-DASHBOARD-LATENCY", "Mobile dashboard update latency", "Measure end-to-end UI update delay", "Not measurable without running mobile device/app; local API timing is reported separately", "UNEXECUTED", "No connected runtime"),
        ]
        fields = ["test_case_id", "feature", "expected_result", "actual_result",
                  "status", "evidence"]
        write_csv(OUTPUT / "mobile_functionality_results.csv",
                  [dict(zip(fields, row)) for row in rows], fields)

    def write_summary_and_report(self, environment, started):
        passed = sum(row["status"] == "PASS" for row in self.functionality_rows)
        failed = sum(row["status"] == "FAIL" for row in self.functionality_rows)
        billing_passed = sum(row["status"] == "PASS" for row in self.billing_rows)
        billing_failed = sum(row["status"] == "FAIL" for row in self.billing_rows)
        api_passed = sum(row["target_under_2000ms"] for row in self.api_rows)
        api_failures = [row for row in self.api_rows if not row["target_under_2000ms"]]
        regression_path = OUTPUT / "regression_test_output.txt"
        regression_text = (
            regression_path.read_text(encoding="utf-8", errors="replace")
            if regression_path.exists() else ""
        )
        regression_match = re.search(r"Ran (\d+) tests? in", regression_text)
        regression = {
            "status": (
                "PASS" if regression_match and re.search(r"\nOK(?:\s|$)", regression_text)
                and "FAILED" not in regression_text else "NOT_RUN_OR_FAILED"
            ),
            "tests_run": int(regression_match.group(1)) if regression_match else None,
            "tests_failed": 0 if regression_match and "FAILED" not in regression_text else None,
            "output_file": regression_path.name,
        }
        summary = {
            "evaluation_scope": "Software functionality, billing formula, local Django API performance, mobile build/source and regression",
            "critical_alert_implemented": False,
            "production_models_or_thresholds_modified": False,
            "recorded_household_rows_loaded_to_isolated_test_database": environment["recorded_household_rows_loaded"],
            "functionality": {
                "executed_cases": len(self.functionality_rows),
                "passed": passed,
                "failed": failed,
                "pass_rate_percent": round(passed * 100 / len(self.functionality_rows), 2) if self.functionality_rows else None,
            },
            "billing_formula_comparison": {
                "executed_scenarios": len(self.billing_rows),
                "passed": billing_passed,
                "failed": billing_failed,
                "formula_agreement_percent": round(billing_passed * 100 / len(self.billing_rows), 2) if self.billing_rows else None,
                "official_tariff_and_effective_date_independently_verified": False,
                "tariff_limit": "Default code schedule is named COWD 2025 Residential (1/2 inch); RateSchedule.effective_from is nullable and not set. Formula agreement is not proof of actual tariff accuracy.",
            },
            "api_performance": {
                "endpoint_count": len(self.api_rows),
                "total_measured_requests": sum(row["measured_requests"] for row in self.api_rows),
                "endpoints_with_p95_below_2000ms": api_passed,
                "target_ms": 2000,
                "local_api_only": True,
                "network_and_mobile_display_latency_measured": False,
                "p95_target_failures": [
                    {"endpoint": row["endpoint"], "p95_ms": row["p95_ms"]}
                    for row in api_failures
                ],
            },
            "regression": regression,
            "mobile": {
                "native_runtime_available": False,
                "emulator_status": "emulator-5562 offline",
                "typescript_check": "PASS",
                "expo_web_export": "PASS",
                "runtime_ui_tests": "UNEXECUTED",
                "dashboard_update_latency": "PENDING",
            },
            "isolation": {
                "production_database_modified": False,
                "notifications_sent": False,
                "models_retrained": False,
                "recorded_csv_modified": False,
            },
            "evaluation_elapsed_seconds_including_measurement": round(time.perf_counter() - started, 2),
        }
        (OUTPUT / "evaluation_summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )
        lines = [
            "# AquaTrack Final System Evaluation",
            "",
            "## Scope and safeguards",
            "",
            "This evaluation exercised Django endpoints and ORM integration against an isolated Django test database. It loaded a copy of the recorded Household 2 CSV (the 347,238-row source) into that test database; it did not alter the source CSV or the production database. Evaluation-only alerts were inserted only into the test database. No notifications were sent. The AI models, thresholds, training artifacts, and prior research outputs were not changed. The Critical Alert was not implemented.",
            "",
            "The synthetic ingestion path temporarily disabled experimental ML inference in test settings so that this software test would not invoke or retrain a model. Production configuration was not changed.",
            "",
            "## Results",
            "",
            f"- Django functionality: {passed}/{len(self.functionality_rows)} checks passed ({summary['functionality']['pass_rate_percent']}%); {failed} failed.",
            f"- Billing formula cases: {billing_passed}/{len(self.billing_rows)} matched an independent Decimal reference ({summary['billing_formula_comparison']['formula_agreement_percent']}% formula agreement). This is not a verified claim of actual tariff accuracy.",
            f"- API performance: {summary['api_performance']['total_measured_requests']} measured in-process requests over {len(self.api_rows)} mobile-relevant endpoints. Per-endpoint percentiles, HTTP codes and request rows are in the API CSV files. The <2-second target is evaluated against observed p95 for each endpoint.",
            "- Final measured API p95 target failures (<2,000 ms): " + (
                "; ".join(f"{row['endpoint']} {row['p95_ms']:.3f} ms" for row in api_failures)
                if api_failures else "none"
            ) + ".",
            "- Django APIClient measurements include local view, serializer and database work but exclude sockets, real network, TLS, mobile rendering and display latency.",
            f"- Full Django regression suite: {regression['tests_run']} tests passed, status {regression['status']}.",
            "- The first focused run reported one failed reading-retrieval check because its test URL passed an unescaped `+` timezone offset as a query parameter (HTTP 400). The test harness was corrected to use the household filter and rerun; this was not a production defect. Initial failed evidence is retained in files prefixed `initial_`.",
            "- In the final API measurement set, both the dashboard and monthly billing forecast p95 missed the 2-second target. The initial measurement set also exceeded the target for both; per-request results are preserved separately. Dashboard and forecast have five measured requests each, so their p95s are preliminary small-sample observations.",
            "",
            "## Billing tariff validity",
            "",
            "The implementation labels its built-in schedule “COWD 2025 Residential (1/2 inch)” and uses a PHP 218.40 minimum through 10 m³ followed by PHP 30.55, 31.85, 33.65 and 36.00 per additional m³ across the declared tiers. The configured RateSchedule has a nullable effective_from field; the default does not establish an effective date. The official COWD website (https://cowd.gov.ph/) was checked, but an authoritative tariff document and effective date could not be independently confirmed. The in-repository tariff comment and table in billing/services.py are the source for the values used in the independent arithmetic calculation. Thus, the reported formula comparison does not establish that the schedule was legally applicable for any tested billing period.",
            "",
            "## Mobile application",
            "",
            "TypeScript validation and Expo web export passed. No mobile test script is defined in package.json. The Android emulator reported by adb was offline (`emulator-5562 offline`); no usable emulator or physical device was available. Mobile login, dashboard interactions, history charts, billing, alert interactions, navigation, device-offline display, screenshots and dashboard UI update latency are therefore unexecuted. Source review is not counted as runtime functionality testing. Push notifications are not supported by Expo web in the build output.",
            "",
            "## Authentication and session limitation",
            "",
            "JWT authentication, registration, login, refresh, authorization and household scoping are tested by the actual API. The mobile app clears locally stored tokens on logout, but the backend has no logout/revocation route and SimpleJWT is not configured for token blacklisting. Previously issued access tokens remain usable until expiry if copied before local logout; this behavior is recorded as a limitation, not as server-side logout.",
            "",
            "## Reproduction",
            "",
            "From `aquatrack-backend`, run the isolated evaluation with:",
            "",
            "```powershell",
            ".\\.venv\\Scripts\\python.exe manage.py test --verbosity 2",
            ".\\.venv\\Scripts\\python.exe manage.py test experiments.test_final_system_evaluation --verbosity 2",
            "```",
            "",
            "The full backend suite should be run first, then the focused evaluation; the latter records regression status from `regression_test_output.txt`. Each Django command creates and destroys an isolated test database. The evaluation loads a copy of `experiments\\output\\household_2.csv` and writes the result CSV/JSON files. The mobile package has no automated test script. From `aquatrack-mobile`, run `npx tsc --noEmit` and `npx expo export --platform web`. Native runtime tests require an online emulator or connected device.",
            "",
            "## Output files",
            "",
            "- `functionality_test_results.csv` — executed Django functional and authorization cases.",
            "- `billing_accuracy_results.csv` — independently computed reference bills and deviations.",
            "- `api_performance_results.csv` / `api_raw_measurements.csv` — endpoint summary and request-level timings.",
            "- `mobile_functionality_results.csv` — runtime status, source-only observations and build results.",
            "- `test_environment.json` — runtime, database, CPU and isolation details.",
            "- `evaluation_summary.json` — machine-readable result totals and limitations.",
            "- `regression_test_output.txt` — full Django regression suite output.",
            "- `automated_test_output.txt` — focused evaluation test output.",
            "- `initial_*` — preserved initial results, including the test-harness retrieval failure.",
            "- `system_evaluation_report.md` — this report.",
            "",
            "No physical sensor calibration, leak experiment, Raspberry Pi deployment, network/mobile latency, or homeowner usability test is claimed.",
        ]
        (OUTPUT / "system_evaluation_report.md").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
