import csv
import json
import os
import re
import statistics
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone as datetime_timezone
from pathlib import Path
from unittest.mock import patch

from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.core.serializers.json import DjangoJSONEncoder
from rest_framework.test import APIClient


BACKEND = Path(__file__).resolve().parents[1]
SOURCE_CSV = BACKEND / "experiments" / "output" / "household_2.csv"
OUTPUT = BACKEND / "experiments" / "output" / "phase2_actual" / "api_optimization"
OUTPUT.mkdir(parents=True, exist_ok=True)
FIXED_NOW = datetime(2026, 12, 8, 18, 40, tzinfo=datetime_timezone.utc)
WARMUP_REQUESTS = 10
MEASURED_REQUESTS = 50
PHASE = os.getenv("API_OPTIMIZATION_PHASE", "before").strip().lower()


def percentile(values, percentile_value):
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = (len(ordered) - 1) * percentile_value / 100
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def json_snapshot(data, endpoint):
    normalized = json.loads(json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True))
    if endpoint == "authentication_login":
        normalized["access"] = "[token]"
        normalized["refresh"] = "[token]"
        normalized["user"]["date_joined"] = "[timestamp]"
    return normalized


def normalize_sql(sql):
    sql = re.sub(r"'(?:''|[^'])*'", "'?'", sql)
    sql = re.sub(r"\b\d+(?:\.\d+)?\b", "?", sql)
    return " ".join(sql.split())


def write_rows(path, rows, columns):
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


