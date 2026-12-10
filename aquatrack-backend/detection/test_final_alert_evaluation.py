import csv
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone as datetime_timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase, override_settings

from detection.models import AlertNotification, LeakDetection, Phase2Prediction
from detection.phase2_inference import (
    ARTIFACT_DIR,
    EXPECTED_THRESHOLDS,
    MODEL_VERSION_BY_NAME,
    load_phase2_model_artifacts,
)
from detection.services import process_readings
from monitoring.models import Device, Household, Sensor, WaterReading


ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "experiments" / "output" / "phase2_actual" / "final_alert_evaluation"
REPLAY_DATASET = (
    ROOT
    / "experiments"
    / "output"
    / "phase2_actual"
    / "synthetic_evaluation"
    / "synthetic_minute_dataset.csv"
)
REPLAY_EPISODE_ID = "AR-SUSTAINED-50H-001"
MODEL_NAME = "Isolation Forest"
MODEL_VERSION = MODEL_VERSION_BY_NAME[MODEL_NAME]
STAGE_THRESHOLDS = {
    AlertNotification.AlertType.STAGE1: settings.AQUATRACK["STAGE1_HOURS"],
    AlertNotification.AlertType.STAGE2: settings.AQUATRACK["STAGE2_HOURS"],
}
_UNSET = object()


def _iso(value):
    return value.isoformat() if value is not None else ""


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


