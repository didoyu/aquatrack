import unittest

import numpy as np
import pandas as pd

from preprocess_actual_data import (
    build_windows,
    fit_training_scaler,
    partition_minutes,
    prepare_minute_records,
)


def minute_readings(count: int) -> pd.DataFrame:
    timestamps = pd.date_range("2026-01-01T00:00:00Z", periods=count, freq="min")
    return pd.DataFrame({
        "timestamp": timestamps,
        "flow_rate": np.arange(count, dtype=float),
        "pressure_level": np.arange(count, dtype=float) + 10,
        "water_volume": np.arange(count, dtype=float) * 3,
        "sampling_interval": 60,
        "leak_label": np.nan,
    })


class PrepareMinuteRecordsTests(unittest.TestCase):
    def test_duplicates_are_collapsed_and_cumulative_volume_uses_last_value(self):
        source = pd.DataFrame({
            "timestamp": ["2026-01-01T00:00:05Z", "2026-01-01T00:00:05Z",
                          "2026-01-01T00:01:05Z"],
            "flow_rate": [2.0, 4.0, 6.0],
            "pressure_level": [10.0, 14.0, 18.0],
            "water_volume": [100.0, 105.0, 120.0],
            "sampling_interval": [5, 5, 5],
            "leak_label": [np.nan, np.nan, np.nan],
        })

        minutes, stats = prepare_minute_records(source)

        self.assertEqual(stats["duplicate_rows_collapsed"], 1)
        self.assertEqual(stats["processed_record_count"], 2)
        self.assertEqual(minutes.loc[0, "flow_rate"], 3.0)
        self.assertEqual(minutes.loc[0, "pressure_level"], 12.0)
        self.assertEqual(minutes.loc[0, "water_volume_last"], 105.0)

    def test_only_short_internal_pressure_gaps_are_interpolated(self):
        source = minute_readings(7)
        source["pressure_level"] = [10.0, np.nan, 12.0, np.nan, np.nan, np.nan, 16.0]

        minutes, stats = prepare_minute_records(source, gap_threshold_seconds=60)

        self.assertEqual(stats["pressure_minutes_imputed"], 1)
        self.assertEqual(minutes.loc[1, "pressure_level"], 11.0)
        self.assertTrue(minutes.loc[1, "pressure_was_imputed"])
        self.assertTrue(minutes.loc[3:5, "pressure_level"].isna().all())

    def test_long_collection_gap_splits_segments(self):
        source = minute_readings(4)
        source.loc[2:, "timestamp"] += pd.Timedelta(minutes=2)

        minutes, stats = prepare_minute_records(source)

        self.assertEqual(stats["collection_gap_count"], 1)
        self.assertEqual(stats["gap_segment_count"], 2)
        self.assertEqual(minutes["segment_id"].nunique(), 2)


class WindowPreparationTests(unittest.TestCase):
    def test_partitions_precede_windows_and_features_are_scaled_from_training_only(self):
        minutes = minute_readings(600)
        partitioned, sizes = partition_minutes(minutes.assign(
            water_volume_last=minutes["water_volume"],
            source_reading_count=12,
            segment_id=0,
            pressure_was_imputed=False,
        ))
        scaler, scaler_rows = fit_training_scaler(partitioned)
        partitioned.loc[partitioned["partition"].eq("validation"), "flow_rate"] += 1_000_000
        validation_windows, counts = build_windows(partitioned, scaler)

        self.assertEqual(sizes["train"]["minute_records"], 420)
        self.assertEqual(sizes["validation"]["minute_records"], 90)
        self.assertEqual(sizes["test"]["minute_records"], 90)
        self.assertEqual(scaler_rows, 420)
        self.assertEqual(scaler.mean_[0], 209.5)
        self.assertGreater(validation_windows["validation"]["X"][0, 0], 8_000)
        self.assertEqual(validation_windows["train"]["X"].shape[1], 120)
        self.assertEqual(counts["train"]["complete_windows"], 25)
        self.assertEqual(counts["validation"]["complete_windows"], 3)
        self.assertEqual(counts["test"]["complete_windows"], 3)

    def test_windows_crossing_a_segment_boundary_are_excluded(self):
        minutes = minute_readings(180)
        minute_frame, _ = prepare_minute_records(minutes)
        partitioned, _ = partition_minutes(minute_frame)
        scaler, _ = fit_training_scaler(partitioned)
        partitioned.loc[partitioned["timestamp"] >= "2026-01-01T01:30:00Z", "segment_id"] = 1

        windows, counts = build_windows(partitioned, scaler)

        self.assertGreater(counts["train"]["excluded_for_collection_gaps"], 0)
        self.assertTrue(
            all(values["X"].shape[1] == 120 for values in windows.values())
        )


if __name__ == "__main__":
    unittest.main()
