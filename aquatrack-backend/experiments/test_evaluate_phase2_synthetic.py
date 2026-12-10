import unittest

import numpy as np
import pandas as pd

from evaluate_phase2_synthetic import (
    _alert_replay_for_episode,
    _episode,
    apply_scenario_episode,
    calculate_metrics,
    score_model,
)


class SyntheticEvaluationMetricTests(unittest.TestCase):
    def test_metrics_compute_confusion_rates_and_auc(self):
        labels = np.array([0, 0, 1, 1], dtype=np.int8)
        scores = np.array([0.1, 0.8, 0.7, 0.9])
        predictions = np.array([0, 1, 1, 1], dtype=np.int8)

        result = calculate_metrics(labels, scores, predictions)

        self.assertEqual(result["true_positives"], 2)
        self.assertEqual(result["true_negatives"], 1)
        self.assertEqual(result["false_positives"], 1)
        self.assertEqual(result["false_negatives"], 0)
        self.assertEqual(result["specificity"], 0.5)
        self.assertEqual(result["false_positive_rate"], 0.5)
        self.assertEqual(result["false_negative_rate"], 0.0)
        self.assertEqual(result["anomalous_window_count"], 3)
        self.assertEqual(result["anomalous_window_percent"], 75.0)
        self.assertEqual(result["roc_auc"], 0.75)
        self.assertAlmostEqual(result["pr_auc_average_precision"], 5 / 6)

    def test_metrics_reject_mixed_or_misaligned_inputs(self):
        with self.assertRaises(ValueError):
            calculate_metrics([0, -1], [0.1, 0.9], [0, 1])
        with self.assertRaises(ValueError):
            calculate_metrics([0, 1], [0.1], [0, 1])

    def test_scoring_conventions_match_training_for_all_model_families(self):
        class TensorLike:
            def __init__(self, value):
                self.value = value

            def numpy(self):
                return self.value

        class Autoencoder:
            def __call__(self, values, training=False):
                return TensorLike(values + 2.0)

        class IsolationForest:
            def score_samples(self, values):
                return np.full(len(values), -0.25)

        class OneClassSVM:
            def decision_function(self, values):
                return np.full((len(values), 1), -0.5)

        values = np.zeros((2, 120), dtype=np.float32)

        np.testing.assert_array_equal(
            score_model("Dense Autoencoder", Autoencoder(), values),
            np.full(2, 4.0),
        )
        np.testing.assert_array_equal(
            score_model("Isolation Forest", IsolationForest(), values),
            np.full(2, 0.25),
        )
        np.testing.assert_array_equal(
            score_model("One-Class SVM", OneClassSVM(), values),
            np.full(2, 0.5),
        )


class SyntheticEpisodePreparationTests(unittest.TestCase):
    def test_injection_is_deterministic_and_does_not_mutate_source(self):
        source = pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01T00:00:00Z", periods=4, freq="min"),
            "flow_rate": [0.0, 0.2, 0.0, 0.1],
            "pressure_level": [7.0, np.nan, 7.2, 7.1],
            "water_volume_last": [100.0, 100.2, 100.2, 100.3],
            "segment_id": [0, 0, 0, 0],
            "partition": ["test"] * 4,
        })
        original = source.copy(deep=True)
        scenario = {
            "scenario_id": "S04",
            "name": "Low-flow leakage",
            "truth_class": "synthetic_leak",
            "flow_mode": "additive_leak",
            "flow_modification": "Add flow",
            "pressure_modification": "Reduce pressure",
            "physical_justification": "Test",
        }

        first = apply_scenario_episode(
            source, source.loc[0, "timestamp"], _episode(4, 1.5, 0.10), scenario, 42
        )
        second = apply_scenario_episode(
            source, source.loc[0, "timestamp"], _episode(4, 1.5, 0.10), scenario, 42
        )

        pd.testing.assert_frame_equal(source, original)
        pd.testing.assert_series_equal(first["flow_rate"], second["flow_rate"])
        self.assertTrue(first["leak_injected"].all())
        self.assertTrue(first["pressure_level"].isna().iloc[1])
        self.assertTrue(first["flow_rate"].ge(source["flow_rate"]).all())
        self.assertEqual(first["timestamp"].tolist(), source["timestamp"].tolist())
        expected_volume = source["water_volume_last"] + (
            first["leak_flow_added_lpm"] / 60.0
        ).cumsum()
        np.testing.assert_allclose(first["water_volume_last_synthetic"], expected_volume)
        self.assertGreater(first.loc[0, "water_volume_last_synthetic"], 100.0)
        self.assertLess(first.loc[0, "water_volume_last_synthetic"], 100.03)
        self.assertTrue((first.loc[first["pressure_level"].notna(), "pressure_level"] <= 7.2).all())

    def test_scenario_ceiling_never_clips_observed_out_of_assumption_baseline(self):
        source = pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01T00:00:00Z", periods=2, freq="min"),
            "flow_rate": [29.9, 41.152],
            "pressure_level": [10.0, 10.0],
            "water_volume_last": [0.0, 1.0],
            "segment_id": [0, 0],
            "partition": ["test", "test"],
        })
        scenario = {
            "scenario_id": "S07",
            "name": "Severe leak",
            "truth_class": "synthetic_leak",
            "flow_mode": "additive_leak",
            "flow_modification": "Add flow",
            "pressure_modification": "Reduce pressure",
            "physical_justification": "Test",
        }

        modified = apply_scenario_episode(
            source, source.loc[0, "timestamp"], _episode(2, 28.0, 0.20), scenario, 42
        )

        self.assertLessEqual(modified.loc[0, "flow_rate"], 30.0)
        self.assertEqual(modified.loc[1, "flow_rate"], 41.152)
        self.assertTrue(modified["leak_injected"].all())


class AlertReplayTests(unittest.TestCase):
    @staticmethod
    def prediction_rows(end_times, anomaly_flags):
        return pd.DataFrame({
            "window_start_utc": [
                (end - pd.Timedelta(minutes=59)).isoformat() for end in end_times
            ],
            "window_end_utc": [end.isoformat() for end in end_times],
            "is_anomaly": anomaly_flags,
        })

    def test_sustained_flags_reach_both_persistence_stages(self):
        first = pd.Timestamp("2026-01-01T00:59:00Z")
        end_times = [first + pd.Timedelta(minutes=15 * index) for index in range(197)]
        result = _alert_replay_for_episode(
            self.prediction_rows(end_times, [1] * len(end_times)),
            first - pd.Timedelta(minutes=59),
            end_times[-1],
            "AR-SUSTAINED-50H",
            "Isolation Forest",
        )

        self.assertEqual(result["stage1_warning_count_24h"], 1)
        self.assertEqual(result["stage2_warning_count_48h"], 1)
        self.assertEqual(result["stage2_first_utc"], end_times[192].isoformat())

    def test_missing_scored_interval_does_not_extend_anomaly_persistence(self):
        start = pd.Timestamp("2026-01-01T00:00:00Z")
        end_times = [
            start,
            start + pd.Timedelta(minutes=15),
            start + pd.Timedelta(minutes=30),
            start + pd.Timedelta(minutes=120),
        ]
        result = _alert_replay_for_episode(
            self.prediction_rows(end_times, [1, 1, 1, 1]),
            start,
            end_times[-1],
            "AR-MISSING-SENSOR",
            "Isolation Forest",
        )

        self.assertEqual(result["alert_episodes_started"], 2)
        self.assertEqual(result["stage1_warning_count_24h"], 0)
        self.assertEqual(result["stage2_warning_count_48h"], 0)


if __name__ == "__main__":
    unittest.main()
