import tempfile
import unittest
from pathlib import Path

import numpy as np

from train_phase2_models import (
    _write_human_report,
    make_prediction_frame,
    select_threshold,
    summarize_scores,
)


class Phase2TrainingUtilityTests(unittest.TestCase):
    def test_threshold_uses_validation_higher_percentile(self):
        threshold = select_threshold(np.arange(1, 101, dtype=float))

        self.assertEqual(threshold, 96.0)

    def test_flag_rate_is_not_reported_as_accuracy(self):
        result = summarize_scores(np.array([0.1, 0.2, 0.3, 0.4]), 0.3)

        self.assertEqual(result["flagged_anomaly_count"], 2)
        self.assertEqual(result["flagged_anomaly_percent"], 50.0)
        self.assertNotIn("accuracy", result)
        self.assertNotIn("precision", result)

    def test_predictions_keep_window_timestamps_and_threshold(self):
        windows = {
            "X": np.zeros((2, 120), dtype=np.float32),
            "window_start_utc": np.array(["2026-01-01T00:00:00+00:00",
                                          "2026-01-01T00:15:00+00:00"]),
            "window_end_utc": np.array(["2026-01-01T00:59:00+00:00",
                                        "2026-01-01T01:14:00+00:00"]),
            "segment_id": np.array([0, 0], dtype=np.int32),
        }

        predictions = make_prediction_frame(
            "test", "One-Class SVM", windows, np.array([0.1, 0.9]), 0.5
        )

        self.assertEqual(list(predictions["window_end_utc"]), list(windows["window_end_utc"]))
        self.assertEqual(predictions["flagged_anomaly"].tolist(), [False, True])
        self.assertTrue((predictions["threshold"] == 0.5).all())

    def test_threshold_rejects_empty_or_nonfinite_scores(self):
        for scores in ([], [1.0, np.nan]):
            with self.subTest(scores=scores), self.assertRaises(ValueError):
                select_threshold(scores)

    def test_human_report_reads_benchmark_resource_metrics(self):
        summary = {
            "input_directory": "prepared",
            "window_counts": {"train": 1, "validation": 1, "test": 1},
            "feature_count": 120,
            "zero_flow_profile": {
                "all": {
                    "zero_or_near_zero_percent_le_0_05_lpm": 97.9,
                    "exact_zero_percent": 97.8,
                }
            },
            "models": {
                "Dense Autoencoder": {
                    "threshold": 0.5,
                    "validation": {
                        "flagged_anomaly_count": 1,
                        "window_count": 1,
                        "flagged_anomaly_percent": 100.0,
                    },
                    "test": {
                        "flagged_anomaly_count": 0,
                        "window_count": 1,
                        "flagged_anomaly_percent": 0.0,
                    },
                }
            },
            "performance": {
                "Dense Autoencoder": {
                    "training_seconds": 1.25,
                    "training_resource_usage": {
                        "process_cpu_seconds": 1.0,
                        "rss_peak_sampled_bytes": 1024 * 1024,
                    },
                    "model_file_size_bytes": 100,
                }
            },
            "errors": [],
            "output_files": {"model": "model.keras"},
        }

        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.md"
            _write_human_report(report_path, summary)
            report = report_path.read_text(encoding="utf-8")

        self.assertIn("| Dense Autoencoder | 1.250 | 1.000 | 1.0 | 100 |", report)


if __name__ == "__main__":
    unittest.main()
