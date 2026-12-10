from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from sklearn.preprocessing import StandardScaler

from detection.models import AlertNotification, LeakDetection, Phase2Prediction
from detection.phase2_inference import (
    ARTIFACT_DIR,
    EXPECTED_THRESHOLDS,
    MODEL_VERSION_BY_NAME,
    infer_phase2_for_reading,
    load_phase2_model_artifacts,
    score_phase2_window,
)
from detection.ml_inference import load_model_artifacts
from detection.services import process_readings
from experiments.preprocess_actual_data import prepare_minute_records
from monitoring.models import Device, Household, Sensor, WaterReading
from monitoring.services.phase2_features import prepare_live_window


def raw_records(start, pressure_missing_minutes=()):
    rows = []
    volume = 0.0
    for minute in range(60):
        for sample in range(12):
            seconds = 2 + sample * 5
            timestamp = start + timedelta(minutes=minute, seconds=seconds)
            index = minute * 12 + sample
            volume += 0.001
            rows.append({
                "timestamp": timestamp,
                "flow_rate": (index % 7) * 0.1,
                "pressure_level": (
                    None if minute in pressure_missing_minutes
                    else 6.0 + minute * 0.01 + sample * 0.001
                ),
                "water_volume": volume,
                "sampling_interval": 5,
                "leak_label": None,
            })
    return rows


class Phase2FeatureConsistencyTests(TestCase):
    def test_live_features_match_offline_preprocessing_and_scaling(self):
        start = pd.Timestamp("2026-01-01T00:00:00Z")
        source = pd.DataFrame(raw_records(start.to_pydatetime()))
        scaler = StandardScaler().fit(np.array([[0.0, 6.0], [1.0, 7.0]]))

        live, reason = prepare_live_window(
            source.to_dict("records"), start + pd.Timedelta(minutes=59), scaler
        )
        minutes, _ = prepare_minute_records(source)
        expected = scaler.transform(
            minutes[["flow_rate", "pressure_level"]].to_numpy(dtype=np.float64)
        ).reshape(1, -1)

        self.assertIsNone(reason)
        np.testing.assert_allclose(live, expected, rtol=0, atol=1e-6)

    def test_pressure_interpolation_matches_training_limit(self):
        start = pd.Timestamp("2026-01-01T00:00:00Z")
        scaler = StandardScaler().fit(np.array([[0.0, 6.0], [1.0, 7.0]]))
        short_gap = raw_records(start.to_pydatetime(), pressure_missing_minutes={30})
        long_gap = raw_records(start.to_pydatetime(), pressure_missing_minutes={30, 31, 32})

        short_features, short_reason = prepare_live_window(
            short_gap, start + pd.Timedelta(minutes=59), scaler
        )
        long_features, long_reason = prepare_live_window(
            long_gap, start + pd.Timedelta(minutes=59), scaler
        )

        self.assertIsNone(short_reason)
        self.assertEqual(short_features.shape, (1, 120))
        self.assertIsNone(long_features)
        self.assertEqual(long_reason, "missing_features")

    def test_collection_gap_prevents_window_creation(self):
        start = pd.Timestamp("2026-01-01T00:00:00Z")
        rows = [
            row for row in raw_records(start.to_pydatetime())
            if row["timestamp"].minute != 30
        ]
        scaler = StandardScaler().fit(np.array([[0.0, 6.0], [1.0, 7.0]]))

        features, reason = prepare_live_window(
            rows, start + pd.Timedelta(minutes=59), scaler
        )

        self.assertIsNone(features)
        self.assertEqual(reason, "incomplete_minute_coverage")