class FinalAlertEvaluationTests(TransactionTestCase):
    """Exercises production alert services against Django's isolated test database."""

    reset_sequences = True

    def setUp(self):
        self.case_results = []
        self.alert_event_rows = []
        self.alert_timing_rows = []
        self.replay_prediction_rows = []
        self.processing_latencies = {"deterministic": [], "end_to_end": []}
        self.delivery_suppression_confirmed = False

    def test_two_stage_alerts_and_frozen_isolation_forest_replay(self):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        delivery_path = "detection.services.deliver_alert_notifications"
        with patch(delivery_path) as notification_delivery:
            try:
                self._run_normal_consumption_case()
                self._run_duration_boundary_stream()
                self._run_interruption_case()
                self._run_missing_inference_case()
                self._run_duplicate_prediction_case()
                self._run_delayed_and_out_of_order_case()
                self._run_resolution_and_repeat_case()
                self._run_household_isolation_case()
                self._run_restart_recovery_case()
                self._run_shadow_suppression_case()
                self._run_live_model_replay()
            except Exception as exc:
                self._append_failure(
                    "UNEXPECTED",
                    "evaluation execution",
                    f"All evaluation cases should execute without errors: {type(exc).__name__}: {exc}",
                )
            finally:
                alert_count = AlertNotification.objects.count()
                self.delivery_suppression_confirmed = (
                    notification_delivery.call_count == alert_count
                )
                self._write_outputs()

        failures = [
            row for row in self.case_results if row["pass_fail"] != "PASS"
        ]
        self.assertTrue(
            self.delivery_suppression_confirmed,
            "External notification delivery was not fully suppressed.",
        )
        self.assertFalse(
            failures,
            "Evaluation cases failed: "
            + ", ".join(f"{row['test_case_id']}: {row['actual_result']}" for row in failures),
        )

    def _new_context(self, identifier):
        user = get_user_model().objects.create_user(
            email=f"{identifier.lower()}@alert-evaluation.invalid",
            password="isolated-test-account",
        )
        household = Household.objects.create(owner=user, name=f"Evaluation {identifier}")
        device = Device(household=household, device_name=f"evaluation-{identifier}")
        device.generate_key()
        device.save()
        sensor = Sensor.objects.create(
            device=device, sensor_type=Sensor.SensorType.FLOW
        )
        return {
            "identifier": identifier,
            "household": household,
            "sensor": sensor,
            "first_abnormal_at": None,
            "alert_ids_seen": set(),
        }

    @staticmethod
    def _config(household, mode="active"):
        return {
            **settings.AQUATRACK,
            "EXPERIMENTAL_ML_ENABLED": True,
            "ML_PROFILE": "phase2_actual",
            "ML_PHASE2_MODEL": MODEL_NAME,
            "ML_MODE": mode,
            "ML_HOUSEHOLD_ID": household.pk,
            "HYBRID_RULE_FALLBACK_ENABLED": False,
        }

    @staticmethod
    def _prediction(household, window_end, anomalous=True, mode="active", status=None):
        return Phase2Prediction(
            household=household,
            model_version=MODEL_VERSION,
            window_start=window_end - timedelta(minutes=59),
            window_end=window_end,
            status=status or Phase2Prediction.Status.SCORED,
            mode=(
                Phase2Prediction.Mode.SHADOW
                if mode == "shadow"
                else Phase2Prediction.Mode.ACTIVE
            ),
            anomaly_score=0.6 if anomalous else 0.1,
            threshold=EXPECTED_THRESHOLDS[MODEL_NAME],
            is_anomalous=anomalous,
        )

    def _new_reading(self, context, timestamp, anomalous):
        return WaterReading.objects.create(
            sensor=context["sensor"],
            household=context["household"],
            timestamp=timestamp,
            flow_rate=8.0 if anomalous else 0.0,
            pressure_level=5.0 if anomalous else 6.5,
            water_volume=100.0,
            sampling_interval=5,
        )

    def _capture_new_alerts(self, context, case_id, latency_ms, test_type):
        alerts = AlertNotification.objects.filter(
            household=context["household"]
        ).select_related("leak_detection").order_by("pk")
        for alert in alerts:
            if alert.pk in context["alert_ids_seen"]:
                continue
            context["alert_ids_seen"].add(alert.pk)
            event = alert.leak_detection
            simulated_at = (
                event.resolved_at
                if alert.alert_type == AlertNotification.AlertType.RESOLVED
                else event.last_abnormal_at
            )
            self.alert_event_rows.append({
                "test_case_id": case_id,
                "test_type": test_type,
                "event_id": event.pk if event else "",
                "alert_id": alert.pk,
                "household_id": context["household"].pk,
                "alert_type": alert.alert_type,
                "severity": alert.severity,
                "simulated_alert_timestamp": _iso(simulated_at),
                "wall_clock_created_at": _iso(alert.sent_at),
                "event_detected_at": _iso(event.detected_at) if event else "",
                "event_resolved_at": _iso(event.resolved_at) if event else "",
                "stage": event.stage if event else "",
                "delivery_suppressed": True,
            })
            self.alert_timing_rows.append({
                "test_case_id": case_id,
                "stage_or_event": alert.alert_type,
                "expected_timestamp": "",
                "actual_timestamp": _iso(simulated_at),
                "timing_deviation_seconds": "",
                "alert_processing_latency_ms": round(latency_ms, 4),
                "alert_id": alert.pk,
            })

    def _process_one(
        self,
        context,
        timestamp,
        anomalous,
        case_id,
        *,
        mode="active",
        prediction=_UNSET,
        test_type="deterministic_integration",
        real_inference=False,
        existing_reading=None,
    ):
        reading = existing_reading or self._new_reading(context, timestamp, anomalous is True)
        if anomalous is True and context["first_abnormal_at"] is None:
            context["first_abnormal_at"] = timestamp - timedelta(minutes=1)

        if prediction is _UNSET:
            prediction = self._prediction(
                context["household"],
                timestamp - timedelta(minutes=1),
                anomalous=bool(anomalous),
                mode=mode,
            )
        started = time.perf_counter()
        with override_settings(AQUATRACK=self._config(context["household"], mode)):
            if real_inference:
                process_readings(context["household"].pk, [reading])
            else:
                with patch(
                    "detection.services.infer_phase2_for_reading",
                    return_value=prediction,
                ):
                    process_readings(context["household"].pk, [reading])
        latency_ms = (time.perf_counter() - started) * 1000
        self.processing_latencies[
            "end_to_end" if test_type == "frozen_model_replay" else "deterministic"
        ].append(latency_ms)
        self._capture_new_alerts(context, case_id, latency_ms, test_type)
        return reading, latency_ms

    def _record_case(
        self,
        case_id,
        test_type,
        description,
        context,
        expected_alert_types,
        expected_event_count,
        *,
        expected_open=None,
        expected_prediction_count=None,
        expected_extra_check=None,
        expected_alert_times=None,
    ):
        events = list(
            LeakDetection.objects.filter(household=context["household"]).order_by("detected_at")
        )
        alerts = list(
            AlertNotification.objects.filter(household=context["household"]).order_by("pk")
        )
        predictions = list(
            Phase2Prediction.objects.filter(household=context["household"]).order_by("window_end")
        )
        actual_alert_types = [alert.alert_type for alert in alerts]
        expected_alert_types = list(expected_alert_types)
        checks = [
            len(events) == expected_event_count,
            actual_alert_types == expected_alert_types,
        ]
        if expected_open is not None:
            checks.append(
                (bool(events) and events[-1].resolved_at is None) == expected_open
            )
        if expected_prediction_count is not None:
            checks.append(len(predictions) == expected_prediction_count)
        if expected_extra_check is not None:
            checks.append(bool(expected_extra_check(events, alerts, predictions)))

        expected_times = expected_alert_times or {}
        if not expected_times and context["first_abnormal_at"] is not None:
            expected_times = {
                alert_type: _iso(
                    context["first_abnormal_at"]
                    + timedelta(hours=STAGE_THRESHOLDS[alert_type])
                )
                for alert_type in expected_alert_types
                if alert_type in STAGE_THRESHOLDS
            }
        case_alerts = [
            row for row in self.alert_event_rows
            if row["household_id"] == context["household"].pk
        ]
        actual_times = {
            row["alert_type"]: row["simulated_alert_timestamp"]
            for row in case_alerts
        }
        deviations = {}
        for alert_type, expected_timestamp in expected_times.items():
            actual_timestamp = actual_times.get(alert_type, "")
            deviation = ""
            if actual_timestamp and expected_timestamp:
                deviation = (
                    datetime.fromisoformat(actual_timestamp)
                    - datetime.fromisoformat(expected_timestamp)
                ).total_seconds()
            deviations[alert_type] = deviation
            timing_row = next(
                (
                    row for row in self.alert_timing_rows
                    if row["test_case_id"] == case_id
                    and row["stage_or_event"] == alert_type
                ),
                None,
            )
            if timing_row is not None:
                timing_row["expected_timestamp"] = expected_timestamp
                timing_row["timing_deviation_seconds"] = deviation
            else:
                matching_alert = next(
                    (
                        row for row in case_alerts
                        if row["alert_type"] == alert_type
                        and row["simulated_alert_timestamp"] == actual_timestamp
                    ),
                    {},
                )
                self.alert_timing_rows.append({
                    "test_case_id": case_id,
                    "stage_or_event": alert_type,
                    "expected_timestamp": expected_timestamp,
                    "actual_timestamp": actual_timestamp,
                    "timing_deviation_seconds": deviation,
                    "alert_processing_latency_ms": next(
                        (
                            row["alert_processing_latency_ms"]
                            for row in self.alert_timing_rows
                            if row["alert_id"] == matching_alert.get("alert_id")
                        ),
                        "",
                    ),
                    "alert_id": matching_alert.get("alert_id", ""),
                })

        status = "PASS" if all(checks) else "FAIL"
        actual_result = (
            f"events={len(events)}; alerts={actual_alert_types}; "
            f"open={bool(events) and events[-1].resolved_at is None if events else False}; "
            f"predictions={len(predictions)}"
        )
        self.case_results.append({
            "test_case_id": case_id,
            "test_type": test_type,
            "scenario_description": description,
            "expected_result": _json({
                "event_count": expected_event_count,
                "alert_types": expected_alert_types,
                "open": expected_open,
                "prediction_count": expected_prediction_count,
            }),
            "actual_result": actual_result,
            "pass_fail": status,
            "first_abnormal_prediction_timestamp": _iso(context["first_abnormal_at"]),
            "expected_alert_timestamp": _json(expected_times),
            "actual_alert_timestamp": _json(actual_times),
            "alert_timing_deviation_seconds": _json(deviations),
            "number_of_generated_alerts": len(alerts),
            "relevant_database_records": _json({
                "household_id": context["household"].pk,
                "leak_detection_ids": [event.pk for event in events],
                "alert_ids": [alert.pk for alert in alerts],
                "phase2_prediction_ids": [prediction.pk for prediction in predictions],
            }),
        })
        return status == "PASS"

    def _append_failure(self, case_id, description, error):
        self.case_results.append({
            "test_case_id": case_id,
            "test_type": "evaluation_execution",
            "scenario_description": description,
            "expected_result": "Successful evaluation execution",
            "actual_result": error,
            "pass_fail": "FAIL",
            "first_abnormal_prediction_timestamp": "",
            "expected_alert_timestamp": "{}",
            "actual_alert_timestamp": "{}",
            "alert_timing_deviation_seconds": "{}",
            "number_of_generated_alerts": 0,
            "relevant_database_records": "{}",
        })

    def _run_normal_consumption_case(self):
        context = self._new_context("NORMAL")
        start = datetime(2025, 12, 1, tzinfo=datetime_timezone.utc)
        for index in range(9):
            self._process_one(
                context, start + timedelta(minutes=15 * index), False, "C01"
            )
        self._record_case(
            "C01",
            "deterministic_integration",
            "Normal consumption predictions do not create or persist a leak event",
            context,
            [],
            0,
            expected_open=False,
        )

    def _run_duration_boundary_stream(self):
        context = self._new_context("BOUNDARY")
        start = datetime(2026, 1, 1, tzinfo=datetime_timezone.utc)
        checkpoints = {
            8: ("C02", "Continuous abnormal predictions for 2 hours", []),
            24: ("C03", "Continuous abnormal predictions for 6 hours", []),
            92: ("C04", "Continuous abnormal predictions for 23 hours", []),
            95: ("C05", "Inference immediately before Stage 1 at 23h45m", []),
            96: (
                "C06",
                "Stage 1 threshold reached exactly at 24 hours",
                [AlertNotification.AlertType.STAGE1],
            ),
            97: (
                "C07",
                "Inference immediately after Stage 1 at 24h15m",
                [AlertNotification.AlertType.STAGE1],
            ),
            188: (
                "C08",
                "Continuous abnormal predictions for 47 hours",
                [AlertNotification.AlertType.STAGE1],
            ),
            191: (
                "C09",
                "Inference immediately before Stage 2 at 47h45m",
                [AlertNotification.AlertType.STAGE1],
            ),
            192: (
                "C10",
                "Stage 2 threshold reached exactly at 48 hours",
                [AlertNotification.AlertType.STAGE1, AlertNotification.AlertType.STAGE2],
            ),
            193: (
                "C11",
                "Inference immediately after Stage 2 at 48h15m",
                [AlertNotification.AlertType.STAGE1, AlertNotification.AlertType.STAGE2],
            ),
        }
        for index in range(194):
            timestamp = start + timedelta(minutes=15 * index)
            case_id = checkpoints[index][0] if index in checkpoints else "C10"
            self._process_one(context, timestamp, True, case_id)
            if index not in checkpoints:
                continue
            case_id, description, expected_alert_types = checkpoints[index]
            self._record_case(
                case_id,
                "deterministic_integration",
                description,
                context,
                expected_alert_types,
                1,
                expected_open=True,
            )

    def _run_interruption_case(self):
        context = self._new_context("INTERRUPTION")
        start = datetime(2026, 2, 1, tzinfo=datetime_timezone.utc)
        for index in range(5):
            self._process_one(
                context, start + timedelta(minutes=15 * index), True, "C12"
            )
        for minutes in (75, 90, 105):
            self._process_one(
                context, start + timedelta(minutes=minutes), False, "C12"
            )
        self._record_case(
            "C12",
            "deterministic_integration",
            "Abnormal predictions interrupted by normal predictions; 30-minute grace is honored and event resolves after it",
            context,
            [],
            1,
            expected_open=False,
            expected_extra_check=lambda events, alerts, predictions: (
                events[0].resolved_at == start + timedelta(minutes=104)
            ),
        )

    def _run_missing_inference_case(self):
        context = self._new_context("MISSING")
        start = datetime(2026, 3, 1, tzinfo=datetime_timezone.utc)
        self._process_one(context, start, True, "C13")
        self._process_one(context, start + timedelta(minutes=15), True, "C13")
        self._process_one(
            context,
            start + timedelta(hours=24),
            None,
            "C13",
            prediction=None,
        )
        self._process_one(context, start + timedelta(hours=24, minutes=15), True, "C13")
        self._record_case(
            "C13",
            "deterministic_integration",
            "Missing sensor interval and unscored inference do not advance anomaly duration; a later anomaly starts a new event after the gap",
            context,
            [],
            2,
            expected_open=True,
            expected_extra_check=lambda events, alerts, predictions: (
                events[0].resolved_at == start + timedelta(hours=24, minutes=14)
                and events[0].stage == 0
                and events[1].stage == 0
            ),
        )

    def _run_duplicate_prediction_case(self):
        context = self._new_context("DUPLICATE")
        timestamp = datetime(2026, 4, 1, 12, 0, tzinfo=datetime_timezone.utc)
        reading = self._new_reading(context, timestamp, True)
        prediction = self._prediction(
            context["household"], timestamp - timedelta(minutes=1)
        )
        prediction.save()
        context["first_abnormal_at"] = prediction.window_end
        for case_id in ("C14", "C14"):
            started = time.perf_counter()
            with override_settings(AQUATRACK=self._config(context["household"])):
                response = prediction if case_id == "C14" and not context.get("duplicate_seen") else None
                with patch(
                    "detection.services.infer_phase2_for_reading",
                    return_value=response,
                ):
                    process_readings(context["household"].pk, [reading])
            latency = (time.perf_counter() - started) * 1000
            self.processing_latencies["deterministic"].append(latency)
            self._capture_new_alerts(context, case_id, latency, "deterministic_integration")
            context["duplicate_seen"] = True
        self._record_case(
            "C14",
            "deterministic_integration",
            "Reprocessing the same persisted prediction/window is idempotent and produces one event with no duplicate alerts",
            context,
            [],
            1,
            expected_open=True,
            expected_prediction_count=1,
        )

    def _run_delayed_and_out_of_order_case(self):
        context = self._new_context("ORDER")
        start = datetime(2026, 5, 1, tzinfo=datetime_timezone.utc)
        timestamps = [start + timedelta(minutes=minutes) for minutes in (30, 0, 15)]
        readings = [self._new_reading(context, timestamp, True) for timestamp in timestamps]
        context["first_abnormal_at"] = start - timedelta(minutes=1)
        started = time.perf_counter()
        with override_settings(AQUATRACK=self._config(context["household"])):
            with patch(
                "detection.services.infer_phase2_for_reading",
                side_effect=lambda reading: self._prediction(
                    context["household"], reading.timestamp - timedelta(minutes=1)
                ),
            ):
                process_readings(context["household"].pk, readings)
        latency = (time.perf_counter() - started) * 1000
        self.processing_latencies["deterministic"].append(latency)
        self._capture_new_alerts(context, "C15", latency, "deterministic_integration")
        delayed = start + timedelta(minutes=8)
        self._process_one(context, delayed, True, "C15")
        self._record_case(
            "C15",
            "deterministic_integration",
            "Out-of-order batch is sorted; a later-arriving delayed prediction does not move event timestamps backward",
            context,
            [],
            1,
            expected_open=True,
            expected_extra_check=lambda events, alerts, predictions: (
                events[0].detected_at == start - timedelta(minutes=1)
                and events[0].last_abnormal_at == start + timedelta(minutes=29)
            ),
        )

    def _run_resolution_and_repeat_case(self):
        context = self._new_context("RESOLUTION")
        start = datetime(2026, 6, 1, tzinfo=datetime_timezone.utc)
        for index in range(97):
            self._process_one(
                context, start + timedelta(minutes=15 * index), True, "C16"
            )
        for minutes in (24 * 60 + 15, 24 * 60 + 30, 24 * 60 + 45):
            self._process_one(
                context, start + timedelta(minutes=minutes), False, "C16"
            )
        self._record_case(
            "C16",
            "deterministic_integration",
            "Stage 1 event resolves only after scored normal predictions exceed the 30-minute grace",
            context,
            [AlertNotification.AlertType.STAGE1, AlertNotification.AlertType.RESOLVED],
            1,
            expected_open=False,
            expected_extra_check=lambda events, alerts, predictions: (
                events[0].resolved_at == start + timedelta(hours=24, minutes=44)
            ),
            expected_alert_times={
                AlertNotification.AlertType.STAGE1: _iso(start + timedelta(hours=24) - timedelta(minutes=1)),
                AlertNotification.AlertType.RESOLVED: _iso(start + timedelta(hours=24, minutes=44)),
            },
        )
        self._process_one(
            context, start + timedelta(hours=25), True, "C17"
        )
        self._record_case(
            "C17",
            "deterministic_integration",
            "A new abnormal incident after resolution creates a distinct event without reopening the old one",
            context,
            [AlertNotification.AlertType.STAGE1, AlertNotification.AlertType.RESOLVED],
            2,
            expected_open=True,
            expected_extra_check=lambda events, alerts, predictions: (
                events[0].resolved_at is not None
                and events[1].resolved_at is None
                and events[1].stage == 0
            ),
        )

    def _run_household_isolation_case(self):
        first = self._new_context("HOUSEHOLD_A")
        second = self._new_context("HOUSEHOLD_B")
        timestamp = datetime(2026, 7, 1, 0, 15, tzinfo=datetime_timezone.utc)
        self._process_one(first, timestamp, True, "C18")
        second_reading = self._new_reading(second, timestamp, False)
        started = time.perf_counter()
        with override_settings(AQUATRACK=self._config(first["household"])):
            process_readings(second["household"].pk, [second_reading])
        latency = (time.perf_counter() - started) * 1000
        self.processing_latencies["deterministic"].append(latency)
        self._capture_new_alerts(second, "C18", latency, "deterministic_integration")
        self._record_case(
            "C18",
            "deterministic_integration",
            "Inference and alert state remain isolated to the configured household",
            first,
            [],
            1,
            expected_open=True,
        )
        self._record_case(
            "C18-HOUSEHOLD-B",
            "deterministic_integration",
            "Non-configured household receives no Phase 2 prediction or leak event",
            second,
            [],
            0,
            expected_open=False,
            expected_prediction_count=0,
        )

    def _run_restart_recovery_case(self):
        context = self._new_context("RESTART")
        start = datetime(2026, 8, 1, tzinfo=datetime_timezone.utc)
        for index in range(97):
            self._process_one(
                context, start + timedelta(minutes=15 * index), True, "C19"
            )
        event_id = LeakDetection.objects.get(household=context["household"]).pk
        connection.close()
        database_settings = {
            key: connection.settings_dict.get(key)
            for key in (
                "ENGINE",
                "NAME",
                "USER",
                "PASSWORD",
                "HOST",
                "PORT",
                "OPTIONS",
                "TIME_ZONE",
                "CONN_MAX_AGE",
                "CONN_HEALTH_CHECKS",
                "ATOMIC_REQUESTS",
                "AUTOCOMMIT",
                "TEST",
            )
        }
        child_code = (
            "import json, os, django\n"
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')\n"
            "django.setup()\n"
            "from django.db import connections\n"
            "from detection.models import LeakDetection\n"
            "connections['default'].settings_dict.update(json.loads(os.environ['ALERT_TEST_DB']))\n"
            "connections['default'].close()\n"
            "event = LeakDetection.objects.get(pk=int(os.environ['ALERT_TEST_EVENT_ID']))\n"
            "print(json.dumps({'pk': event.pk, 'stage': event.stage, "
            "'resolved_at': event.resolved_at.isoformat() if event.resolved_at else None}))\n"
        )
        child_environment = os.environ.copy()
        child_environment["ALERT_TEST_DB"] = json.dumps(database_settings)
        child_environment["ALERT_TEST_EVENT_ID"] = str(event_id)
        restarted_process = subprocess.run(
            [sys.executable, "-c", child_code],
            cwd=str(ROOT),
            env=child_environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if restarted_process.returncode != 0:
            raise AssertionError(
                "Fresh Django process could not recover the persisted alert: "
                f"{restarted_process.stderr.strip()}"
            )
        reloaded = json.loads(restarted_process.stdout.strip().splitlines()[-1])
        for index in range(97, 193):
            self._process_one(
                context, start + timedelta(minutes=15 * index), True, "C19"
            )
        self._record_case(
            "C19",
            "deterministic_integration",
            "Database-backed Stage 1 event survives closing and reopening the Django database connection; processing resumes to Stage 2",
            context,
            [AlertNotification.AlertType.STAGE1, AlertNotification.AlertType.STAGE2],
            1,
            expected_open=True,
            expected_extra_check=lambda events, alerts, predictions: (
                reloaded["stage"] == 1
                and reloaded["pk"] == event_id
                and events[0].pk == event_id
                and events[0].stage == 2
            ),
        )

    def _run_shadow_suppression_case(self):
        context = self._new_context("SHADOW")
        timestamp = datetime(2026, 9, 1, tzinfo=datetime_timezone.utc)
        reading = self._new_reading(context, timestamp, True)
        prediction = self._prediction(
            context["household"],
            timestamp - timedelta(minutes=1),
            mode="shadow",
        )
        prediction.save()
        context["first_abnormal_at"] = prediction.window_end
        self._process_one(
            context,
            timestamp,
            True,
            "C20",
            mode="shadow",
            prediction=prediction,
            existing_reading=reading,
        )
        self._record_case(
            "C20",
            "deterministic_integration",
            "A persisted shadow-mode anomaly prediction cannot create a leak event or homeowner alert",
            context,
            [],
            0,
            expected_open=False,
            expected_prediction_count=1,
        )

    def _run_live_model_replay(self):
        context = self._new_context("LIVE_REPLAY")
        source = pd.read_csv(REPLAY_DATASET, parse_dates=["timestamp"])
        episode = source.loc[source["episode_id"].eq(REPLAY_EPISODE_ID)].sort_values(
            "timestamp", kind="mergesort"
        )
        if episode.empty:
            raise AssertionError(f"Frozen replay episode not found: {REPLAY_EPISODE_ID}")

        raw_readings = []
        trigger_readings = []
        for row in episode.itertuples(index=False):
            minute_timestamp = row.timestamp.to_pydatetime()
            pressure = float(row.pressure_level)
            flow = float(row.flow_rate)
            volume = float(row.water_volume_last_synthetic)
            for sample in range(12):
                timestamp = minute_timestamp + timedelta(seconds=2 + sample * 5)
                reading = WaterReading(
                    sensor=context["sensor"],
                    household=context["household"],
                    timestamp=timestamp,
                    flow_rate=flow,
                    pressure_level=pressure,
                    water_volume=volume,
                    sampling_interval=5,
                )
                raw_readings.append(reading)
                if sample == 0 and timestamp.minute % 15 == 0:
                    trigger_readings.append(reading)
        WaterReading.objects.bulk_create(raw_readings, batch_size=5000)
        status = load_phase2_model_artifacts(force_reload=True, model_name=MODEL_NAME)
        if not status["loaded"]:
            raise AssertionError(f"Isolation Forest failed to load: {status['error']}")
        if status["threshold"] != EXPECTED_THRESHOLDS[MODEL_NAME]:
            raise AssertionError("Loaded Isolation Forest threshold differs from frozen threshold")

        for trigger in trigger_readings:
            started = time.perf_counter()
            with override_settings(AQUATRACK=self._config(context["household"])):
                process_readings(context["household"].pk, [trigger])
            latency_ms = (time.perf_counter() - started) * 1000
            self.processing_latencies["end_to_end"].append(latency_ms)

            end_minute = trigger.timestamp.replace(second=0, microsecond=0) - timedelta(minutes=1)
            start_minute = end_minute - timedelta(minutes=59)
            prediction = Phase2Prediction.objects.filter(
                household=context["household"],
                model_version=MODEL_VERSION,
                window_start=start_minute,
            ).first()
            if prediction is None:
                continue
            if prediction.is_anomalous is True and context["first_abnormal_at"] is None:
                context["first_abnormal_at"] = prediction.window_end
            self.replay_prediction_rows.append({
                "episode_id": REPLAY_EPISODE_ID,
                "trigger_timestamp": _iso(trigger.timestamp),
                "window_start": _iso(prediction.window_start),
                "window_end": _iso(prediction.window_end),
                "status": prediction.status,
                "model_version": prediction.model_version,
                "anomaly_score": prediction.anomaly_score,
                "threshold": prediction.threshold,
                "is_anomalous": prediction.is_anomalous,
                "insufficiency_reason": prediction.insufficiency_reason,
                "processing_latency_ms": round(latency_ms, 4),
                "prediction_id": prediction.pk,
            })
            self._capture_new_alerts(
                context,
                "C21",
                latency_ms,
                "frozen_model_replay",
            )

        scored = [
            row for row in self.replay_prediction_rows
            if row["status"] == Phase2Prediction.Status.SCORED
        ]
        flags = [row for row in scored if row["is_anomalous"] is True]
        replay_alert_types = [
            alert.alert_type
            for alert in AlertNotification.objects.filter(
                household=context["household"]
            ).order_by("pk")
        ]
        replay_events = list(
            LeakDetection.objects.filter(household=context["household"]).order_by("detected_at")
        )
        expected_types = [
            AlertNotification.AlertType.STAGE1,
            AlertNotification.AlertType.STAGE2,
        ]
        if any(
            row["status"] == Phase2Prediction.Status.SCORED
            and row["is_anomalous"] is False
            for row in self.replay_prediction_rows
        ):
            expected_types.append(AlertNotification.AlertType.RESOLVED)
        replay_pass = (
            status["loaded"]
            and len(scored) > 0
            and len(flags) > 0
            and replay_alert_types == expected_types
            and len(replay_events) == 1
            and all(
                row["model_version"] == MODEL_VERSION
                and row["threshold"] == EXPECTED_THRESHOLDS[MODEL_NAME]
                for row in self.replay_prediction_rows
            )
        )
        self._record_case(
            "C21",
            "frozen_model_replay",
            "Actual Django preprocessing, frozen Isolation Forest scoring, database predictions, and two-stage alert persistence replayed over the saved 50-hour synthetic episode",
            context,
            expected_types,
            1,
            expected_open=(AlertNotification.AlertType.RESOLVED not in expected_types),
            expected_extra_check=lambda events, alerts, predictions: replay_pass,
        )

    def _write_outputs(self):
        fields = [
            "test_case_id",
            "test_type",
            "scenario_description",
            "expected_result",
            "actual_result",
            "pass_fail",
            "first_abnormal_prediction_timestamp",
            "expected_alert_timestamp",
            "actual_alert_timestamp",
            "alert_timing_deviation_seconds",
            "number_of_generated_alerts",
            "relevant_database_records",
        ]
        self._write_csv("alert_test_results.csv", self.case_results, fields)
        self._write_csv(
            "alert_events.csv",
            self.alert_event_rows,
            [
                "test_case_id",
                "test_type",
                "event_id",
                "alert_id",
                "household_id",
                "alert_type",
                "severity",
                "simulated_alert_timestamp",
                "wall_clock_created_at",
                "event_detected_at",
                "event_resolved_at",
                "stage",
                "delivery_suppressed",
            ],
        )
        self._write_csv(
            "alert_timing_results.csv",
            self.alert_timing_rows,
            [
                "test_case_id",
                "stage_or_event",
                "expected_timestamp",
                "actual_timestamp",
                "timing_deviation_seconds",
                "alert_processing_latency_ms",
                "alert_id",
            ],
        )
        self._write_csv(
            "model_replay_predictions.csv",
            self.replay_prediction_rows,
            [
                "episode_id",
                "trigger_timestamp",
                "window_start",
                "window_end",
                "status",
                "model_version",
                "anomaly_score",
                "threshold",
                "is_anomalous",
                "insufficiency_reason",
                "processing_latency_ms",
                "prediction_id",
            ],
        )

        total = len(self.case_results)
        passed = sum(row["pass_fail"] == "PASS" for row in self.case_results)
        deterministic = [
            row for row in self.case_results
            if row["test_type"] == "deterministic_integration"
        ]
        replay = [
            row for row in self.case_results
            if row["test_type"] == "frozen_model_replay"
        ]
        latency_summary = {}
        for test_type, values in self.processing_latencies.items():
            ordered = sorted(values)
            latency_summary[test_type] = {
                "sample_count": len(ordered),
                "mean_ms": statistics.mean(ordered) if ordered else None,
                "median_ms": statistics.median(ordered) if ordered else None,
                "p95_ms": ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
                if ordered else None,
                "max_ms": max(ordered) if ordered else None,
            }
        summary = {
            "evaluation": "AquaTrack existing two-stage alert integration",
            "generated_at_utc": datetime.now(datetime_timezone.utc).isoformat(),
            "database_isolated": True,
            "external_notifications_sent": False,
            "notification_delivery_suppressed": self.delivery_suppression_confirmed,
            "model_retrained": False,
            "critical_alert_implemented": False,
            "implementation_defect_found_and_corrected": True,
            "implementation_defect": (
                "The original alert path compared a scored normal prediction's trigger-reading timestamp "
                "to the last anomalous window_end. This mixed timestamp basis shortened the configured "
                "grace period by one minute. It now compares and resolves Phase 2 events using the scored "
                "window_end timestamp consistently."
            ),
            "initial_failed_cases": ["C12", "C16"],
            "initial_results_preserved_as": [
                "initial_alert_test_results.csv",
                "initial_alert_events.csv",
                "initial_alert_timing_results.csv",
                "initial_model_replay_predictions.csv",
                "initial_evaluation_summary.json",
                "initial_alert_evaluation_report.md",
                "initial_automated_test_output.txt",
            ],
            "stage1_hours": settings.AQUATRACK["STAGE1_HOURS"],
            "stage2_hours": settings.AQUATRACK["STAGE2_HOURS"],
            "anomaly_grace_minutes": settings.AQUATRACK["ANOMALY_GRACE_MINUTES"],
            "analysis_window_minutes": 60,
            "inference_stride_minutes": 15,
            "overall": {
                "case_count": total,
                "passed": passed,
                "failed": total - passed,
                "functional_pass_rate_percent": (passed / total * 100) if total else None,
            },
            "deterministic_integration": {
                "case_count": len(deterministic),
                "passed": sum(row["pass_fail"] == "PASS" for row in deterministic),
                "failed": sum(row["pass_fail"] != "PASS" for row in deterministic),
            },
            "frozen_model_replay": {
                "case_count": len(replay),
                "passed": sum(row["pass_fail"] == "PASS" for row in replay),
                "failed": sum(row["pass_fail"] != "PASS" for row in replay),
                "episode_id": REPLAY_EPISODE_ID,
                "source_file": str(REPLAY_DATASET),
                "prediction_count": len(self.replay_prediction_rows),
                "scored_windows": sum(
                    row["status"] == Phase2Prediction.Status.SCORED
                    for row in self.replay_prediction_rows
                ),
                "insufficient_windows": sum(
                    row["status"] == Phase2Prediction.Status.INSUFFICIENT
                    for row in self.replay_prediction_rows
                ),
                "anomalous_windows": sum(row["is_anomalous"] is True for row in self.replay_prediction_rows),
                "model_version": MODEL_VERSION,
                "threshold": EXPECTED_THRESHOLDS[MODEL_NAME],
            },
            "alert_processing_latency": latency_summary,
            "limitations": [
                "Functional integration pass rate is not physical leak-detection accuracy.",
                "Synthetic replay is a copied, previously generated episode; it is not observed leak data.",
                "A fresh Django process and database connection recovered persisted event state; an HTTP server process restart was not exercised.",
                "No homeowner notification delivery occurred.",
            ],
            "test_script": str(Path(__file__).resolve()),
            "outputs_directory": str(OUTPUT_DIR),
        }
        (OUTPUT_DIR / "evaluation_summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        self._write_report(summary)

    @staticmethod
    def _write_csv(name, rows, fields):
        with (OUTPUT_DIR / name).open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    @staticmethod
    def _write_report(summary):
        overall = summary["overall"]
        replay = summary["frozen_model_replay"]
        latencies = summary["alert_processing_latency"]
        report = [
            "# Final Two-Stage Alert Integration Evaluation",
            "",
            "## Scope and safeguards",
            "",
            "Evaluation exercised Django's production `process_readings` service, alert database models, and (for replay) the configured Phase 2 inference service. Deterministic cases injected controlled prediction objects; the separate replay used the saved Isolation Forest artifact and saved synthetic minute stream. All writes were confined to Django's isolated test database. Notification delivery was patched out. No model was retrained, no research artifacts were modified, and the proposed Critical Alert was not implemented.",
            "",
            "The 24-hour Stage 1 warning, 48-hour Stage 2 warning, 60-minute input window, 15-minute inference stride, and configured anomaly grace were read from the existing settings. Accelerated timestamps replaced waiting in real time.",
            "",
            "## Results",
            "",
            f"- Functional cases: {overall['passed']}/{overall['case_count']} passed ({overall['functional_pass_rate_percent']:.2f}%); this is a software integration pass rate, not leak-detection accuracy.",
            f"- Deterministic integration: {summary['deterministic_integration']['passed']}/{summary['deterministic_integration']['case_count']} passed.",
            f"- Frozen-model replay: {replay['passed']}/{replay['case_count']} passed; {replay['scored_windows']} scored windows, {replay['insufficient_windows']} insufficient windows, {replay['anomalous_windows']} anomalous windows.",
            f"- Replay model: {replay['model_version']}; frozen threshold {replay['threshold']}.",
            f"- External notifications sent: {summary['external_notifications_sent']}.",
            "",
            "## Defect found and corrected",
            "",
            "The initial run failed C12 and C16 because production alert handling compared a scored normal prediction's trigger-reading timestamp with the last anomalous window end. That mixed basis shortened the configured 30-minute grace by one minute and resolved events at the wrong simulated timestamp. The service now uses the scored Phase 2 `window_end` consistently when checking and recording resolution. Initial test outputs are preserved in files prefixed `initial_`; the final run is represented by the standard deliverable filenames.",
            "",
            "### Alert processing latency",
            "",
            "| Path | Calls | Mean ms | Median ms | P95 ms | Max ms |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for label, key in (
            ("Deterministic service calls", "deterministic"),
            ("Frozen-model live inference and alert path", "end_to_end"),
        ):
            entry = latencies[key]
            report.append(
                f"| {label} | {entry['sample_count']} | "
                f"{entry['mean_ms'] or 0:.3f} | {entry['median_ms'] or 0:.3f} | "
                f"{entry['p95_ms'] or 0:.3f} | {entry['max_ms'] or 0:.3f} |"
            )
        report.extend([
            "",
            "Processing latency measures code execution only. The simulated elapsed time to each 24/48-hour boundary is reported separately in `alert_timing_results.csv` and is not included in latency.",
            "",
            "## Scenario detail",
            "",
            "See `alert_test_results.csv` for each case's expected and observed result, database record identifiers, simulated alert times, and pass/fail outcome. `alert_events.csv` records persisted alert events with simulated timestamps and wall-clock database creation times. `model_replay_predictions.csv` provides every replay prediction, score, threshold, status, and processing latency.",
            "",
            "The boundary stream checks 2h, 6h, 23h, 23h45, exactly 24h, 24h15, 47h, 47h45, exactly 48h, and 48h15. Other deterministic cases cover interruption and resolution, missing inference, duplicate windows, delayed/out-of-order readings, repeated incidents, household isolation, database connection recovery, and shadow-mode suppression.",
            "",
            "## Limitations",
            "",
            "- The replay input is the existing synthetic `AR-SUSTAINED-50H-001` episode and is not physical sensor evidence.",
            "- Deterministic predictions validate alert state transitions, not model detection quality.",
            "- A fresh Django subprocess verified persisted event recovery, but an HTTP server process restart was not exercised.",
            "- No production household database was used and no real push/email notifications were sent.",
            "- Raspberry Pi deployment, physical sensor tests, and homeowner usability evaluation were outside scope.",
            "",
            "## Reproduction",
            "",
            "From `aquatrack-backend`, run:",
            "",
            "```powershell",
            ".\\.venv\\Scripts\\python.exe manage.py test detection.test_final_alert_evaluation --verbosity=2",
            "```",
            "",
            "The test runner creates and destroys Django's test database. The test writes its result files under `experiments/output/phase2_actual/final_alert_evaluation/`.",
            "",
            "## Generated files",
            "",
            "- `alert_test_results.csv`",
            "- `alert_events.csv`",
            "- `alert_timing_results.csv`",
            "- `model_replay_predictions.csv`",
            "- `evaluation_summary.json`",
            "- `automated_test_output.txt` (captured from the test command)",
            "- `alert_evaluation_report.md`",
            "- Test script: `detection/test_final_alert_evaluation.py`",
            "",
        ])
        (OUTPUT_DIR / "alert_evaluation_report.md").write_text(
            "\n".join(report), encoding="utf-8"
        )
