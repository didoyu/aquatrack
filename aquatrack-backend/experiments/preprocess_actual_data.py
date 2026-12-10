"""Prepare unlabeled household readings for Phase 2 model review."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent
BACKEND_ROOT = ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from monitoring.services.phase2_features import aggregate_segmented_minutes


DEFAULT_INPUT = ROOT / "output" / "household_2.csv"
DEFAULT_OUTPUT = ROOT / "output" / "phase2_actual"
FEATURES = ("flow_rate", "pressure_level")
REQUIRED_COLUMNS = ("timestamp", "flow_rate", "pressure_level", "water_volume",
                    "sampling_interval", "leak_label")
WINDOW_MINUTES = 60
STRIDE_MINUTES = 15
GAP_THRESHOLD_SECONDS = 60
PRESSURE_INTERPOLATION_LIMIT_MINUTES = 2


def _last_non_null(values: pd.Series):
    values = values.dropna()
    return values.iloc[-1] if not values.empty else np.nan


def _consensus_label(values: pd.Series):
    labels = pd.Series(values).dropna().unique()
    return labels[0] if len(labels) == 1 else np.nan


def prepare_minute_records(
    source: pd.DataFrame,
    gap_threshold_seconds: int = GAP_THRESHOLD_SECONDS,
    pressure_interpolation_limit_minutes: int = PRESSURE_INTERPOLATION_LIMIT_MINUTES,
) -> tuple[pd.DataFrame, dict]:
    missing_before = {column: int(source[column].isna().sum()) for column in source.columns}
    absent = sorted(set(REQUIRED_COLUMNS) - set(source.columns))
    if absent:
        raise ValueError(f"Input is missing required columns: {', '.join(absent)}")
    if gap_threshold_seconds <= 0 or pressure_interpolation_limit_minutes < 0:
        raise ValueError("Gap threshold must be positive and interpolation limit nonnegative")

    frame = source.copy()
    frame["_source_order"] = np.arange(len(frame))
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    invalid_timestamp_rows = int(frame["timestamp"].isna().sum())
    frame = frame.loc[frame["timestamp"].notna()].copy()

    for column in ("flow_rate", "pressure_level", "water_volume",
                   "sampling_interval", "leak_label"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame = frame.sort_values(
        ["timestamp", "_source_order"], kind="mergesort"
    ).reset_index(drop=True)
    valid_timestamp_rows = len(frame)
    duplicate_rows_collapsed = valid_timestamp_rows - int(frame["timestamp"].nunique())
    duplicate_sizes = frame.groupby("timestamp", sort=True).size()
    duplicate_timestamps = duplicate_sizes[duplicate_sizes > 1].index
    duplicate_groups = int(len(duplicate_timestamps))

    def conflicting_group(group: pd.DataFrame) -> bool:
        return any(group[column].dropna().nunique() > 1
                   for column in ("flow_rate", "pressure_level", "water_volume"))

    conflicting_duplicate_groups = 0
    if duplicate_rows_collapsed:
        conflicting_duplicate_groups = sum(
            conflicting_group(group)
            for _, group in frame.loc[frame["timestamp"].isin(duplicate_timestamps)]
            .groupby("timestamp", sort=True)
        )
        frame = frame.groupby("timestamp", sort=True).agg(
            flow_rate=("flow_rate", "mean"),
            pressure_level=("pressure_level", "mean"),
            water_volume=("water_volume", _last_non_null),
            sampling_interval=("sampling_interval", _last_non_null),
            leak_label=("leak_label", _consensus_label),
        ).reset_index()
    else:
        frame = frame.drop(columns="_source_order").reset_index(drop=True)

    deltas = frame["timestamp"].diff().dt.total_seconds()
    gap_rows = np.flatnonzero(deltas.to_numpy() > gap_threshold_seconds)
    gap_events = [
        {
            "after_utc": frame.iloc[index - 1]["timestamp"].isoformat(),
            "before_utc": frame.iloc[index]["timestamp"].isoformat(),
            "duration_seconds": round(float(deltas.iloc[index]), 3),
        }
        for index in gap_rows
    ]
    frame["segment_id"] = deltas.gt(gap_threshold_seconds).cumsum().astype(int)

    minutes, empty_minute_bins, missing_after_aggregation = aggregate_segmented_minutes(
        frame, pressure_interpolation_limit_minutes
    )
    if not frame.empty and not minutes.empty:
        first_minute = frame["timestamp"].min().floor("min")
        last_minute = frame["timestamp"].max().floor("min")
        minute_bins_in_range = int(
            (last_minute - first_minute).total_seconds() // 60
        ) + 1
        unobserved_minute_bins = minute_bins_in_range - int(minutes["timestamp"].nunique())
    else:
        minute_bins_in_range = 0
        unobserved_minute_bins = 0

    volume_deltas = frame["water_volume"].diff()
    stats = {
        "original_record_count": int(len(source)),
        "invalid_timestamp_rows_excluded": invalid_timestamp_rows,
        "duplicate_timestamp_groups": duplicate_groups,
        "duplicate_rows_collapsed": duplicate_rows_collapsed,
        "conflicting_duplicate_groups_averaged": int(conflicting_duplicate_groups),
        "excluded_reading_count": invalid_timestamp_rows + duplicate_rows_collapsed,
        "processed_record_count": int(len(minutes)),
        "empty_minute_bins_omitted": empty_minute_bins,
        "missing_values_before": missing_before,
        "missing_values_after_aggregation_before_pressure_fill": missing_after_aggregation,
        "missing_values_after_preprocessing": {
            column: int(minutes[column].isna().sum()) for column in minutes.columns
        },
        "pressure_minutes_imputed": int(minutes["pressure_was_imputed"].sum()) if not minutes.empty else 0,
        "water_volume_decreases_after_sorting": int(volume_deltas.lt(0).sum()),
        "gap_threshold_seconds": int(gap_threshold_seconds),
        "collection_gap_count": len(gap_events),
        "collection_gaps": gap_events,
        "gap_segment_count": int(frame["segment_id"].nunique()),
        "minute_bins_in_endpoint_range": minute_bins_in_range,
        "unobserved_minute_bins_in_endpoint_range": unobserved_minute_bins,
        "first_timestamp_utc": frame["timestamp"].iloc[0].isoformat() if not frame.empty else None,
        "last_timestamp_utc": frame["timestamp"].iloc[-1].isoformat() if not frame.empty else None,
        "collection_duration_days": (
            float((frame["timestamp"].iloc[-1] - frame["timestamp"].iloc[0]).total_seconds() / 86400)
            if len(frame) > 1 else 0.0
        ),
    }
    return minutes, stats


def partition_minutes(minutes: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    partitioned = minutes.copy().reset_index(drop=True)
    total = len(partitioned)
    train_end = int(total * 0.70)
    validation_end = int(total * 0.85)
    partitioned["partition"] = "test"
    partitioned.loc[partitioned.index < train_end, "partition"] = "train"
    partitioned.loc[
        (partitioned.index >= train_end) & (partitioned.index < validation_end),
        "partition",
    ] = "validation"

    ranges = {}
    for name in ("train", "validation", "test"):
        subset = partitioned.loc[partitioned["partition"].eq(name)]
        ranges[name] = {
            "minute_records": int(len(subset)),
            "first_timestamp_utc": subset["timestamp"].iloc[0].isoformat() if not subset.empty else None,
            "last_timestamp_utc": subset["timestamp"].iloc[-1].isoformat() if not subset.empty else None,
        }
    return partitioned, ranges


def fit_training_scaler(partitioned: pd.DataFrame) -> tuple[StandardScaler, int]:
    training = partitioned.loc[partitioned["partition"].eq("train"), list(FEATURES)]
    complete_training = training.dropna()
    if complete_training.empty:
        raise ValueError("No complete flow/pressure rows are available in the training partition")
    scaler = StandardScaler()
    scaler.fit(complete_training.to_numpy(dtype=np.float64))
    return scaler, int(len(complete_training))


def build_windows(
    partitioned: pd.DataFrame,
    scaler: StandardScaler,
    window_minutes: int = WINDOW_MINUTES,
    stride_minutes: int = STRIDE_MINUTES,
) -> tuple[dict, dict]:
    if window_minutes <= 0 or stride_minutes <= 0:
        raise ValueError("Window size and stride must be positive")

    results = {}
    counts = {}
    for partition_name in ("train", "validation", "test"):
        subset = partitioned.loc[
            partitioned["partition"].eq(partition_name)
        ].sort_values("timestamp", kind="mergesort")
        rows = subset.reset_index(drop=True)
        features = []
        starts = []
        ends = []
        segment_ids = []
        considered = 0
        excluded_collection_gaps = 0
        excluded_missing_features = 0
        if len(rows) >= window_minutes:
            for start in range(0, len(rows) - window_minutes + 1, stride_minutes):
                considered += 1
                window = rows.iloc[start:start + window_minutes]
                timestamps = window["timestamp"]
                contiguous_minutes = bool(
                    timestamps.diff().iloc[1:].eq(pd.Timedelta(minutes=1)).all()
                )
                one_segment = window["segment_id"].nunique() == 1
                if not contiguous_minutes or not one_segment:
                    excluded_collection_gaps += 1
                    continue
                matrix = window.loc[:, FEATURES].to_numpy(dtype=np.float64)
                if not np.isfinite(matrix).all():
                    excluded_missing_features += 1
                    continue
                features.append(scaler.transform(matrix).reshape(-1))
                starts.append(timestamps.iloc[0].isoformat())
                ends.append(timestamps.iloc[-1].isoformat())
                segment_ids.append(int(window["segment_id"].iloc[0]))

        matrix = np.asarray(features, dtype=np.float32).reshape(
            len(features), window_minutes * len(FEATURES)
        )
        results[partition_name] = {
            "X": matrix,
            "window_start_utc": np.asarray(starts, dtype="U40"),
            "window_end_utc": np.asarray(ends, dtype="U40"),
            "segment_id": np.asarray(segment_ids, dtype=np.int32),
        }
        counts[partition_name] = {
            "candidate_windows": considered,
            "excluded_for_collection_gaps": excluded_collection_gaps,
            "excluded_for_missing_features": excluded_missing_features,
            "complete_windows": int(len(features)),
            "input_features_per_window": int(window_minutes * len(FEATURES)),
        }
    return results, counts


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def preprocess_file(
    input_path: Path = DEFAULT_INPUT,
    output_dir: Path = DEFAULT_OUTPUT,
    gap_threshold_seconds: int = GAP_THRESHOLD_SECONDS,
    pressure_interpolation_limit_minutes: int = PRESSURE_INTERPOLATION_LIMIT_MINUTES,
) -> dict:
    input_path = Path(input_path).resolve()
    output_dir = Path(output_dir).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Input dataset does not exist: {input_path}")
    output_dir.mkdir(parents=True, exist_ok=True)

    source = pd.read_csv(input_path)
    minutes, preprocessing_stats = prepare_minute_records(
        source,
        gap_threshold_seconds=gap_threshold_seconds,
        pressure_interpolation_limit_minutes=pressure_interpolation_limit_minutes,
    )
    partitioned, partition_ranges = partition_minutes(minutes)
    scaler, scaler_rows = fit_training_scaler(partitioned)
    windows, window_stats = build_windows(partitioned, scaler)

    minute_path = output_dir / "minute_aggregates.csv"
    scaler_path = output_dir / "feature_scaler.joblib"
    feature_names_path = output_dir / "window_feature_names.json"
    report_path = output_dir / "preprocessing_report.json"
    partitioned.to_csv(minute_path, index=False)
    joblib.dump(scaler, scaler_path)

    feature_names = [
        f"minute_{minute_index:02d}_{feature}"
        for minute_index in range(WINDOW_MINUTES)
        for feature in FEATURES
    ]
    feature_names_path.write_text(json.dumps(feature_names, indent=2), encoding="utf-8")
    window_paths = {}
    for partition_name, content in windows.items():
        path = output_dir / f"{partition_name}_windows.npz"
        np.savez_compressed(
            path,
            X=content["X"],
            window_start_utc=content["window_start_utc"],
            window_end_utc=content["window_end_utc"],
            segment_id=content["segment_id"],
        )
        window_paths[partition_name] = str(path)

    report = {
        "source_csv": str(input_path),
        "source_sha256": _sha256(input_path),
        "output_directory": str(output_dir),
        "original_record_count": preprocessing_stats["original_record_count"],
        "processed_record_count": preprocessing_stats["processed_record_count"],
        "excluded_reading_count": preprocessing_stats["excluded_reading_count"],
        "invalid_timestamp_rows_excluded": preprocessing_stats["invalid_timestamp_rows_excluded"],
        "duplicate_timestamp_groups": preprocessing_stats["duplicate_timestamp_groups"],
        "duplicate_rows_collapsed": preprocessing_stats["duplicate_rows_collapsed"],
        "conflicting_duplicate_groups_averaged": preprocessing_stats[
            "conflicting_duplicate_groups_averaged"
        ],
        "collection_duration": {
            "first_timestamp_utc": preprocessing_stats["first_timestamp_utc"],
            "last_timestamp_utc": preprocessing_stats["last_timestamp_utc"],
            "elapsed_days": preprocessing_stats["collection_duration_days"],
        },
        "collection_gap_policy": {
            "new_segment_if_gap_exceeds_seconds": preprocessing_stats["gap_threshold_seconds"],
            "segment_count": preprocessing_stats["gap_segment_count"],
            "gap_count": preprocessing_stats["collection_gap_count"],
            "gaps": preprocessing_stats["collection_gaps"],
            "minute_bins_in_endpoint_range": preprocessing_stats["minute_bins_in_endpoint_range"],
            "unobserved_minute_bins_in_endpoint_range": preprocessing_stats[
                "unobserved_minute_bins_in_endpoint_range"
            ],
        },
        "missing_values_before": preprocessing_stats["missing_values_before"],
        "missing_values_after_aggregation_before_pressure_fill": preprocessing_stats[
            "missing_values_after_aggregation_before_pressure_fill"
        ],
        "missing_values_after_preprocessing": preprocessing_stats[
            "missing_values_after_preprocessing"
        ],
        "pressure_interpolation": {
            "maximum_consecutive_minutes": int(pressure_interpolation_limit_minutes),
            "imputed_minutes": preprocessing_stats["pressure_minutes_imputed"],
            "policy": "Interior pressure-only gaps up to the configured limit are linearly filled within a continuous segment; longer gaps and edge gaps remain missing.",
        },
        "cumulative_volume_policy": {
            "minute_aggregation": "Keep the last observed cumulative water_volume in each minute; never sum cumulative values.",
            "decreases_after_chronological_sort": preprocessing_stats[
                "water_volume_decreases_after_sorting"
            ],
        },
        "feature_inputs": list(FEATURES),
        "window": {
            "size_minutes": WINDOW_MINUTES,
            "stride_minutes": STRIDE_MINUTES,
            "feature_count": WINDOW_MINUTES * len(FEATURES),
            "feature_order": "Minute-major, each minute is flow_rate then pressure_level.",
        },
        "labels": {
            "known_source_labels": int(source["leak_label"].notna().sum()),
            "unknown_minute_records": int(partitioned["leak_label"].isna().sum()),
            "policy": "No labels are fabricated; unlabeled observations remain unknown. No y/target arrays are produced.",
            "baseline_assumption": "None. Training-period observations are unlabeled and are not asserted to be confirmed normal.",
        },
        "partitioning": {
            "method": "Chronological row split of minute aggregates before window creation.",
            "proportions": {"train": 0.70, "validation": 0.15, "test": 0.15},
            "sizes_and_ranges": partition_ranges,
            "scaler_fit_rows_from_training_partition_only": scaler_rows,
            "scaler_mean": scaler.mean_.tolist(),
            "scaler_scale": scaler.scale_.tolist(),
            "windows": window_stats,
        },
        "output_files": {
            "minute_aggregates": str(minute_path),
            "feature_scaler": str(scaler_path),
            "window_feature_names": str(feature_names_path),
            "windows": window_paths,
            "report": str(report_path),
        },
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--gap-threshold-seconds", type=int, default=GAP_THRESHOLD_SECONDS)
    parser.add_argument(
        "--pressure-interpolation-limit-minutes",
        type=int,
        default=PRESSURE_INTERPOLATION_LIMIT_MINUTES,
    )
    args = parser.parse_args()
    report = preprocess_file(
        args.input,
        args.output_dir,
        args.gap_threshold_seconds,
        args.pressure_interpolation_limit_minutes,
    )
    print(json.dumps({
        "processed_record_count": report["processed_record_count"],
        "excluded_reading_count": report["excluded_reading_count"],
        "partition_sizes": report["partitioning"]["sizes_and_ranges"],
        "windows": report["partitioning"]["windows"],
        "output_files": report["output_files"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