class Phase2InferenceIntegrationTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            email="phase2@example.com", password="test-password-123"
        )
        self.household = Household.objects.create(owner=user, name="Phase 2 test home")
        device = Device(household=self.household, device_name="phase2-test")
        device.generate_key()
        device.save()
        self.sensor = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)

    def config(self, **overrides):
        return {
            **settings.AQUATRACK,
            "EXPERIMENTAL_ML_ENABLED": True,
            "ML_PROFILE": "phase2_actual",
            "ML_PHASE2_MODEL": "Isolation Forest",
            "ML_MODE": "shadow",
            "ML_HOUSEHOLD_ID": self.household.pk,
            **overrides,
        }

    def insert_window(self, start, minutes=60, pressure_missing_minutes=()):
        readings = []
        volume = 0.0
        for minute in range(minutes):
            for sample in range(12):
                seconds = 2 + sample * 5
                timestamp = start + timedelta(minutes=minute, seconds=seconds)
                index = minute * 12 + sample
                volume += 0.001
                readings.append(WaterReading(
                    sensor=self.sensor,
                    household=self.household,
                    timestamp=timestamp,
                    flow_rate=(index % 7) * 0.1,
                    pressure_level=(
                        None if minute in pressure_missing_minutes
                        else 6.0 + minute * 0.01 + sample * 0.001
                    ),
                    water_volume=volume,
                    sampling_interval=5,
                ))
        WaterReading.objects.bulk_create(readings)

    @staticmethod
    def timestamp():
        return timezone.make_aware(datetime(2026, 1, 1, 0, 0))

    def test_real_artifacts_load_score_and_shadow_prediction_is_idempotent(self):
        start = self.timestamp()
        self.insert_window(start)
        trigger = WaterReading.objects.create(
            sensor=self.sensor,
            household=self.household,
            timestamp=start + timedelta(hours=1, seconds=2),
            flow_rate=0.0,
            pressure_level=6.5,
            sampling_interval=5,
        )
        with override_settings(AQUATRACK=self.config()):
            status = load_phase2_model_artifacts(force_reload=True)
            self.assertTrue(status["loaded"], status["error"])
            process_readings(self.household.pk, [trigger])

            prediction = Phase2Prediction.objects.get(household=self.household)
            self.assertEqual(prediction.status, Phase2Prediction.Status.SCORED)
            self.assertEqual(prediction.mode, Phase2Prediction.Mode.SHADOW)
            self.assertEqual(prediction.model_version, MODEL_VERSION_BY_NAME["Isolation Forest"])
            self.assertEqual(prediction.threshold, EXPECTED_THRESHOLDS["Isolation Forest"])
            self.assertTrue(np.isfinite(prediction.anomaly_score))
            self.assertFalse(LeakDetection.objects.exists())
            self.assertFalse(AlertNotification.objects.exists())
            self.assertFalse(WaterReading.objects.get(pk=trigger.pk).is_anomalous)

            duplicate = infer_phase2_for_reading(trigger)
            self.assertIsNone(duplicate)
            self.assertEqual(Phase2Prediction.objects.filter(household=self.household).count(), 1)

    def test_model_score_uses_negative_decision_function(self):
        config = self.config(ML_PHASE2_MODEL="One-Class SVM")
        with override_settings(AQUATRACK=config):
            status = load_phase2_model_artifacts(force_reload=True)
            self.assertTrue(status["loaded"], status["error"])
        import joblib

        model = joblib.load(ARTIFACT_DIR / "one_class_svm.joblib")
        features = np.zeros((1, 120), dtype=np.float32)

        with override_settings(AQUATRACK=config):
            score, flagged = score_phase2_window(features)

        self.assertAlmostEqual(score, float(-model.decision_function(features)[0]))
        self.assertEqual(flagged, score >= EXPECTED_THRESHOLDS["One-Class SVM"])

    def test_isolation_forest_matches_saved_offline_evaluation_predictions(self):
        config = self.config(ML_PHASE2_MODEL="Isolation Forest")
        with override_settings(AQUATRACK=config):
            status = load_phase2_model_artifacts(force_reload=True)
            self.assertTrue(status["loaded"], status["error"])
            self.assertEqual(status["threshold"], EXPECTED_THRESHOLDS["Isolation Forest"])
            with np.load(
                ARTIFACT_DIR.parent / "synthetic_evaluation" / "evaluation_windows.npz",
                allow_pickle=False,
            ) as windows:
                X = windows["X"].copy()
                window_ids = windows["window_id"].astype(str)
            saved = pd.read_csv(
                ARTIFACT_DIR.parent / "synthetic_evaluation" / "model_predictions.csv"
            )
            saved = saved.loc[saved["model"].eq("Isolation Forest")].set_index("window_id")
            self.assertEqual(len(X), len(saved))
            for index, window_id in enumerate(window_ids):
                expected = saved.loc[window_id]
                score, is_anomalous = score_phase2_window(X[index:index + 1])
                self.assertAlmostEqual(
                    score, float(expected["anomaly_score"]), delta=1e-12
                )
                self.assertEqual(is_anomalous, bool(expected["is_anomaly"]))

    def test_phase2_model_switching_keeps_thresholds_and_versions_separate(self):
        selections = (
            "Isolation Forest",
            "One-Class SVM",
            "Dense Autoencoder",
            "Isolation Forest",
        )
        for selected in selections:
            with self.subTest(model=selected), override_settings(
                AQUATRACK=self.config(ML_PHASE2_MODEL=selected)
            ):
                status = load_phase2_model_artifacts(force_reload=True)
                self.assertTrue(status["loaded"], status["error"])
                self.assertEqual(status["model"], selected)
                self.assertEqual(status["model_version"], MODEL_VERSION_BY_NAME[selected])
                self.assertEqual(status["threshold"], EXPECTED_THRESHOLDS[selected])

    def test_insufficient_live_window_is_recorded_but_not_anomaly(self):
        start = self.timestamp()
        self.insert_window(start, minutes=59)
        trigger = WaterReading.objects.create(
            sensor=self.sensor,
            household=self.household,
            timestamp=start + timedelta(hours=1, seconds=2),
            flow_rate=0.0,
            pressure_level=6.5,
            sampling_interval=5,
        )
        with override_settings(AQUATRACK=self.config()):
            process_readings(self.household.pk, [trigger])

        prediction = Phase2Prediction.objects.get(household=self.household)
        self.assertEqual(prediction.status, Phase2Prediction.Status.INSUFFICIENT)
        self.assertIsNone(prediction.is_anomalous)
        self.assertEqual(prediction.insufficiency_reason, "incomplete_minute_coverage")
        self.assertFalse(LeakDetection.objects.exists())
        self.assertFalse(AlertNotification.objects.exists())

    def test_legacy_profile_does_not_invoke_phase2_and_keeps_previous_model(self):
        trigger_time = self.timestamp().replace(minute=15)
        trigger = WaterReading.objects.create(
            sensor=self.sensor, household=self.household, timestamp=trigger_time,
            flow_rate=0.0, pressure_level=6.5, sampling_interval=5,
        )
        legacy_config = self.config(ML_PROFILE="legacy")
        with override_settings(AQUATRACK=legacy_config), patch(
            "detection.services.infer_phase2_for_reading"
        ) as phase2, patch("detection.services.predict_anomaly", return_value=None):
            process_readings(self.household.pk, [trigger])

        phase2.assert_not_called()
        self.assertFalse(Phase2Prediction.objects.exists())
        legacy_status = load_model_artifacts(force_reload=True)
        self.assertTrue(legacy_status["loaded"], legacy_status["error"])

    def test_phase2_inference_is_scoped_to_the_configured_household(self):
        other_user = get_user_model().objects.create_user(
            email="other-phase2@example.com", password="test-password-123"
        )
        other_household = Household.objects.create(owner=other_user, name="Other home")
        other_device = Device(household=other_household, device_name="other-phase2-test")
        other_device.generate_key()
        other_device.save()
        other_sensor = Sensor.objects.create(
            device=other_device, sensor_type=Sensor.SensorType.FLOW
        )
        reading = WaterReading.objects.create(
            sensor=other_sensor,
            household=other_household,
            timestamp=self.timestamp().replace(minute=15),
            flow_rate=0.0,
            pressure_level=6.5,
            sampling_interval=5,
        )

        with override_settings(AQUATRACK=self.config()):
            result = infer_phase2_for_reading(reading)

        self.assertIsNone(result)
        self.assertFalse(Phase2Prediction.objects.exists())

    def _active_prediction(self, window_end, is_anomalous=True):
        return Phase2Prediction(
            household=self.household,
            model_version=MODEL_VERSION_BY_NAME["Isolation Forest"],
            window_start=window_end - timedelta(minutes=59),
            window_end=window_end,
            status=Phase2Prediction.Status.SCORED,
            mode=Phase2Prediction.Mode.ACTIVE,
            anomaly_score=0.6,
            threshold=EXPECTED_THRESHOLDS["Isolation Forest"],
            is_anomalous=is_anomalous,
        )

    def test_active_predictions_keep_existing_24_and_48_hour_alert_stages(self):
        start = self.timestamp() - timedelta(days=3)
        start = start.replace(minute=(start.minute // 15) * 15)
        config = self.config(ML_MODE="active")

        with override_settings(AQUATRACK=config):
            for index in range(193):
                timestamp = start + timedelta(minutes=index * 15)
                reading = WaterReading.objects.create(
                    sensor=self.sensor, household=self.household, timestamp=timestamp,
                    flow_rate=0.0, pressure_level=6.5, sampling_interval=5,
                )
                prediction = self._active_prediction(timestamp - timedelta(minutes=1))
                with patch(
                    "detection.services.infer_phase2_for_reading",
                    return_value=prediction,
                ):
                    process_readings(self.household.pk, [reading])

        leak = LeakDetection.objects.get(household=self.household)
        self.assertEqual(leak.stage, 2)
        self.assertGreaterEqual(leak.anomaly_score, 0.0)
        self.assertLessEqual(leak.anomaly_score, 1.0)
        self.assertEqual(
            set(AlertNotification.objects.values_list("alert_type", flat=True)),
            {AlertNotification.AlertType.STAGE1, AlertNotification.AlertType.STAGE2},
        )

    def test_long_reading_gap_does_not_extend_phase2_event(self):
        start = self.timestamp() - timedelta(days=2)
        config = self.config(ML_MODE="active")
        with override_settings(AQUATRACK=config):
            for timestamp in (start, start + timedelta(hours=31)):
                reading = WaterReading.objects.create(
                    sensor=self.sensor, household=self.household, timestamp=timestamp,
                    flow_rate=0.0, pressure_level=6.5, sampling_interval=5,
                )
                prediction = self._active_prediction(timestamp - timedelta(minutes=1))
                with patch(
                    "detection.services.infer_phase2_for_reading",
                    return_value=prediction,
                ):
                    process_readings(self.household.pk, [reading])

        events = list(LeakDetection.objects.filter(household=self.household).order_by("detected_at"))
        self.assertEqual(len(events), 2)
        self.assertIsNotNone(events[0].resolved_at)
        self.assertEqual(events[1].stage, 0)
        self.assertFalse(AlertNotification.objects.filter(
            alert_type__in=[
                AlertNotification.AlertType.STAGE1,
                AlertNotification.AlertType.STAGE2,
            ]
        ).exists())