class ApiOptimizationBenchmarks(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if PHASE not in {"before", "after"}:
            raise AssertionError("API_OPTIMIZATION_PHASE must be before or after")
        from django.contrib.auth import get_user_model
        from detection.models import AlertNotification, LeakDetection
        from monitoring.models import ConsumptionSummary, Device, Household, Sensor, WaterReading

        self.User = get_user_model()
        self.AlertNotification = AlertNotification
        self.LeakDetection = LeakDetection
        self.ConsumptionSummary = ConsumptionSummary
        self.Device = Device
        self.Household = Household
        self.Sensor = Sensor
        self.WaterReading = WaterReading
        self.password = "Api-Optimization!Test-2026"
        with patch("django.utils.timezone.now", return_value=FIXED_NOW):
            self.user = self.User.objects.create_user(
                email="api-opt-homeowner@example.test",
                password=self.password,
                first_name="API",
                last_name="Optimization",
            )
            self.admin = self.User.objects.create_superuser(
                email="api-opt-admin@example.test",
                password=self.password,
            )
            self.household = self.Household.objects.create(
                owner=self.user,
                name="API Optimization Fixture",
            )
            self.device = self.create_device(self.household, "Optimization ESP32")
            self.flow_sensor = self.device.sensors.get(sensor_type="flow")

    def create_device(self, household, name):
        device = self.Device(
            household=household,
            device_name=name,
            status=self.Device.Status.ONLINE,
            last_seen=FIXED_NOW,
        )
        device._raw_key = device.generate_key()
        device.save()
        self.Sensor.objects.create(
            device=device,
            sensor_type=self.Sensor.SensorType.FLOW,
            model_name="YF-S201",
        )
        self.Sensor.objects.create(
            device=device,
            sensor_type=self.Sensor.SensorType.PRESSURE,
            model_name="DFRobot Gravity",
        )
        return device

    def load_recorded_household(self):
        count = 0
        batch = []
        with SOURCE_CSV.open(newline="", encoding="utf-8-sig") as file:
            for row in csv.DictReader(file):
                pressure = row.get("pressure_level", "").strip()
                batch.append(self.WaterReading(
                    sensor=self.flow_sensor,
                    household=self.household,
                    timestamp=datetime.fromisoformat(
                        row["timestamp"].replace("Z", "+00:00")
                    ),
                    flow_rate=float(row["flow_rate"]),
                    water_volume=float(row["water_volume"]),
                    pressure_level=(
                        float(pressure)
                        if pressure and pressure.lower() not in {"nan", "null", "none"}
                        else None
                    ),
                    sampling_interval=int(row["sampling_interval"]),
                ))
                if len(batch) == 5000:
                    self.WaterReading.objects.bulk_create(batch, batch_size=1000)
                    count += len(batch)
                    batch = []
        if batch:
            self.WaterReading.objects.bulk_create(batch, batch_size=1000)
            count += len(batch)
        if count != 347238:
            raise AssertionError(f"Expected 347238 recorded readings; loaded {count}")
        return count

    def create_benchmark_fixture(self):
        reading = self.WaterReading.objects.create(
            sensor=self.flow_sensor,
            household=self.household,
            timestamp=FIXED_NOW - timedelta(seconds=5),
            flow_rate=0.2,
            water_volume=0.2,
            pressure_level=6.4,
            sampling_interval=5,
        )
        self.ConsumptionSummary.objects.create(
            household=self.household,
            period_type=self.ConsumptionSummary.Period.DAILY,
            period_start=timezone.make_aware(datetime(2026, 12, 9)),
            period_end=timezone.make_aware(datetime(2026, 12, 10)),
            total_consumption=0.2,
            average_flow_rate=0.2,
            peak_flow_rate=0.2,
            reading_count=1,
        )
        event = self.LeakDetection.objects.create(
            household=self.household,
            first_reading=reading,
            detected_at=FIXED_NOW - timedelta(hours=48),
            last_abnormal_at=FIXED_NOW,
            status=self.LeakDetection.Status.ACTIVE,
            stage=2,
        )
        for alert_type, severity in (
            (self.AlertNotification.AlertType.STAGE1, self.AlertNotification.Severity.WARNING),
            (self.AlertNotification.AlertType.STAGE2, self.AlertNotification.Severity.CRITICAL),
        ):
            self.AlertNotification.objects.create(
                household=self.household,
                leak_detection=event,
                alert_type=alert_type,
                severity=severity,
                message=f"Benchmark fixture {alert_type}",
            )

    def test_all_mobile_api_endpoint_benchmarks(self):
        if not SOURCE_CSV.exists():
            raise FileNotFoundError(f"Recorded dataset not found: {SOURCE_CSV}")

        baseline_responses_path = OUTPUT / "before_response_snapshots.json"
        baseline_responses = (
            json.loads(baseline_responses_path.read_text(encoding="utf-8"))
            if PHASE == "after" else {}
        )
        if "authentication_login" in baseline_responses:
            baseline_responses["authentication_login"] = json_snapshot(
                baseline_responses["authentication_login"], "authentication_login"
            )
        raw_rows = []
        performance_rows = []
        query_summaries = {}
        response_snapshots = {}
        response_differences = []
        with patch("django.utils.timezone.now", return_value=FIXED_NOW):
            recorded_rows = self.load_recorded_household()
            self.create_benchmark_fixture()

            login_client = APIClient()
            login = login_client.post(
                "/api/auth/login/",
                {"email": self.user.email, "password": self.password},
                format="json",
            )
            if login.status_code != 200:
                raise AssertionError(f"Benchmark user login failed: {login.status_code}")
            access_token = login.data["access"]
            user_client = APIClient()
            user_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")

            endpoints = [
                ("authentication_login", "/api/auth/login/", APIClient(), "post",
                 {"email": self.user.email, "password": self.password}),
                ("dashboard", f"/api/households/{self.household.id}/dashboard/",
                 user_client, "get", None),
                ("latest_sensor_reading", f"/api/readings/latest/?household={self.household.id}",
                 user_client, "get", None),
                ("historical_consumption", f"/api/households/{self.household.id}/usage/?period=daily",
                 user_client, "get", None),
                ("monthly_billing_forecast", f"/api/billing/forecast/?household={self.household.id}",
                 user_client, "get", None),
                ("alert_retrieval", f"/api/alerts/?household={self.household.id}",
                 user_client, "get", None),
                ("device_status", f"/api/devices/{self.device.id}/",
                 user_client, "get", None),
            ]
            for name, path, client, method, data in endpoints:
                elapsed_samples = []
                query_samples = []
                measured_status_counts = defaultdict(int)
                query_groups = defaultdict(lambda: {
                    "query_count": 0,
                    "total_duration_ms": 0.0,
                    "max_duration_ms": 0.0,
                    "sql": "",
                })
                snapshot_taken = False
                for request_number in range(1, WARMUP_REQUESTS + MEASURED_REQUESTS + 1):
                    with CaptureQueriesContext(connection) as captured:
                        started = time.perf_counter()
                        if method == "post":
                            response = client.post(path, data, format="json")
                        else:
                            response = client.get(path)
                        elapsed_ms = (time.perf_counter() - started) * 1000
                    phase = "warmup" if request_number <= WARMUP_REQUESTS else "measured"
                    query_count = len(captured)
                    status_code = response.status_code
                    if phase == "measured":
                        measured_status_counts[str(status_code)] += 1
                    raw = {
                        "phase": PHASE,
                        "endpoint": name,
                        "request_number": request_number,
                        "measurement_phase": phase,
                        "elapsed_ms": round(elapsed_ms, 3),
                        "database_query_count": query_count,
                        "http_status": status_code,
                        "success": status_code < 400,
                    }
                    raw_rows.append(raw)
                    if phase == "measured":
                        elapsed_samples.append(elapsed_ms)
                        query_samples.append(query_count)
                        for item in captured:
                            query_elapsed = float(item.get("time") or 0) * 1000
                            signature = normalize_sql(item["sql"])
                            group = query_groups[signature]
                            group["query_count"] += 1
                            group["total_duration_ms"] += query_elapsed
                            group["max_duration_ms"] = max(
                                group["max_duration_ms"], query_elapsed
                            )
                            group["sql"] = signature[:2500]
                        if status_code >= 400:
                            raise AssertionError(
                                f"{PHASE} {name} returned HTTP {status_code}"
                            )
                        if not snapshot_taken:
                            snapshot = json_snapshot(response.data, name)
                            response_snapshots[name] = snapshot
                            snapshot_taken = True
                            if PHASE == "after":
                                baseline = baseline_responses.get(name)
                                if baseline != snapshot:
                                    response_differences.append({
                                        "endpoint": name,
                                        "baseline_response": baseline,
                                        "optimized_response": snapshot,
                                    })
                p95 = percentile(elapsed_samples, 95)
                performance_rows.append({
                    "phase": PHASE,
                    "endpoint": name,
                    "requests_total": WARMUP_REQUESTS + MEASURED_REQUESTS,
                    "warmup_requests": WARMUP_REQUESTS,
                    "measured_requests": MEASURED_REQUESTS,
                    "successful_requests": sum(measured_status_counts.get(str(code), 0)
                                                for code in range(200, 400)),
                    "failed_requests": sum(measured_status_counts.get(str(code), 0)
                                           for code in range(400, 600)),
                    "http_status_counts_json": json.dumps(measured_status_counts, sort_keys=True),
                    "min_ms": round(min(elapsed_samples), 3),
                    "mean_ms": round(statistics.mean(elapsed_samples), 3),
                    "median_ms": round(statistics.median(elapsed_samples), 3),
                    "p95_ms": round(p95, 3),
                    "max_ms": round(max(elapsed_samples), 3),
                    "database_query_count_mean": round(statistics.mean(query_samples), 2),
                    "database_query_count_median": round(statistics.median(query_samples), 2),
                    "database_query_count_max": max(query_samples),
                    "target_under_2000ms": p95 < 2000,
                })
                query_summaries[name] = {
                    "warmup_requests": WARMUP_REQUESTS,
                    "measured_requests": MEASURED_REQUESTS,
                    "query_count_min": min(query_samples),
                    "query_count_mean": round(statistics.mean(query_samples), 2),
                    "query_count_median": statistics.median(query_samples),
                    "query_count_max": max(query_samples),
                    "top_queries_by_cumulative_database_time": sorted(
                        [
                            {
                                **group,
                                "total_duration_ms": round(group["total_duration_ms"], 3),
                                "max_duration_ms": round(group["max_duration_ms"], 3),
                            }
                            for group in query_groups.values()
                        ],
                        key=lambda group: group["total_duration_ms"],
                        reverse=True,
                    )[:8],
                }

        suffix = "before" if PHASE == "before" else "after"
        write_rows(
            OUTPUT / f"{suffix}_performance.csv",
            performance_rows,
            list(performance_rows[0].keys()),
        )
        write_rows(
            OUTPUT / f"{suffix}_raw_measurements.csv",
            raw_rows,
            list(raw_rows[0].keys()),
        )
        (OUTPUT / f"{suffix}_database_queries.json").write_text(
            json.dumps({
                "phase": PHASE,
                "database_engine": connection.vendor,
                "test_database": connection.settings_dict.get("NAME"),
                "recorded_readings_loaded": recorded_rows,
                "captured_queries_include_warmup": False,
                "endpoints": query_summaries,
            }, indent=2),
            encoding="utf-8",
        )
        response_path = OUTPUT / f"{suffix}_response_snapshots.json"
        response_path.write_text(
            json.dumps(response_snapshots, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        correctness = {
            "phase": PHASE,
            "same_fixture": True,
            "recorded_readings_loaded": recorded_rows,
            "endpoints_compared": len(response_snapshots),
            "baseline_response_file": (
                baseline_responses_path.name if PHASE == "after" else None
            ),
            "equivalent": not response_differences,
            "differences": response_differences,
        }
        (OUTPUT / f"{suffix}_response_correctness.json").write_text(
            json.dumps(correctness, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        if response_differences:
            self.fail(
                "Optimized response differs from the baseline; see response correctness evidence."
            )

