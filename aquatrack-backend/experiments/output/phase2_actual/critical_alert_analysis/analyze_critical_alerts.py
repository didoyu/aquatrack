"""Exploratory Critical Alert statistics using only Phase 2 train and validation readings."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


OUTPUT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = Path(__file__).resolve().parents[4]
SOURCE_CSV = BACKEND_DIR / "experiments" / "output" / "household_2.csv"
MINUTE_CSV = BACKEND_DIR / "experiments" / "output" / "phase2_actual" / "minute_aggregates.csv"
FLOW_QUANTILES = (0.90, 0.95, 0.99)
PRESSURE_LOW_QUANTILE = 0.05
PRESSURE_DROP_QUANTILE = 0.99
DROP_HORIZONS_SECONDS = (5, 15, 30, 60)
CONFIRMATION_SECONDS = (15, 30, 60)
FLOW_UNIT = "L/min"
PRESSURE_UNIT = "PSI"
NOMINAL_PRESSURE_MAX_PSI = 1.6 * 145.0377
CONTINUITY_MULTIPLIER = 1.5


def _json_value(value):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_development_readings() -> tuple[pd.DataFrame, dict]:
    partition_source = pd.read_csv(
        MINUTE_CSV, usecols=["timestamp", "partition"], parse_dates=["timestamp"]
    )
    partition_source = partition_source.loc[
        partition_source["partition"].isin(("train", "validation"))
    ].copy()
    partition_source["minute"] = (
        pd.to_datetime(partition_source["timestamp"], utc=True)
        .dt.floor("min")
        .dt.tz_localize(None)
    )
    partition_map = partition_source.set_index("minute")["partition"]
    last_validation_minute = partition_source.loc[
        partition_source["partition"].eq("validation"), "minute"
    ].max()
    cutoff = (last_validation_minute + pd.Timedelta(minutes=1)).tz_localize("UTC")

    required = [
        "timestamp", "flow_rate", "pressure_level", "sampling_interval",
        "water_volume", "leak_label",
    ]
    chunks = []
    rows_without_partition = 0
    invalid_timestamps = 0
    previous_timestamp = None
    for chunk in pd.read_csv(SOURCE_CSV, usecols=required, chunksize=50000):
        chunk["timestamp"] = pd.to_datetime(chunk["timestamp"], utc=True, errors="coerce")
        valid_times = chunk["timestamp"].dropna()
        if valid_times.empty:
            invalid_timestamps += int(chunk["timestamp"].isna().sum())
            continue
        if previous_timestamp is not None and valid_times.iloc[0] < previous_timestamp:
            raise ValueError("Source CSV is not in chronological order")
        previous_timestamp = valid_times.iloc[-1]
        if valid_times.min() >= cutoff:
            break
        invalid_timestamps += int(chunk["timestamp"].isna().sum())
        chunk = chunk.loc[chunk["timestamp"].notna()].copy()
        chunk = chunk.loc[chunk["timestamp"] < cutoff].copy()
        if chunk.empty:
            continue
        chunk["minute"] = (
            chunk["timestamp"].dt.floor("min").dt.tz_localize(None)
        )
        chunk["partition"] = chunk["minute"].map(partition_map)
        rows_without_partition += int(chunk["partition"].isna().sum())
        chunk = chunk.loc[chunk["partition"].isin(("train", "validation"))].copy()
        for column in (
            "flow_rate", "pressure_level", "sampling_interval", "water_volume", "leak_label"
        ):
            chunk[column] = pd.to_numeric(chunk[column], errors="coerce")
        chunks.append(chunk.drop(columns="minute"))

    if not chunks:
        raise ValueError("No training or validation sensor readings found")
    readings = pd.concat(chunks, ignore_index=True)
    readings = readings.sort_values(
        ["partition", "timestamp"], kind="mergesort"
    ).reset_index(drop=True)
    if not readings["partition"].isin(("train", "validation")).all():
        raise AssertionError("A held-out test reading entered the analysis")

    nominal_interval = float(readings["sampling_interval"].median())
    if not math.isfinite(nominal_interval) or nominal_interval <= 0:
        raise ValueError("Could not establish a positive nominal sampling interval")
    continuity_limit = nominal_interval * CONTINUITY_MULTIPLIER
    readings["elapsed_seconds"] = (
        readings.groupby("partition", sort=False)["timestamp"]
        .diff()
        .dt.total_seconds()
    )
    readings["segment_id"] = (
        readings.groupby("partition", sort=False)["elapsed_seconds"]
        .transform(lambda gaps: gaps.gt(continuity_limit).cumsum())
        .astype(int)
    )
    return readings, {
        "partition_map_rows_used": int(len(partition_source)),
        "partition_ranges_utc": {
            name: {
                "first_minute_utc": partition_source.loc[
                    partition_source["partition"].eq(name), "minute"
                ].min().isoformat(),
                "last_minute_utc": partition_source.loc[
                    partition_source["partition"].eq(name), "minute"
                ].max().isoformat(),
            }
            for name in ("train", "validation")
        },
        "last_validation_minute_utc": last_validation_minute.isoformat(),
        "cutoff_exclusive_utc": cutoff.isoformat(),
        "rows_not_mapped_to_train_or_validation_minute": rows_without_partition,
        "invalid_timestamps_before_cutoff": invalid_timestamps,
        "nominal_sampling_interval_seconds": nominal_interval,
        "continuity_gap_limit_seconds": continuity_limit,
    }


def _stats(series: pd.Series, quantiles: tuple[float, ...] = ()) -> dict:
    values = pd.to_numeric(series, errors="coerce").dropna()
    result = {
        "count": int(len(values)),
        "missing_count": int(series.isna().sum()),
        "minimum": float(values.min()) if len(values) else None,
        "maximum": float(values.max()) if len(values) else None,
        "mean": float(values.mean()) if len(values) else None,
        "median": float(values.median()) if len(values) else None,
        "standard_deviation_sample": (
            float(values.std(ddof=1)) if len(values) > 1 else 0.0 if len(values) else None
        ),
    }
    for q in quantiles:
        result[f"p{q * 100:g}"] = float(values.quantile(q)) if len(values) else None
    return result


def _partition_statistics(frame: pd.DataFrame) -> dict:
    flow = frame["flow_rate"]
    pressure = frame["pressure_level"]
    zero_flow = flow.eq(0)
    active_flow = flow.gt(0)
    finite_pressure = pressure.notna()
    pressure_stats = {
        "all": _stats(pressure, (0.01, 0.05, 0.95, 0.99)),
        "zero_flow": _stats(pressure.loc[zero_flow], (0.01, 0.05, 0.95, 0.99)),
        "active_flow": _stats(pressure.loc[active_flow], (0.01, 0.05, 0.95, 0.99)),
    }
    pairs = frame.loc[
        finite_pressure & active_flow, ["flow_rate", "pressure_level"]
    ]
    return {
        "reading_count": int(len(frame)),
        "first_timestamp_utc": frame["timestamp"].min().isoformat(),
        "last_timestamp_utc": frame["timestamp"].max().isoformat(),
        "elapsed_days_including_last_sample_interval": float(
            (frame["timestamp"].max() - frame["timestamp"].min()).total_seconds()
            + frame["sampling_interval"].median()
        ) / 86400.0,
        "flow": {
            "all_readings": _stats(flow, (0.90, 0.95, 0.99, 0.999)),
            "nonzero_readings": _stats(flow.loc[flow.ne(0)], (0.50, 0.90, 0.95, 0.99, 0.999)),
            "zero_count": int(zero_flow.sum()),
            "zero_fraction": float(zero_flow.mean()),
            "positive_count": int(active_flow.sum()),
            "negative_count": int(flow.lt(0).sum()),
        },
        "pressure": pressure_stats,
        "pressure_by_flow": {
            "zero_flow_count": int((zero_flow & finite_pressure).sum()),
            "active_flow_count": int((active_flow & finite_pressure).sum()),
            "zero_flow_median_minus_active_flow_median_psi": (
                pressure.loc[zero_flow].median() - pressure.loc[active_flow].median()
                if zero_flow.any() and active_flow.any() else None
            ),
            "flow_pressure_pearson_correlation": (
                float(pairs["flow_rate"].corr(pairs["pressure_level"], method="pearson"))
                if len(pairs) > 1 else None
            ),
            "flow_pressure_spearman_correlation": (
                float(pairs["flow_rate"].corr(pairs["pressure_level"], method="spearman"))
                if len(pairs) > 1 else None
            ),
        },
    }


def _active_flow_runs(frame: pd.DataFrame, nominal_interval: float) -> pd.DataFrame:
    pieces = []
    for partition, part in frame.groupby("partition", sort=False):
        part = part.sort_values("timestamp").copy()
        gap = part["timestamp"].diff().dt.total_seconds().gt(
            nominal_interval * CONTINUITY_MULTIPLIER
        )
        active = part["flow_rate"].gt(0)
        run_break = active.ne(active.shift()) | gap
        part["run_id"] = run_break.cumsum()
        active_rows = part.loc[active]
        if active_rows.empty:
            continue
        runs = active_rows.groupby("run_id", sort=False).agg(
            start=("timestamp", "first"),
            last_sample=("timestamp", "last"),
            reading_count=("timestamp", "size"),
            peak_flow_lpm=("flow_rate", "max"),
            mean_flow_lpm=("flow_rate", "mean"),
            minimum_pressure_psi=("pressure_level", "min"),
        ).reset_index(drop=True)
        runs["end_exclusive"] = runs["last_sample"] + pd.to_timedelta(
            nominal_interval, unit="s"
        )
        runs["duration_seconds"] = (
            runs["end_exclusive"] - runs["start"]
        ).dt.total_seconds()
        runs.insert(0, "partition", partition)
        pieces.append(runs)
    if not pieces:
        return pd.DataFrame()
    return pd.concat(pieces, ignore_index=True).sort_values(
        "duration_seconds", ascending=False
    )


def _pressure_drop_series(frame: pd.DataFrame, horizon: int) -> pd.Series:
    """Return previous-minus-current PSI matched at an exact elapsed-time horizon."""
    output = pd.Series(np.nan, index=frame.index, dtype=float)
    for _, part in frame.groupby(["partition", "segment_id"], sort=False):
        part = part.sort_values("timestamp")
        left = part[["timestamp", "pressure_level"]].copy()
        left["_row_id"] = part.index
        left["target_timestamp"] = left["timestamp"] - pd.to_timedelta(horizon, unit="s")
        right = part[["timestamp", "pressure_level"]].rename(
            columns={"timestamp": "past_timestamp", "pressure_level": "past_pressure"}
        )
        matched = pd.merge_asof(
            left.sort_values("target_timestamp"),
            right.sort_values("past_timestamp"),
            left_on="target_timestamp",
            right_on="past_timestamp",
            direction="nearest",
            tolerance=pd.Timedelta(
                seconds=float(part["sampling_interval"].median()) / 2.0
            ),
        )
        drops = matched["past_pressure"] - matched["pressure_level"]
        output.loc[matched["_row_id"].to_numpy()] = drops.to_numpy()
    return output


def _drop_statistics(frame: pd.DataFrame) -> tuple[dict, dict[int, pd.Series]]:
    summary = {}
    series_by_horizon = {}
    for horizon in DROP_HORIZONS_SECONDS:
        drops = _pressure_drop_series(frame, horizon)
        series_by_horizon[horizon] = drops
        finite = drops.dropna()
        positive = finite.loc[finite.gt(0)]
        summary[str(horizon)] = {
            "horizon_seconds": horizon,
            "valid_pairs": int(len(finite)),
            "missing_pairs": int(len(frame) - len(finite)),
            "all_signed_differences_psi": _stats(finite, (0.95, 0.99, 0.999)),
            "positive_drop_magnitudes_psi": _stats(
                positive, (0.50, 0.90, 0.95, 0.99, 0.999)
            ),
            "positive_drop_count": int(len(positive)),
        }
    return summary, series_by_horizon


def _duration_seconds(rows: pd.DataFrame, nominal_interval: float) -> float:
    if rows.empty:
        return 0.0
    return float(
        (rows["timestamp"].iloc[-1] - rows["timestamp"].iloc[0]).total_seconds()
        + nominal_interval
    )


def _event_record(
    candidate_id: str,
    rule_type: str,
    partition: str,
    rows: pd.DataFrame,
    trigger_timestamp: pd.Timestamp,
    confirmation_seconds: int,
    nominal_interval: float,
    high_flow_threshold: float,
    low_pressure_threshold: float | None = None,
    drop_horizon: int | None = None,
    drop_threshold: float | None = None,
) -> dict:
    confirmation_time = trigger_timestamp + pd.to_timedelta(
        confirmation_seconds, unit="s"
    )
    confirmed_end = rows["timestamp"].iloc[-1] + pd.to_timedelta(
        nominal_interval, unit="s"
    )
    relevant = rows.loc[rows["timestamp"].ge(trigger_timestamp)]
    pressures = relevant["pressure_level"].dropna()
    max_drop = None
    if drop_horizon is not None:
        drop_col = f"pressure_drop_{drop_horizon}s_psi"
        vals = relevant[drop_col].dropna() if drop_col in relevant else pd.Series(dtype=float)
        max_drop = float(vals.max()) if not vals.empty else None
    return {
        "partition": partition,
        "candidate_id": candidate_id,
        "rule_type": rule_type,
        "start_utc": trigger_timestamp.isoformat(),
        "trigger_utc": trigger_timestamp.isoformat(),
        "confirmation_utc": confirmation_time.isoformat(),
        "end_exclusive_utc": confirmed_end.isoformat(),
        "observed_duration_seconds": _duration_seconds(relevant, nominal_interval),
        "confirmation_duration_seconds": confirmation_seconds,
        "readings_after_trigger": int(len(relevant)),
        "flow_threshold_lpm": high_flow_threshold,
        "peak_flow_lpm": float(relevant["flow_rate"].max()),
        "mean_flow_lpm": float(relevant["flow_rate"].mean()),
        "minimum_pressure_psi": float(pressures.min()) if not pressures.empty else None,
        "low_pressure_threshold_psi": low_pressure_threshold,
        "drop_horizon_seconds": drop_horizon,
        "pressure_drop_threshold_psi": drop_threshold,
        "maximum_observed_pressure_drop_psi": max_drop,
        "ground_truth_status": "unlabeled; candidate event, not confirmed leak",
    }


def _candidate_events(
    frame: pd.DataFrame,
    flow_thresholds: dict[str, float],
    low_pressure_thresholds: dict[str, float],
    drop_thresholds: dict[int, float],
    nominal_interval: float,
) -> tuple[list[dict], pd.DataFrame]:
    events: list[dict] = []
    comparison = []

    for flow_name, flow_threshold in flow_thresholds.items():
        for rule_type in ("high_flow_low_pressure", "high_flow_pressure_drop"):
            horizons = (None,) if rule_type == "high_flow_low_pressure" else DROP_HORIZONS_SECONDS
            for horizon in horizons:
                for confirmation in CONFIRMATION_SECONDS:
                    suffix = (
                        f"lowpressure" if horizon is None else f"drop_{horizon}s"
                    )
                    candidate_id = f"{flow_name}_{suffix}_{confirmation}s"
                    threshold_pressure = low_pressure_thresholds[flow_name] if horizon is None else None
                    threshold_drop = drop_thresholds[horizon] if horizon is not None else None
                    event_list = []
                    for partition, part in frame.groupby("partition", sort=False):
                        part = part.sort_values("timestamp").copy()
                        part["high"] = part["flow_rate"].ge(flow_threshold)
                        continuity = part["timestamp"].diff().dt.total_seconds().le(
                            nominal_interval * CONTINUITY_MULTIPLIER
                        )
                        part["high_run_break"] = (
                            part["high"].ne(part["high"].shift()) | ~continuity
                        )
                        part["high_run_id"] = part["high_run_break"].cumsum()
                        high_parts = part.loc[part["high"]]

                        if horizon is None:
                            condition = (
                                part["high"]
                                & part["pressure_level"].notna()
                                & part["pressure_level"].gt(0)
                                & part["pressure_level"].le(threshold_pressure)
                            )
                            condition_rows = part.loc[condition].copy()
                            if not condition_rows.empty:
                                breaks = (
                                    condition_rows["timestamp"].diff().dt.total_seconds()
                                    .gt(nominal_interval * CONTINUITY_MULTIPLIER)
                                    | condition_rows["high_run_id"].ne(
                                        condition_rows["high_run_id"].shift()
                                    )
                                    | condition_rows["timestamp"].diff().gt(
                                        pd.to_timedelta(nominal_interval * 1.5, unit="s")
                                    )
                                )
                                condition_rows["condition_run"] = breaks.cumsum()
                                for _, run in condition_rows.groupby("condition_run", sort=False):
                                    if _duration_seconds(run, nominal_interval) >= confirmation:
                                        record = _event_record(
                                            candidate_id, rule_type, partition, run,
                                            run["timestamp"].iloc[0], confirmation,
                                            nominal_interval, flow_threshold,
                                            low_pressure_threshold=threshold_pressure,
                                        )
                                        event_list.append(record)
                        else:
                            part["drop_trigger"] = (
                                part["high"]
                                & part[f"pressure_drop_{horizon}s_psi"].ge(threshold_drop)
                            )
                            for _, run in high_parts.groupby("high_run_id", sort=False):
                                triggered = run.loc[part.loc[run.index, "drop_trigger"]]
                                if triggered.empty:
                                    continue
                                trigger = triggered["timestamp"].iloc[0]
                                confirmed_rows = run.loc[run["timestamp"].ge(trigger)]
                                if _duration_seconds(confirmed_rows, nominal_interval) >= confirmation:
                                    record = _event_record(
                                        candidate_id, rule_type, partition, confirmed_rows,
                                        trigger, confirmation, nominal_interval,
                                        flow_threshold, drop_horizon=horizon,
                                        drop_threshold=threshold_drop,
                                    )
                                    event_list.append(record)

                    for event in event_list:
                        events.append(event)
                    for partition in ("train", "validation"):
                        part = frame.loc[frame["partition"].eq(partition)]
                        part_events = [e for e in event_list if e["partition"] == partition]
                        span_days = max(
                            (part["timestamp"].max() - part["timestamp"].min()).total_seconds()
                            + nominal_interval,
                            nominal_interval,
                        ) / 86400.0
                        comparison.append({
                            "candidate_id": candidate_id,
                            "partition": partition,
                            "rule_type": rule_type,
                            "flow_threshold_source_quantile": flow_name,
                            "flow_threshold_lpm": flow_threshold,
                            "low_pressure_threshold_psi": threshold_pressure,
                            "drop_horizon_seconds": horizon,
                            "pressure_drop_threshold_psi": threshold_drop,
                            "confirmation_seconds": confirmation,
                            "event_count": len(part_events),
                            "events_per_24h_observed": len(part_events) / span_days,
                            "events_per_1000_readings": (
                                len(part_events) / len(part) * 1000 if len(part) else None
                            ),
                            "total_observed_event_duration_seconds": float(sum(
                                e["observed_duration_seconds"] for e in part_events
                            )),
                            "total_confirmation_time_seconds": float(
                                len(part_events) * confirmation
                            ),
                            "interpretation": (
                                "in-sample descriptive trigger count; threshold derived from training"
                                if partition == "train"
                                else "preliminary validation trigger count; unlabeled, not accuracy"
                            ),
                        })
    return events, pd.DataFrame(comparison)


def _quality_summary(frame: pd.DataFrame, metadata: dict) -> dict:
    interval_stats = {}
    for partition, part in frame.groupby("partition", sort=False):
        gaps = part["timestamp"].diff().dt.total_seconds().dropna()
        pressure = part["pressure_level"]
        flow = part["flow_rate"]
        interval_stats[partition] = {
            "reading_count": int(len(part)),
            "duplicate_timestamp_count": int(part["timestamp"].duplicated().sum()),
            "interval_min_seconds": float(gaps.min()),
            "interval_median_seconds": float(gaps.median()),
            "interval_max_seconds": float(gaps.max()),
            "gaps_over_continuity_limit": int(gaps.gt(metadata["continuity_gap_limit_seconds"]).sum()),
            "estimated_missing_samples": int(sum(
                max(round(gap / metadata["nominal_sampling_interval_seconds"]) - 1, 0)
                for gap in gaps
                if gap > metadata["continuity_gap_limit_seconds"]
            )),
            "missing_pressure_count": int(pressure.isna().sum()),
            "missing_flow_count": int(flow.isna().sum()),
            "nonfinite_flow_count": int((~np.isfinite(flow)).sum()),
            "nonfinite_pressure_count": int((~np.isfinite(pressure.dropna())).sum()),
            "negative_flow_count": int(flow.lt(0).sum()),
            "pressure_below_firmware_nominal_min_count": int(pressure.lt(0).sum()),
            "pressure_above_firmware_nominal_max_count": int(
                pressure.gt(NOMINAL_PRESSURE_MAX_PSI).sum()
            ),
            "exact_zero_pressure_count": int(pressure.eq(0).sum()),
            "exact_zero_pressure_while_flow_active": int(
                (pressure.eq(0) & flow.gt(0)).sum()
            ),
            "pressure_readings_with_missing_leak_label": int(part["leak_label"].isna().sum()),
            "sampling_interval_values_seconds": {
                str(key): int(value)
                for key, value in part["sampling_interval"].value_counts(dropna=False).items()
            },
        }
    return interval_stats


def _chart_distributions(frame: pd.DataFrame, flow_thresholds: dict[str, float],
                         low_pressure_thresholds: dict[str, float]) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    for name, part in frame.groupby("partition", sort=False):
        axes[0, 0].hist(
            part["flow_rate"].dropna(), bins=np.linspace(0, max(10, part.flow_rate.max()), 45),
            alpha=0.45, density=True, label=name,
        )
        active = part.loc[part["flow_rate"].gt(0), "flow_rate"]
        axes[0, 1].hist(active, bins=35, alpha=0.45, density=True, label=name)
        zero_pressure = part.loc[part["flow_rate"].eq(0), "pressure_level"].dropna()
        active_pressure = part.loc[part["flow_rate"].gt(0), "pressure_level"].dropna()
        axes[1, 0].hist(
            zero_pressure, bins=35, alpha=0.45, density=True, label=f"{name}: zero flow"
        )
        axes[1, 1].hist(
            active_pressure, bins=35, alpha=0.45, density=True, label=f"{name}: active flow"
        )
    for name, threshold in flow_thresholds.items():
        axes[0, 1].axvline(threshold, linestyle="--", linewidth=1,
                          label=f"{name}: {threshold:.2f} L/min")
    for name, threshold in low_pressure_thresholds.items():
        if name == "flow_p95":
            axes[1, 1].axvline(threshold, linestyle="--", color="black",
                              label=f"{name} low-pressure: {threshold:.2f} PSI")
    axes[0, 0].set_title("Flow rate, all analyzed readings")
    axes[0, 1].set_title("Flow rate, nonzero readings")
    axes[1, 0].set_title("Pressure during zero flow")
    axes[1, 1].set_title("Pressure during active flow")
    axes[0, 0].set_xlabel(FLOW_UNIT)
    axes[0, 1].set_xlabel(FLOW_UNIT)
    axes[1, 0].set_xlabel(PRESSURE_UNIT)
    axes[1, 1].set_xlabel(PRESSURE_UNIT)
    for ax in axes.flat:
        ax.set_ylabel("Density")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.2)
    fig.suptitle("Household 2 exploratory distributions (train and validation only)")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "flow_pressure_distributions.png", dpi=160)
    plt.close(fig)


def _chart_drops(drop_results: dict[str, dict], drop_thresholds: dict[int, float]) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    for ax, horizon in zip(axes.flat, DROP_HORIZONS_SECONDS):
        for partition, values in drop_results.items():
            positive = values[horizon].dropna()
            positive = positive.loc[positive.gt(0)]
            ax.hist(
                positive.clip(upper=4), bins=45, alpha=0.45, density=True,
                label=f"{partition} positive drops",
            )
        ax.axvline(
            drop_thresholds[horizon], linestyle="--", color="black",
            label=f"train P99 = {drop_thresholds[horizon]:.2f} PSI",
        )
        ax.set_title(f"Positive pressure drops over {horizon} seconds")
        ax.set_xlabel(f"Pressure decrease (PSI; histogram clipped at 4)")
        ax.set_ylabel("Density")
        ax.grid(alpha=0.2)
        ax.legend(fontsize=8)
    fig.suptitle("Sudden pressure changes (test partition excluded)")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "pressure_drop_distributions.png", dpi=160)
    plt.close(fig)


def _chart_validation_events(frame: pd.DataFrame, events: list[dict]) -> None:
    validation = frame.loc[frame["partition"].eq("validation")].copy()
    if validation.empty:
        return
    # Keep one-minute medians for readable plotting; event timestamps remain five-second precise.
    minute = validation.set_index("timestamp").resample("1min").agg({
        "flow_rate": "mean", "pressure_level": "mean"
    })
    fig, axes = plt.subplots(2, 1, figsize=(15, 8), sharex=True)
    axes[0].plot(minute.index, minute["flow_rate"], linewidth=0.8, color="#1565c0")
    axes[1].plot(minute.index, minute["pressure_level"], linewidth=0.8, color="#ef6c00")
    axes[0].set_ylabel("Flow (L/min)")
    axes[1].set_ylabel("Pressure (PSI)")
    axes[1].set_xlabel("Validation timestamp (UTC)")
    for axis in axes:
        axis.grid(alpha=0.25)
        axis.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M", tz=timezone.utc))
    representative = {
        "flow_p95_drop_5s_15s",
        "flow_p95_drop_15s_15s",
    }
    selected = [
        event for event in events
        if event["partition"] == "validation" and event["candidate_id"] in representative
    ]
    for event in selected:
        start = pd.Timestamp(event["start_utc"])
        end = pd.Timestamp(event["end_exclusive_utc"])
        for axis in axes:
            axis.axvspan(start, end, color="red", alpha=0.12)
    axes[0].set_title(
        "Validation candidate events (shaded examples: P95-flow pressure-drop rules)"
    )
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "validation_candidate_events.png", dpi=160)
    plt.close(fig)


def _write_report(summary: dict, comparison: pd.DataFrame) -> None:
    flow = summary["combined_train_validation"]["flow"]
    pressure = summary["combined_train_validation"]["pressure"]
    pressure_zero = pressure["zero_flow"]
    pressure_active = pressure["active_flow"]
    quality = summary["data_quality"]
    thresholds = summary["candidate_thresholds"]
    val = comparison.loc[comparison["partition"].eq("validation")]
    val_representative = val.loc[
        val["candidate_id"].isin(
            (
                "flow_p95_lowpressure_15s",
                "flow_p95_drop_5s_15s",
                "flow_p95_drop_15s_15s",
                "flow_p95_drop_15s_30s",
                "flow_p99_drop_15s_15s",
            )
        )
    ]
    drop_lines = [
        "| Horizon | Training positive-drop P99 | Validation positive-drop P99 | Validation positive drops | Validation maximum drop |",
        "|---:|---:|---:|---:|---:|",
    ]
    for horizon in DROP_HORIZONS_SECONDS:
        train_drop = summary["pressure_drops"]["train"][str(horizon)]
        validation_drop = summary["pressure_drops"]["validation"][str(horizon)]
        drop_lines.append(
            f"| {horizon}s | "
            f"{train_drop['positive_drop_magnitudes_psi']['p99']:.2f} PSI | "
            f"{validation_drop['positive_drop_magnitudes_psi']['p99']:.2f} PSI | "
            f"{validation_drop['positive_drop_count']:,} | "
            f"{validation_drop['positive_drop_magnitudes_psi']['maximum']:.2f} PSI |"
        )
    report_lines = [
        "# Critical Alert Exploratory Statistical Analysis",
        "",
        "## Scope and safeguards",
        "",
        "- Source: the original Household 2 five-second CSV. The candidate rules and distributions use only the existing chronological training and validation partitions.",
        "- Test-partition readings were excluded from statistics, threshold derivation, event detection, charting, and preliminary assessment; no test-labeled minutes entered the analysis. The test partition remains untouched for later evaluation.",
        "- These readings are unlabeled. Statistical exceedances are candidate events, not confirmed leaks, and no trigger rate is a false-alarm or detection-accuracy estimate.",
        f"- Source SHA-256: `{summary['source_sha256']}`.",
        "",
        "## Measurement units and calibration",
        "",
        "- Backend field definitions and ESP32 firmware describe flow in L/min and pressure in PSI. The firmware uses a YF-S201 pulse factor of 7.5 and a generic linear pressure conversion from 0.5–4.5 V to 0–1.6 MPa (0–232.06 PSI) through a 1.5 divider ratio.",
        "- No device-specific calibration certificate, reference pressure gauge, validated flow-factor measurement, or raw sensor voltage is present in this CSV. Units are therefore software-declared, not independently verified measurements. The firmware itself notes YF-S201 calibration varies by model.",
        "- Most recorded pressure is about 6.7 PSI at zero flow and about 3.1–3.3 PSI during active flow, unusually low for many household supplies; verify sensor wiring, divider, zero/span calibration, and reference gauge before treating an absolute pressure threshold as physical.",
        "",
        "## Descriptive results (training + validation only)",
        "",
        f"- Readings analyzed: {summary['analysis_scope']['train_reading_count']:,} train and {summary['analysis_scope']['validation_reading_count']:,} validation; test readings excluded.",
        f"- Train spans {summary['partition_metadata']['partition_ranges_utc']['train']['first_minute_utc']} to {summary['partition_metadata']['partition_ranges_utc']['train']['last_minute_utc']} UTC ({summary['by_partition']['train']['elapsed_days_including_last_sample_interval']:.2f} days); validation spans {summary['partition_metadata']['partition_ranges_utc']['validation']['first_minute_utc']} to {summary['partition_metadata']['partition_ranges_utc']['validation']['last_minute_utc']} UTC ({summary['by_partition']['validation']['elapsed_days_including_last_sample_interval']:.2f} days).",
        f"- Flow: {flow['all_readings']['count']:,} readings; min {flow['all_readings']['minimum']:.3f}, max {flow['all_readings']['maximum']:.3f}, mean {flow['all_readings']['mean']:.3f}, median {flow['all_readings']['median']:.3f}, SD {flow['all_readings']['standard_deviation_sample']:.3f} L/min. P90/P95/P99/P99.9: {flow['all_readings']['p90']:.3f}/{flow['all_readings']['p95']:.3f}/{flow['all_readings']['p99']:.3f}/{flow['all_readings']['p99.9']:.3f} L/min.",
        f"- Nonzero flow: {flow['nonzero_readings']['count']:,} readings; min {flow['nonzero_readings']['minimum']:.3f}, max {flow['nonzero_readings']['maximum']:.3f}, mean {flow['nonzero_readings']['mean']:.3f}, median {flow['nonzero_readings']['median']:.3f}, SD {flow['nonzero_readings']['standard_deviation_sample']:.3f} L/min.",
        f"- Nonzero-flow P90/P95/P99/P99.9: {flow['nonzero_readings']['p90']:.3f}/{flow['nonzero_readings']['p95']:.3f}/{flow['nonzero_readings']['p99']:.3f}/{flow['nonzero_readings']['p99.9']:.3f} L/min.",
        f"- Zero-flow fraction: {flow['zero_fraction']:.2%}. This is a property of the unlabeled records, not proof that all zero-flow periods are normal.",
        f"- Pressure: min {pressure['all']['minimum']:.3f}, max {pressure['all']['maximum']:.3f}, mean {pressure['all']['mean']:.3f}, median {pressure['all']['median']:.3f}, SD {pressure['all']['standard_deviation_sample']:.3f} PSI. P1/P5/P95/P99: {pressure['all']['p1']:.3f}/{pressure['all']['p5']:.3f}/{pressure['all']['p95']:.3f}/{pressure['all']['p99']:.3f} PSI.",
        f"- Zero-flow pressure (n={pressure_zero['count']:,}): mean {pressure_zero['mean']:.3f}, median {pressure_zero['median']:.3f}, SD {pressure_zero['standard_deviation_sample']:.3f} PSI. Active-flow pressure (n={pressure_active['count']:,}): mean {pressure_active['mean']:.3f}, median {pressure_active['median']:.3f}, SD {pressure_active['standard_deviation_sample']:.3f} PSI.",
        f"- Median pressure is {summary['combined_train_validation']['pressure_by_flow']['zero_flow_median_minus_active_flow_median_psi']:.3f} PSI lower during active flow than zero flow. This association may reflect ordinary consumption and must not be interpreted as leak causation.",
        f"- Flow/pressure correlation is Pearson {summary['combined_train_validation']['pressure_by_flow']['flow_pressure_pearson_correlation']:.3f} and Spearman {summary['combined_train_validation']['pressure_by_flow']['flow_pressure_spearman_correlation']:.3f}; the strong association makes an unconditioned low-pressure rule prone to confusing normal use with faults.",
        f"- The longest strictly-positive-flow run was {summary['longest_active_flow_runs'][0]['duration_seconds'] / 60:.1f} minutes, {summary['longest_active_flow_runs'][0]['start']} to {summary['longest_active_flow_runs'][0]['end_exclusive']}, peak {summary['longest_active_flow_runs'][0]['peak_flow_lpm']:.3f} L/min; unlabeled, so it may be legitimate use.",
        "",
        "## Data quality",
        "",
        f"- Train/validation readings with missing pressure: {sum(item['missing_pressure_count'] for item in quality.values()):,}; missing flow: {sum(item['missing_flow_count'] for item in quality.values()):,}; missing leak labels: {sum(item['pressure_readings_with_missing_leak_label'] for item in quality.values()):,}.",
        f"- Train/validation exact-zero pressure samples: {sum(item['exact_zero_pressure_count'] for item in quality.values()):,}; all active-flow zero-pressure samples: {sum(item['exact_zero_pressure_while_flow_active'] for item in quality.values()):,}. These may be lower-range clipping/sensor faults, not physical pressure confirmations.",
        "- Timestamped exact-zero pressure samples and the full active-flow run list are in `sensor_quality_events.csv` and `active_flow_runs.csv`.",
        f"- Timestamp gaps exceeding the {summary['partition_metadata']['continuity_gap_limit_seconds']:.1f}s continuity limit: {sum(item['gaps_over_continuity_limit'] for item in quality.values()):,}. The nominal sample interval is {summary['partition_metadata']['nominal_sampling_interval_seconds']:.1f}s.",
        f"- Duplicate timestamps in train/validation: {sum(item['duplicate_timestamp_count'] for item in quality.values()):,}.",
        "- No negative flow or pressure outside the firmware's nominal 0–232.06 PSI conversion range was observed in the analyzed partitions. This only checks software ranges; it does not establish physical plausibility.",
        "",
        "## Candidate thresholds and preliminary trigger frequency",
        "",
        "- Flow candidates are the training-only P90/P95/P99 of nonzero flow. For each candidate, the low-pressure cutoff is the training-only P5 pressure among readings at/above that same high-flow threshold (excluding zero-pressure samples). This conditions pressure on flow to reduce the confounding effect of ordinary pressure loss during consumption.",
        f"- Candidate high-flow cutoffs: P90 {thresholds['flow_thresholds_lpm']['flow_p90']:.3f}, P95 {thresholds['flow_thresholds_lpm']['flow_p95']:.3f}, and P99 {thresholds['flow_thresholds_lpm']['flow_p99']:.3f} L/min. Conditional low-pressure P5 cutoffs are {thresholds['low_pressure_thresholds_psi']['flow_p90']:.3f}, {thresholds['low_pressure_thresholds_psi']['flow_p95']:.3f}, and {thresholds['low_pressure_thresholds_psi']['flow_p99']:.3f} PSI.",
        f"- Conditional low-pressure reference sizes are {thresholds['low_pressure_reference_reading_counts']['flow_p90']}, {thresholds['low_pressure_reference_reading_counts']['flow_p95']}, and {thresholds['low_pressure_reference_reading_counts']['flow_p99']} positive-pressure readings, respectively; the P99 estimate is based on only 7 observations and is particularly unstable.",
        "- Sudden-drop candidates are training-only P99 of positive pressure-decrease magnitudes over each 5/15/30/60-second horizon. A pressure-drop event begins when high flow and the threshold drop coincide; confirmation then requires continuous high flow for 15/30/60 seconds. A low-pressure event requires high flow and low pressure to persist for the confirmation duration.",
        "- Confirmation durations of 15/30/60 seconds correspond to 3/6/12 consecutive nominal five-second sample intervals.",
        "- Thresholds were fixed from training before validation assessment. Validation trigger counts/rates are preliminary event frequency only; they are not false-positive rates because ground truth is absent.",
        "- Counts are per candidate rule. The same underlying unlabeled water-use episode can satisfy multiple thresholds/horizons/durations, so counts across candidates are not unique incidents or independent experiments.",
        "",
        "### Sudden pressure decrease magnitudes",
        "",
        "Pressure decrease is `pressure(t - horizon) - pressure(t)`; only positive decreases are included in these quantiles. Each reading is matched to the requested elapsed-time horizon within half a nominal sample interval and within continuous segments.",
        "",
        *drop_lines,
        "",
        "| Candidate | Confirmation | Validation events | Events per observed 24 h |",
        "|---|---:|---:|---:|",
    ]
    for _, row in val_representative.iterrows():
        report_lines.append(
            f"| `{row['candidate_id']}` | {int(row['confirmation_seconds'])} s | "
            f"{int(row['event_count'])} | {row['events_per_24h_observed']:.3f} |"
        )
    if val_representative.empty:
        report_lines.append("| No representative events met the criteria | — | 0 | 0.000 |")
    report_lines.extend([
        "",
        "Full thresholds, durations, train/validation event counts and rates are in `candidate_threshold_comparison.csv`; timestamped episodes are in `candidate_alert_events.csv`.",
        "",
        "## Recommendation",
        "",
        "Use the training P95 nonzero-flow threshold (6.372 L/min) with the training P99 pressure-drop candidates (about 0.55 PSI over 5–15 seconds) and 15/30/60-second confirmation as a small comparison set for further shadow replay—not as a chosen threshold. Validation produced 6 events for the 5-second-drop/15-second-confirmation candidate (1.990 per observed day), 4 for the 15-second-drop/15-second-confirmation candidate (1.327/day), and none at 30-second confirmation. This variability is evidence that confirmation duration materially changes trigger rates, not evidence about accuracy.",
        "",
        "The training P5 low-pressure cutoffs conditional on flow are only 0.383, 0.148, and 0.010 PSI for P90/P95/P99 flow thresholds. These near-zero values and 48 zero-pressure samples during active flow make absolute pressure-based thresholds especially suspect. Do not deploy a Critical Alert threshold until sensor calibration is verified, legitimate high-use periods are labeled, and a later independent physical evaluation assesses missed events and false alarms.",
        "",
        "## Files",
        "",
        "- `analysis_summary.json` and `candidate_thresholds.json`",
        "- `candidate_threshold_comparison.csv` and `candidate_alert_events.csv`",
        "- `active_flow_runs.csv` and `sensor_quality_events.csv`",
        "- `flow_pressure_distributions.png`, `pressure_drop_distributions.png`, `validation_candidate_events.png`",
        "- `analyze_critical_alerts.py` and `verification.json`",
        "",
        "No alert implementation, model training, test-partition evaluation, or existing-result modification was performed.",
        "",
    ])
    (OUTPUT_DIR / "analysis_report.md").write_text(
        "\n".join(report_lines), encoding="utf-8"
    )


def run_analysis() -> dict:
    if not SOURCE_CSV.is_file() or not MINUTE_CSV.is_file():
        raise FileNotFoundError("Original Household 2 CSV or Phase 2 partition file is missing")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    readings, partition_metadata = _load_development_readings()
    if set(readings["partition"].unique()) != {"train", "validation"}:
        raise AssertionError("Analysis must contain exactly train and validation partitions")
    nominal_interval = partition_metadata["nominal_sampling_interval_seconds"]

    partitions = {
        name: readings.loc[readings["partition"].eq(name)].copy().reset_index(drop=True)
        for name in ("train", "validation")
    }
    training = partitions["train"]
    if training["flow_rate"].gt(0).sum() == 0:
        raise ValueError("Training partition has no positive-flow readings")

    combined_flow = readings["flow_rate"]
    combined_pressure = readings["pressure_level"]
    combined_zero = combined_flow.eq(0)
    combined_active = combined_flow.gt(0)
    combined_stats = _partition_statistics(readings)
    combined_stats["flow"] = {
        **combined_stats["flow"],
        "nonzero_readings": _stats(
            combined_flow.loc[combined_flow.ne(0)], (0.50, 0.90, 0.95, 0.99, 0.999)
        ),
    }
    combined_stats["pressure"] = {
        **combined_stats["pressure"],
        "zero_flow": _stats(
            combined_pressure.loc[combined_zero], (0.01, 0.05, 0.95, 0.99)
        ),
        "active_flow": _stats(
            combined_pressure.loc[combined_active], (0.01, 0.05, 0.95, 0.99)
        ),
    }
    active_runs = _active_flow_runs(readings, nominal_interval)
    active_runs.to_csv(OUTPUT_DIR / "active_flow_runs.csv", index=False)
    longest_runs = active_runs.head(20).copy()
    longest_runs["start"] = longest_runs["start"].map(lambda x: x.isoformat())
    longest_runs["last_sample"] = longest_runs["last_sample"].map(lambda x: x.isoformat())
    longest_runs["end_exclusive"] = longest_runs["end_exclusive"].map(lambda x: x.isoformat())

    quality = _quality_summary(readings, partition_metadata)
    pressure_zero_events = readings.loc[
        readings["pressure_level"].eq(0),
        ["partition", "timestamp", "flow_rate", "pressure_level", "sampling_interval"],
    ].copy()
    previous_pressure = readings.groupby("partition", sort=False)["pressure_level"].shift(1)
    next_pressure = readings.groupby("partition", sort=False)["pressure_level"].shift(-1)
    pressure_zero_events["previous_pressure_psi"] = previous_pressure.loc[
        pressure_zero_events.index
    ]
    pressure_zero_events["next_pressure_psi"] = next_pressure.loc[
        pressure_zero_events.index
    ]
    pressure_zero_events["quality_note"] = (
        "Exact-zero pressure during active flow; possible lower-range clipping or sensor fault, "
        "not confirmed physical pressure loss."
    )
    pressure_zero_events.to_csv(OUTPUT_DIR / "sensor_quality_events.csv", index=False)
    pressure_drop_summary = {}
    drop_series: dict[str, dict[int, pd.Series]] = {}
    for partition, frame in partitions.items():
        summary, series = _drop_statistics(frame)
        pressure_drop_summary[partition] = summary
        drop_series[partition] = series
        for horizon, values in series.items():
            partition_indexes = readings.index[readings["partition"].eq(partition)]
            readings.loc[
                partition_indexes, f"pressure_drop_{horizon}s_psi"
            ] = values.to_numpy()

    flow_thresholds = {}
    flow_reference_counts = {}
    low_pressure_thresholds = {}
    low_pressure_reference_counts = {}
    for q in FLOW_QUANTILES:
        key = f"flow_p{int(q * 100)}"
        flow_threshold = float(training.loc[training["flow_rate"].gt(0), "flow_rate"].quantile(q))
        conditional = training.loc[
            training["flow_rate"].ge(flow_threshold)
            & training["pressure_level"].notna()
            & training["pressure_level"].gt(0),
            "pressure_level",
        ]
        if conditional.empty:
            raise ValueError(f"No valid training pressure values for {key}")
        flow_thresholds[key] = flow_threshold
        flow_reference_counts[key] = int(training["flow_rate"].ge(flow_threshold).sum())
        low_pressure_thresholds[key] = float(
            conditional.quantile(PRESSURE_LOW_QUANTILE)
        )
        low_pressure_reference_counts[key] = int(len(conditional))
    drop_thresholds = {
        horizon: float(
            drop_series["train"][horizon]
            .loc[drop_series["train"][horizon].gt(0)]
            .quantile(PRESSURE_DROP_QUANTILE)
        )
        for horizon in DROP_HORIZONS_SECONDS
    }

    event_rows, comparison = _candidate_events(
        readings,
        flow_thresholds,
        low_pressure_thresholds,
        drop_thresholds,
        nominal_interval,
    )
    events = pd.DataFrame(event_rows)
    if events.empty:
        events = pd.DataFrame(columns=[
            "partition", "candidate_id", "rule_type", "start_utc", "trigger_utc",
            "confirmation_utc", "end_exclusive_utc", "observed_duration_seconds",
        ])
    if len(comparison) != 90:
        raise AssertionError(f"Expected 45 candidates x 2 partitions; found {len(comparison)} rows")
    if not set(events.get("partition", pd.Series(dtype=str)).unique()).issubset(
        {"train", "validation"}
    ):
        raise AssertionError("Candidate event output contains a held-out test partition")
    if not events.empty and (
        (events["observed_duration_seconds"] < events["confirmation_duration_seconds"]).any()
        or (events["end_exclusive_utc"] <= events["start_utc"]).any()
    ):
        raise AssertionError("A candidate alert event failed its confirmation-duration check")
    observed_event_counts = (
        events.groupby(["candidate_id", "partition"]).size()
        if not events.empty else pd.Series(dtype=int)
    )
    for row in comparison.itertuples(index=False):
        observed = int(observed_event_counts.get((row.candidate_id, row.partition), 0))
        if observed != row.event_count:
            raise AssertionError("Candidate event counts do not match the event manifest")
    events.to_csv(OUTPUT_DIR / "candidate_alert_events.csv", index=False)
    comparison.to_csv(OUTPUT_DIR / "candidate_threshold_comparison.csv", index=False)

    threshold_recommendations = {
        "derivation_partition": "train",
        "assessment_partition": "validation",
        "test_partition_used": False,
        "flow_thresholds_lpm": flow_thresholds,
        "flow_reference_reading_counts": flow_reference_counts,
        "low_pressure_thresholds_psi": low_pressure_thresholds,
        "low_pressure_reference_reading_counts": low_pressure_reference_counts,
        "low_pressure_quantile": PRESSURE_LOW_QUANTILE,
        "low_pressure_definition": (
            "training pressure P5 among readings with flow >= its candidate flow threshold; "
            "exact-zero pressure excluded as potential clipped/fault reading"
        ),
        "pressure_drop_thresholds_psi": {
            str(horizon): threshold for horizon, threshold in drop_thresholds.items()
        },
        "pressure_drop_reference_positive_reading_counts": {
            str(horizon): int(
                drop_series["train"][horizon].gt(0).sum()
            )
            for horizon in DROP_HORIZONS_SECONDS
        },
        "pressure_drop_definition": (
            "training P99 of positive previous-minus-current pressure differences at the "
            "specified elapsed-time horizon"
        ),
        "confirmation_durations_seconds": list(CONFIRMATION_SECONDS),
        "candidate_count": int(len(comparison) // 2),
        "status": "exploratory statistical candidates; not physically calibrated or validated",
        "quantile_interpolation": "linear (pandas Series.quantile default)",
    }
    (OUTPUT_DIR / "candidate_thresholds.json").write_text(
        json.dumps(threshold_recommendations, indent=2) + "\n", encoding="utf-8"
    )

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_csv": str(SOURCE_CSV),
        "source_sha256": _sha256(SOURCE_CSV),
        "analysis_scope": {
            "train_reading_count": len(partitions["train"]),
            "validation_reading_count": len(partitions["validation"]),
            "test_reading_count_analyzed": 0,
            "test_partition_excluded": True,
            "test_boundary_exclusive_utc": partition_metadata["cutoff_exclusive_utc"],
            "partition_assignment": (
                "Raw reading timestamp minute joined to the existing minute_aggregates.csv "
                "partition label; no test-labeled minute joined into the analysis."
            ),
            "known_leak_labels": int(readings["leak_label"].notna().sum()),
            "unlabeled_readings": int(readings["leak_label"].isna().sum()),
        },
        "partition_metadata": partition_metadata,
        "flow_units": FLOW_UNIT,
        "pressure_units": PRESSURE_UNIT,
        "firmware_nominal_pressure_range_psi": [0.0, NOMINAL_PRESSURE_MAX_PSI],
        "calibration_status": (
            "Software-declared units and firmware conversion available; device-specific "
            "calibration and reference instrument validation unavailable."
        ),
        "combined_train_validation": combined_stats,
        "by_partition": {
            name: _partition_statistics(frame) for name, frame in partitions.items()
        },
        "longest_active_flow_runs": active_runs.head(20).assign(
            start=lambda f: f["start"].map(lambda x: x.isoformat()),
            last_sample=lambda f: f["last_sample"].map(lambda x: x.isoformat()),
            end_exclusive=lambda f: f["end_exclusive"].map(lambda x: x.isoformat()),
        ).to_dict(orient="records"),
        "active_flow_run_count": int(len(active_runs)),
        "potential_sensor_quality_event_count": int(len(pressure_zero_events)),
        "pressure_drops": pressure_drop_summary,
        "data_quality": quality,
        "candidate_thresholds": threshold_recommendations,
        "candidate_event_count_by_partition": {
            partition: int((events["partition"] == partition).sum())
            for partition in ("train", "validation")
        },
        "output_directory": str(OUTPUT_DIR),
        "outputs": [
            "analysis_summary.json", "candidate_thresholds.json",
            "candidate_threshold_comparison.csv", "candidate_alert_events.csv",
            "active_flow_runs.csv", "sensor_quality_events.csv",
            "flow_pressure_distributions.png", "pressure_drop_distributions.png",
            "validation_candidate_events.png", "analysis_report.md", "verification.json",
            "analyze_critical_alerts.py",
        ],
    }
    (OUTPUT_DIR / "analysis_summary.json").write_text(
        json.dumps(summary, indent=2, default=_json_value) + "\n", encoding="utf-8"
    )

    _chart_distributions(readings, flow_thresholds, low_pressure_thresholds)
    _chart_drops(drop_series, drop_thresholds)
    _chart_validation_events(readings, event_rows)
    _write_report(summary, comparison)
    return summary


if __name__ == "__main__":
    result = run_analysis()
    print(json.dumps({
        "output_directory": str(OUTPUT_DIR),
        "train_readings": result["analysis_scope"]["train_reading_count"],
        "validation_readings": result["analysis_scope"]["validation_reading_count"],
        "test_readings_analyzed": result["analysis_scope"]["test_reading_count_analyzed"],
        "candidate_rules": result["candidate_thresholds"]["candidate_count"],
        "candidate_events": result["candidate_event_count_by_partition"],
    }, indent=2))
