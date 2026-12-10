"""Shared minute aggregation and feature preparation for the Phase 2 detector."""
from __future__ import annotations

import numpy as np
import pandas as pd


FEATURES = ("flow_rate", "pressure_level")


def _last_non_null(values: pd.Series):
    values = values.dropna()
    return values.iloc[-1] if not values.empty else np.nan


def _consensus_label(values: pd.Series):
    labels = pd.Series(values).dropna().unique()
    return labels[0] if len(labels) == 1 else np.nan


def _fill_short_pressure_gaps(frame: pd.DataFrame, limit: int) -> int:
    pressure_column = frame.columns.get_loc("pressure_level")
    times = pd.DatetimeIndex(frame["timestamp"])
    values = frame["pressure_level"].to_numpy(dtype=float, copy=True)
    imputed = np.zeros(len(frame), dtype=bool)
    position = 0

    while position < len(values):
        if np.isfinite(values[position]):
            position += 1
            continue

        start = position
        while position < len(values) and not np.isfinite(values[position]):
            position += 1
        end = position
        run_length = end - start
        left, right = start - 1, end
        if (
            run_length > limit
            or left < 0
            or right >= len(values)
            or not np.isfinite(values[left])
            or not np.isfinite(values[right])
        ):
            continue

        span_seconds = (times[right] - times[left]).total_seconds()
        if span_seconds != (run_length + 1) * 60:
            continue

        for index in range(start, end):
            ratio = (times[index] - times[left]).total_seconds() / span_seconds
            values[index] = values[left] + ratio * (values[right] - values[left])
            imputed[index] = True

    frame.iloc[:, pressure_column] = values
    frame["pressure_was_imputed"] = imputed
    return int(imputed.sum())


def aggregate_segmented_minutes(
    frame: pd.DataFrame,
    pressure_interpolation_limit_minutes: int = 2,
) -> tuple[pd.DataFrame, int, dict]:
    """Aggregate already sorted, deduplicated readings within assigned gap segments."""
    minute_frames = []
    empty_minute_bins = 0
    for segment_id, segment in frame.groupby("segment_id", sort=True):
        indexed = segment.set_index("timestamp")
        resampler = indexed.resample("1min")
        minute = resampler.agg(
            flow_rate=("flow_rate", "mean"),
            pressure_level=("pressure_level", "mean"),
            water_volume_last=("water_volume", _last_non_null),
            sampling_interval_seconds=("sampling_interval", "median"),
            leak_label=("leak_label", _consensus_label),
        )
        minute["source_reading_count"] = resampler.size()
        minute["source_pressure_missing_count"] = resampler["pressure_level"].apply(
            lambda values: int(values.isna().sum())
        )
        empty_minute_bins += int(minute["source_reading_count"].eq(0).sum())
        minute = minute.loc[minute["source_reading_count"].gt(0)].copy()
        minute["segment_id"] = int(segment_id)
        minute = minute.reset_index(names="timestamp")
        minute_frames.append(minute)

    if minute_frames:
        minutes = pd.concat(minute_frames, ignore_index=True)
        minutes = minutes.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    else:
        minutes = pd.DataFrame(columns=[
            "timestamp", "flow_rate", "pressure_level", "water_volume_last",
            "sampling_interval_seconds", "leak_label", "source_reading_count",
            "source_pressure_missing_count", "segment_id",
        ])

    missing_before_pressure_fill = {
        column: int(minutes[column].isna().sum()) for column in minutes.columns
    }
    for _, indexes in minutes.groupby("segment_id", sort=True).groups.items():
        segment_minutes = minutes.loc[indexes].copy()
        _fill_short_pressure_gaps(segment_minutes, pressure_interpolation_limit_minutes)
        minutes.loc[indexes, "pressure_level"] = segment_minutes["pressure_level"].to_numpy()
        minutes.loc[indexes, "pressure_was_imputed"] = (
            segment_minutes["pressure_was_imputed"].to_numpy()
        )
    if not minutes.empty:
        minutes["pressure_was_imputed"] = minutes["pressure_was_imputed"].fillna(False).astype(bool)
    return minutes, empty_minute_bins, missing_before_pressure_fill


def prepare_live_window(
    records,
    window_end,
    scaler,
    gap_threshold_seconds: int = 60,
    pressure_interpolation_limit_minutes: int = 2,
) -> tuple[np.ndarray | None, str | None]:
    """Return one scaled 60-minute feature row, or an explicit insufficiency reason."""
    end = pd.Timestamp(window_end)
    if end.tzinfo is None:
        raise ValueError("window_end must be timezone-aware")
    end = end.tz_convert("UTC").floor("min")
    start = end - pd.Timedelta(minutes=59)
    exclusive_end = end + pd.Timedelta(minutes=1)
    frame = pd.DataFrame.from_records(records)
    if frame.empty:
        return None, "no_readings"

    required = {
        "timestamp", "flow_rate", "pressure_level", "water_volume",
        "sampling_interval", "leak_label",
    }
    absent = required - set(frame.columns)
    if absent:
        raise ValueError(f"Live readings are missing fields: {', '.join(sorted(absent))}")

    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    frame = frame.loc[
        frame["timestamp"].ge(start) & frame["timestamp"].lt(exclusive_end)
    ].copy()
    if frame.empty:
        return None, "no_readings"

    for column in ("flow_rate", "pressure_level", "water_volume",
                   "sampling_interval", "leak_label"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    if frame["timestamp"].isna().any():
        return None, "invalid_timestamp"

    if frame["timestamp"].duplicated().any():
        frame = frame.groupby("timestamp", sort=True).agg(
            flow_rate=("flow_rate", "mean"),
            pressure_level=("pressure_level", "mean"),
            water_volume=("water_volume", _last_non_null),
            sampling_interval=("sampling_interval", _last_non_null),
            leak_label=("leak_label", _consensus_label),
        ).reset_index()

    deltas = frame["timestamp"].diff().dt.total_seconds()
    frame["segment_id"] = deltas.gt(gap_threshold_seconds).cumsum().astype(int)
    minutes, _, _ = aggregate_segmented_minutes(
        frame, pressure_interpolation_limit_minutes
    )
    expected = pd.date_range(start=start, end=end, freq="min", tz="UTC")
    window = minutes.loc[
        minutes["timestamp"].ge(start) & minutes["timestamp"].le(end)
    ].sort_values("timestamp", kind="mergesort")
    if len(window) != len(expected) or not pd.DatetimeIndex(window["timestamp"]).equals(expected):
        return None, "incomplete_minute_coverage"
    if window["segment_id"].nunique() != 1:
        return None, "collection_gap"

    values = window.loc[:, FEATURES].to_numpy(dtype=np.float64)
    if not np.isfinite(values).all():
        return None, "missing_features"
    scaled = scaler.transform(values).astype(np.float32, copy=False)
    return scaled.reshape(1, -1), None
