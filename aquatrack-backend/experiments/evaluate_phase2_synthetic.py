"""Reproducible synthetic leak evaluation on the held-out Phase 2 test partition."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)


ROOT = Path(__file__).resolve().parent
BACKEND_ROOT = ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

INPUT_DIR = ROOT / "output" / "phase2_actual"
RESULTS_DIR = INPUT_DIR / "training_results"
OUTPUT_DIR = INPUT_DIR / "synthetic_evaluation"
SEED = 42
WINDOW_MINUTES = 60
STRIDE_MINUTES = 15
LABEL_POSITIVE_MINUTES = 45
FLOW_ASSUMED_SYNTHETIC_CEILING_LPM = 30.0
PRESSURE_SENSOR_MAX_PSI = 1.6 * 145.0377
MODEL_NAMES = ("Dense Autoencoder", "Isolation Forest", "One-Class SVM")
MODEL_ARTIFACTS = {
    "Dense Autoencoder": RESULTS_DIR / "dense_autoencoder.keras",
    "Isolation Forest": RESULTS_DIR / "isolation_forest.joblib",
    "One-Class SVM": RESULTS_DIR / "one_class_svm.joblib",
}
ANCHOR_WINDOW_INDICES = (0, 80, 192)
ANCHOR_LABELS = ("early-test", "middle-test", "late-test")
EXPECTED_THRESHOLDS = {
    "Dense Autoencoder": 1.5328689813613892,
    "Isolation Forest": 0.4865933669085365,
    "One-Class SVM": 0.4518018394928831,
}
ACCEPTANCE_TARGETS = {"recall": 0.90, "precision": 0.80, "f1_score": 0.85}
PRESSURE_ASSUMPTIONS = (
    "Pressure losses are simulated as relative reductions from each recorded minute. "
    "No hydraulic calibration is available; pressure is clipped only to the firmware's "
    "0..232.06032 PSI range. Missing pressure remains missing."
)
FLOW_ASSUMPTIONS = (
    "The firmware names a YF-S201 and documents its pulse calibration but does not enforce "
    "a validated flow range. Scenario targets use a conservative assumed 30 L/min ceiling; "
    "recorded baseline values are never clipped or changed, including any value above that "
    "assumption."
)


def _episode(duration_minutes, flow_rate_lpm=None, pressure_drop_fraction=0.0):
    return {
        "duration_minutes": int(duration_minutes),
        "flow_rate_lpm": flow_rate_lpm,
        "pressure_drop_fraction": float(pressure_drop_fraction),
    }


SCENARIO_DEFINITIONS = [
    {
        "scenario_id": "S01",
        "name": "Normal household consumption",
        "truth_class": "normal_control",
        "flow_mode": "none",
        "episodes": [_episode(120), _episode(240), _episode(360)],
        "flow_modification": "None; preserve recorded flow exactly.",
        "pressure_modification": "None; preserve recorded pressure exactly.",
        "physical_justification": (
            "Unmodified held-out household background is the negative control. Its source "
            "labels are unknown, so normal is an assumed scenario label, not physical ground truth."
        ),
    },
    {
        "scenario_id": "S02",
        "name": "High legitimate water consumption",
        "truth_class": "legitimate_normal",
        "flow_mode": "legitimate_high",
        "episodes": [
            _episode(120, 8.0, 0.00),
            _episode(240, 12.0, 0.05),
            _episode(360, 16.0, 0.10),
        ],
        "flow_modification": (
            "Raise minute flow to a varied target of 8, 12, or 16 L/min, never lowering "
            "the recorded background; total synthetic target is capped at the assumed 30 L/min."
        ),
        "pressure_modification": (
            "Apply episode-specific 0%, 5%, or 10% relative pressure reduction during the demand."
        ),
        "physical_justification": (
            "Represents bathing, laundry, or tank filling; legitimate high demand can itself "
            "produce transient pressure loss and is labeled normal for leak detection."
        ),
    },
    {
        "scenario_id": "S03",
        "name": "Intermittent legitimate water consumption",
        "truth_class": "legitimate_normal",
        "flow_mode": "legitimate_intermit",
        "episodes": [
            _episode(120, 8.0, 0.00),
            _episode(240, 12.0, 0.04),
            _episode(360, 16.0, 0.08),
        ],
        "on_minutes": 5,
        "off_minutes": 10,
        "flow_modification": (
            "Five minutes on and ten minutes at recorded background, with varied 8, 12, or "
            "16 L/min targets during on periods."
        ),
        "pressure_modification": (
            "Apply a varied 0%, 4%, or 8% relative pressure reduction only during on periods."
        ),
        "physical_justification": (
            "Represents intermittent fixtures or appliance cycles; remains legitimate normal usage."
        ),
    },
    {
        "scenario_id": "S04",
        "name": "Low-flow leakage",
        "truth_class": "synthetic_leak",
        "flow_mode": "additive_leak",
        "episodes": [
            _episode(120, 1.0, 0.00),
            _episode(180, 1.5, 0.05),
            _episode(240, 2.0, 0.10),
        ],
        "flow_modification": (
            "Add varied 1.0, 1.5, or 2.0 L/min leak flow to recorded flow, subject to the "
            "assumed synthetic ceiling."
        ),
        "pressure_modification": (
            "Apply a varied 0%, 5%, or 10% relative reduction; the lowest range allows little "
            "or no measurable pressure response."
        ),
        "physical_justification": (
            "Covers the approximately 1-2 L/min research range; pressure response for small "
            "leaks is uncertain and tested across plausible weak reductions."
        ),
    },
    {
        "scenario_id": "S05",
        "name": "Moderate continuous leakage",
        "truth_class": "synthetic_leak",
        "flow_mode": "additive_leak",
        "episodes": [
            _episode(240, 3.0, 0.05),
            _episode(360, 4.5, 0.10),
            _episode(480, 6.0, 0.15),
        ],
        "flow_modification": "Add varied 3.0, 4.5, or 6.0 L/min continuously.",
        "pressure_modification": "Apply varied 5%, 10%, or 15% relative pressure reductions.",
        "physical_justification": (
            "Represents a persistent but non-catastrophic leak; rate and pressure-loss ranges "
            "are assumptions, not measurements from a calibrated plumbing rig."
        ),
    },
    {
        "scenario_id": "S06",
        "name": "Sustained continuous abnormal flow",
        "truth_class": "synthetic_leak",
        "flow_mode": "additive_leak",
        "episodes": [
            _episode(2880, 10.0, 0.20),
            _episode(1440, 8.0, 0.15),
            _episode(360, 6.0, 0.10),
        ],
        "flow_modification": "Add varied 10, 8, or 6 L/min continuously for 48, 24, or 6 hours.",
        "pressure_modification": "Apply varied 20%, 15%, or 10% relative pressure reductions.",
        "physical_justification": (
            "Provides duration and rate sensitivity, including a 48-hour held-out-background "
            "stream for a separate alert replay."
        ),
    },
    {
        "scenario_id": "S07",
        "name": "Severe leakage or simulated pipe failure",
        "truth_class": "synthetic_leak",
        "flow_mode": "additive_leak",
        "episodes": [
            _episode(120, 15.0, 0.20),
            _episode(240, 22.0, 0.30),
            _episode(360, 28.0, 0.40),
        ],
        "flow_modification": (
            "Add varied 15, 22, or 28 L/min; new synthetic flow is capped at 30 L/min unless "
            "the original recorded value already exceeds that assumed ceiling."
        ),
        "pressure_modification": "Apply varied 20%, 30%, or 40% relative pressure reductions.",
        "physical_justification": (
            "Represents a high-flow failure stress range. No critical-alert threshold is inferred "
            "or proposed from these synthetic episodes."
        ),
    },
]

ALERT_REPLAY_DEFINITION = {
    "grace_minutes": 30,
    "stage1_hours": 24,
    "stage2_hours": 48,
    "high_legitimate_episode_ids": ["S02-E01", "S02-E03"],
    "sustained_episode": {
        "episode_id": "AR-SUSTAINED-50H-001",
        "scenario_id": "AR02",
        "anchor_window_index": 0,
        "duration_minutes": 3000,
        "flow_rate_lpm": 10.0,
        "pressure_drop_fraction": 0.20,
        "description": (
            "Separate 50-hour continuous synthetic leak on the contiguous held-out test run. "
            "The 2-hour excess over 48 hours provides the first complete window and inference "
            "stride time needed to observe the 48-hour alert stage."
        ),
    },
    "interrupted_episode": {
        "episode_id": "AR-INT-001",
        "scenario_id": "AR01",
        "anchor_window_index": 80,
        "duration_minutes": 1440,
        "flow_rate_lpm": 8.0,
        "pressure_drop_fraction": 0.15,
        "interruption_start_minute": 720,
        "interruption_duration_minutes": 90,
        "description": (
            "24-hour moderate leak with a 90-minute no-leak interruption after 12 hours. "
            "The longer pause allows complete 60-minute windows and a scored anomaly gap exceeding "
            "the 30-minute persistence grace."
        ),
    },
    "missing_sensor_replay": {
        "episode_id": "AR-SUSTAINED-50H-001",
        "outage_start_minute": 1440,
        "outage_duration_minutes": 60,
        "policy": (
            "Mask prediction opportunities intersecting a 60-minute simulated sensor outage; "
            "do not insert readings or score windows during the outage. This is alert-replay-only."
        ),
    },
    "policy": (
    "Thresholded model windows update an alert episode. Stage duration is measured between "
        "first and last anomalous window ends. A non-anomalous scored window closes an event only "
        "after the configured 30-minute grace. Missing/insufficient windows do not update duration; "
        "a later anomaly after a gap longer than grace begins a new event. No email/push alert is sent."
    ),
}

LABEL_POLICY = {
    "window_size_minutes": WINDOW_MINUTES,
    "stride_minutes": STRIDE_MINUTES,
    "primary": (
        "For leak scenarios, a window is positive if at least 45 of its 60 minute rows have "
        "injected leak flow; zero leak minutes is negative; 1-44 leak minutes are mixed and excluded "
        "from primary metrics. For S01-S03, all complete windows are normal by scenario design."
    ),
    "sensitivity": (
        "Count any window with at least one injected leak minute as positive; all S01-S03 windows "
        "remain negative. Report separately from primary metrics."
    ),
    "legitimate_high_consumption": (
        "S02 and S03 are ground-truth normal even while their flow/pressure are modified."
    ),
    "background": (
        "Unlabeled held-out household background is assumed predominantly normal; this assumption "
        "is not independently verified."
    ),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _save_json(path: Path, payload: dict) -> None:
    def json_safe(value):
        if isinstance(value, dict):
            return {str(key): json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [json_safe(item) for item in value]
        if isinstance(value, np.generic):
            return json_safe(value.item())
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value

    Path(path).write_text(
        json.dumps(json_safe(payload), indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def _expected_feature_names() -> list[str]:
    return [
        f"minute_{minute_index:02d}_{feature}"
        for minute_index in range(WINDOW_MINUTES)
        for feature in ("flow_rate", "pressure_level")
    ]


def _input_paths() -> dict[str, Path]:
    return {
        "source_csv": ROOT / "output" / "household_2.csv",
        "preprocessing_report": INPUT_DIR / "preprocessing_report.json",
        "minute_aggregates": INPUT_DIR / "minute_aggregates.csv",
        "feature_scaler": INPUT_DIR / "feature_scaler.joblib",
        "feature_names": INPUT_DIR / "window_feature_names.json",
        "test_windows": INPUT_DIR / "test_windows.npz",
        "model_configurations": RESULTS_DIR / "model_configurations.json",
        "thresholds": RESULTS_DIR / "anomaly_thresholds.json",
        "performance_benchmarks": RESULTS_DIR / "performance_benchmarks.json",
        "evaluation_implementation": Path(__file__),
        "evaluation_tests": ROOT / "test_evaluate_phase2_synthetic.py",
        **{
            f"model_{name.lower().replace(' ', '_')}": path
            for name, path in MODEL_ARTIFACTS.items()
        },
    }


def _load_test_inputs():
    required = list(_input_paths().values())
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Phase 2 evaluation inputs are missing: {missing}")

    report = json.loads((INPUT_DIR / "preprocessing_report.json").read_text(encoding="utf-8"))
    source_hash = _sha256(ROOT / "output" / "household_2.csv")
    if source_hash != report["source_sha256"]:
        raise ValueError("Household 2 source CSV hash differs from the preprocessing report")
    if report["partitioning"]["scaler_fit_rows_from_training_partition_only"] <= 0:
        raise ValueError("The training-fitted scaler provenance is missing")

    scaler = joblib.load(INPUT_DIR / "feature_scaler.joblib")
    feature_names = json.loads(
        (INPUT_DIR / "window_feature_names.json").read_text(encoding="utf-8")
    )
    if feature_names != _expected_feature_names():
        raise ValueError("Saved feature order differs from the 120-feature training layout")
    if getattr(scaler, "n_features_in_", None) != 2:
        raise ValueError("Saved Phase 2 scaler must accept exactly flow and pressure")

    all_minutes = pd.read_csv(
        INPUT_DIR / "minute_aggregates.csv",
        parse_dates=["timestamp"],
    )
    test = all_minutes.loc[all_minutes["partition"].eq("test")].copy()
    test = test.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    expected_test_rows = report["partitioning"]["sizes_and_ranges"]["test"]["minute_records"]
    if len(test) != expected_test_rows or len(test) != 4342:
        raise ValueError(f"Test partition has {len(test)} rows; expected {expected_test_rows}")
    if test["partition"].nunique() != 1 or test["partition"].iloc[0] != "test":
        raise ValueError("Non-test partition rows are present in evaluation backgrounds")

    with np.load(INPUT_DIR / "test_windows.npz", allow_pickle=False) as archive:
        required_arrays = {"X", "window_start_utc", "window_end_utc", "segment_id"}
        if not required_arrays.issubset(archive.files):
            raise ValueError("Saved test window archive has an unexpected schema")
        saved_test = {name: archive[name].copy() for name in required_arrays}
    if saved_test["X"].shape != (277, 120):
        raise ValueError(f"Saved held-out windows have unexpected shape {saved_test['X'].shape}")

    thresholds_data = json.loads(
        (RESULTS_DIR / "anomaly_thresholds.json").read_text(encoding="utf-8")
    )
    if thresholds_data.get("test_partition_used_for_calibration") is not False:
        raise ValueError("Saved thresholds indicate test-partition calibration")
    thresholds = {}
    for model_name in MODEL_NAMES:
        threshold_info = thresholds_data["thresholds"][model_name]
        threshold = float(threshold_info["threshold"])
        if (
            threshold_info["calibration_partition"] != "validation"
            or threshold_info["calibration_percentile"] != 95
            or threshold_info["quantile_method"] != "higher"
            or not math.isclose(threshold, EXPECTED_THRESHOLDS[model_name], abs_tol=1e-12)
        ):
            raise ValueError(f"Saved threshold provenance is invalid for {model_name}")
        thresholds[model_name] = threshold

    baseline_windows = build_windows(test, scaler)
    if baseline_windows["X"].shape != saved_test["X"].shape:
        raise ValueError("Rebuilt unmodified test windows do not match the saved archive count")
    if not np.array_equal(
        baseline_windows["window_start_utc"], saved_test["window_start_utc"]
    ) or not np.array_equal(
        baseline_windows["window_end_utc"], saved_test["window_end_utc"]
    ):
        raise ValueError("Rebuilt test window timestamps differ from the saved test archive")
    np.testing.assert_allclose(
        baseline_windows["X"], saved_test["X"], rtol=0.0, atol=1e-6,
        err_msg="Rebuilt unmodified test features differ from saved test windows",
    )

    return {
        "report": report,
        "test_minutes": test,
        "scaler": scaler,
        "feature_names": feature_names,
        "thresholds": thresholds,
        "baseline_windows": baseline_windows,
    }


def build_windows(minutes: pd.DataFrame, scaler) -> dict:
    """Build training-compatible windows on one partition, scaling minute rows once."""
    rows = minutes.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    features, starts, ends, segment_ids, row_indices = [], [], [], [], []
    for start in range(0, len(rows) - WINDOW_MINUTES + 1, STRIDE_MINUTES):
        window = rows.iloc[start:start + WINDOW_MINUTES]
        timestamps = pd.DatetimeIndex(window["timestamp"])
        if (
            not timestamps.to_series().diff().iloc[1:].eq(pd.Timedelta(minutes=1)).all()
            or window["segment_id"].nunique() != 1
        ):
            continue
        matrix = window[["flow_rate", "pressure_level"]].to_numpy(dtype=np.float64)
        if not np.isfinite(matrix).all():
            continue
        features.append(scaler.transform(matrix).reshape(-1))
        starts.append(timestamps[0].isoformat())
        ends.append(timestamps[-1].isoformat())
        segment_ids.append(int(window["segment_id"].iloc[0]))
        row_indices.append(start)
    return {
        "X": np.asarray(features, dtype=np.float32).reshape(-1, WINDOW_MINUTES * 2),
        "window_start_utc": np.asarray(starts, dtype="U40"),
        "window_end_utc": np.asarray(ends, dtype="U40"),
        "segment_id": np.asarray(segment_ids, dtype=np.int32),
        "row_index": np.asarray(row_indices, dtype=np.int32),
    }


def _variation_factors(rng: np.random.Generator, count: int, std: float = 0.06):
    if count <= 0:
        return np.empty(0, dtype=np.float64)
    noise = rng.normal(0.0, std, count)
    smoothed = pd.Series(noise).rolling(3, min_periods=1, center=True).mean().to_numpy()
    return np.clip(1.0 + smoothed, 0.80, 1.20)


def apply_scenario_episode(
    source: pd.DataFrame,
    episode_start,
    episode_definition: dict,
    scenario_definition: dict,
    seed: int,
    interruptions: list[dict] | None = None,
) -> pd.DataFrame:
    """Modify a copy only; preserve timestamps, gaps, original flow/pressure, and missing values."""
    frame = source.copy(deep=True).sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    frame["flow_rate_baseline"] = frame["flow_rate"].astype(float)
    frame["pressure_level_baseline"] = frame["pressure_level"].astype(float)
    frame["water_volume_last_observed"] = frame["water_volume_last"]
    frame["flow_rate"] = frame["flow_rate_baseline"].copy()
    frame["pressure_level"] = frame["pressure_level_baseline"].copy()
    frame["leak_flow_added_lpm"] = 0.0
    frame["legitimate_flow_added_lpm"] = 0.0
    frame["pressure_drop_applied_percent"] = 0.0
    frame["modified_for_scenario"] = False
    frame["leak_injected"] = False

    start = pd.Timestamp(episode_start)
    end = start + pd.Timedelta(minutes=episode_definition["duration_minutes"])
    minute_offsets = ((frame["timestamp"] - start).dt.total_seconds() // 60).astype(int)
    episode_mask = frame["timestamp"].ge(start) & frame["timestamp"].lt(end)
    offsets = minute_offsets.loc[episode_mask].to_numpy(dtype=int)
    mode = scenario_definition["flow_mode"]
    rng = np.random.default_rng(seed)
    factors = _variation_factors(rng, len(offsets))
    pressure_factors = _variation_factors(rng, len(offsets), std=0.04)

    if interruptions:
        for interruption in interruptions:
            outage_start = int(interruption["start_minute"])
            outage_end = outage_start + int(interruption["duration_minutes"])
            episode_mask &= ~(
                minute_offsets.ge(outage_start) & minute_offsets.lt(outage_end)
            )
        offsets = minute_offsets.loc[episode_mask].to_numpy(dtype=int)
        factors = _variation_factors(rng, len(offsets))
        pressure_factors = _variation_factors(rng, len(offsets), std=0.04)

    positions = np.flatnonzero(episode_mask.to_numpy())
    base_flow = frame.loc[episode_mask, "flow_rate_baseline"].to_numpy(dtype=float)
    base_pressure = frame.loc[episode_mask, "pressure_level_baseline"].to_numpy(dtype=float)
    leak_active = np.zeros(len(positions), dtype=bool)
    legitimate_active = np.zeros(len(positions), dtype=bool)
    if mode == "additive_leak":
        leak_active[:] = True
    elif mode == "legitimate_high":
        legitimate_active[:] = True
    elif mode == "legitimate_intermit":
        cycle = int(scenario_definition["on_minutes"] + scenario_definition["off_minutes"])
        legitimate_active = offsets % cycle < int(scenario_definition["on_minutes"])
    elif mode != "none":
        raise ValueError(f"Unsupported scenario flow mode: {mode}")

    synthetic_flow = base_flow.copy()
    leak_added = np.zeros(len(positions), dtype=np.float64)
    legitimate_added = np.zeros(len(positions), dtype=np.float64)
    target_rate = episode_definition.get("flow_rate_lpm")
    if target_rate is not None:
        requested = float(target_rate) * factors
        if mode == "additive_leak":
            desired = base_flow + requested
        else:
            desired = np.maximum(base_flow, requested)
        within_assumed_range = base_flow <= FLOW_ASSUMED_SYNTHETIC_CEILING_LPM
        synthetic_flow[within_assumed_range] = np.minimum(
            desired[within_assumed_range], FLOW_ASSUMED_SYNTHETIC_CEILING_LPM
        )
        synthetic_flow[~within_assumed_range] = base_flow[~within_assumed_range]
        effective_addition = np.maximum(synthetic_flow - base_flow, 0.0)
        if mode == "additive_leak":
            leak_added = np.where(leak_active, effective_addition, 0.0)
        elif mode in {"legitimate_high", "legitimate_intermit"}:
            legitimate_added = np.where(legitimate_active, effective_addition, 0.0)

    drop = float(episode_definition.get("pressure_drop_fraction", 0.0))
    pressure_drop = np.where(
        leak_active | legitimate_active,
        np.clip(drop * pressure_factors, 0.0, 0.5),
        0.0,
    )
    finite_pressure = np.isfinite(base_pressure)
    new_pressure = base_pressure.copy()
    new_pressure[finite_pressure] = np.clip(
        base_pressure[finite_pressure] * (1.0 - pressure_drop[finite_pressure]),
        0.0,
        PRESSURE_SENSOR_MAX_PSI,
    )

    frame.loc[episode_mask, "flow_rate"] = synthetic_flow
    frame.loc[episode_mask, "pressure_level"] = new_pressure
    frame.loc[episode_mask, "leak_flow_added_lpm"] = leak_added
    frame.loc[episode_mask, "legitimate_flow_added_lpm"] = legitimate_added
    frame.loc[episode_mask, "pressure_drop_applied_percent"] = pressure_drop * 100.0
    frame.loc[episode_mask, "leak_injected"] = leak_active
    changed = (
        np.abs(synthetic_flow - base_flow) > 1e-9
    ) | (
        np.isfinite(base_pressure)
        & (np.abs(new_pressure - base_pressure) > 1e-9)
    )
    frame.loc[episode_mask, "modified_for_scenario"] = changed
    extra_volume = (frame["leak_flow_added_lpm"] + frame["legitimate_flow_added_lpm"]) / 60.0
    frame["water_volume_last_synthetic"] = (
        pd.to_numeric(frame["water_volume_last_observed"], errors="coerce")
        + extra_volume.cumsum()
    )
    frame["episode_id"] = ""
    frame["scenario_id"] = ""
    frame["minute_in_episode"] = np.where(episode_mask, minute_offsets, -1)
    return frame


def _episode_context(
    test_minutes: pd.DataFrame,
    baseline_windows: dict,
    episode_start,
    episode_end,
) -> tuple[pd.DataFrame, np.ndarray]:
    context_start = max(
        test_minutes["timestamp"].iloc[0],
        pd.Timestamp(episode_start) - pd.Timedelta(minutes=60),
    )
    context_end = min(
        test_minutes["timestamp"].iloc[-1],
        pd.Timestamp(episode_end) + pd.Timedelta(minutes=60),
    )
    starts = pd.to_datetime(baseline_windows["window_start_utc"], utc=True)
    ends = pd.to_datetime(baseline_windows["window_end_utc"], utc=True)
    selected = np.flatnonzero(
        (starts >= context_start) & (ends <= context_end)
    )
    rows = test_minutes.loc[
        test_minutes["timestamp"].ge(context_start)
        & test_minutes["timestamp"].le(context_end)
    ].copy()
    return rows, selected


def _make_window_records(
    episode_frame: pd.DataFrame,
    selected_window_indices: np.ndarray,
    baseline_windows: dict,
    scaler,
    feature_names: list[str],
    episode: dict,
) -> tuple[list[dict], list[np.ndarray]]:
    indexed = episode_frame.set_index("timestamp", drop=False)
    records, inputs = [], []
    for candidate_index in selected_window_indices:
        start = pd.Timestamp(baseline_windows["window_start_utc"][candidate_index])
        end = pd.Timestamp(baseline_windows["window_end_utc"][candidate_index])
        try:
            window = indexed.loc[start:end]
        except KeyError:
            continue
        expected = pd.date_range(start=start, end=end, freq="min")
        if len(window) != WINDOW_MINUTES or not pd.DatetimeIndex(window.index).equals(expected):
            continue
        if window["segment_id"].nunique() != 1:
            continue
        matrix = window[["flow_rate", "pressure_level"]].to_numpy(dtype=np.float64)
        if not np.isfinite(matrix).all():
            continue
        scaled = scaler.transform(matrix).astype(np.float32).reshape(-1)
        leak_minutes = int(window["leak_injected"].sum())
        truth_type = episode["truth_class"]
        if truth_type == "synthetic_leak":
            primary_label = (
                0 if leak_minutes == 0
                else 1 if leak_minutes >= LABEL_POSITIVE_MINUTES
                else -1
            )
            sensitivity_label = int(leak_minutes > 0)
        else:
            primary_label = 0
            sensitivity_label = 0
        window_id = (
            f"{episode['episode_id']}-W{len(records):04d}"
        )
        input_hash = hashlib.sha256(scaled.astype("<f4", copy=False).tobytes()).hexdigest()
        inputs.append(scaled)
        records.append({
            "window_id": window_id,
            "evaluation_track": episode["evaluation_track"],
            "scenario_id": episode["scenario_id"],
            "scenario_name": episode["scenario_name"],
            "episode_id": episode["episode_id"],
            "episode_start_utc": pd.Timestamp(episode["episode_start_utc"]).isoformat(),
            "episode_end_utc": pd.Timestamp(episode["episode_end_utc"]).isoformat(),
            "window_start_utc": start.isoformat(),
            "window_end_utc": end.isoformat(),
            "segment_id": int(window["segment_id"].iloc[0]),
            "leak_injected_minute_count": leak_minutes,
            "legitimate_modified_minute_count": int(
                (window["legitimate_flow_added_lpm"] > 0).sum()
            ),
            "modified_minute_count": int(window["modified_for_scenario"].sum()),
            "primary_label": primary_label,
            "sensitivity_label": sensitivity_label,
            "mixed_transition_window": primary_label == -1,
            "input_sha256": input_hash,
            "feature_count": len(feature_names),
        })
    return records, inputs


def _create_episode(
    source_test: pd.DataFrame,
    baseline_windows: dict,
    scaler,
    feature_names: list[str],
    scenario: dict,
    episode_spec: dict,
    episode_index: int,
    anchor_index: int,
    evaluation_track: str = "model_evaluation",
    episode_id: str | None = None,
    interruptions: list[dict] | None = None,
) -> tuple[list[dict], list[np.ndarray], pd.DataFrame, dict]:
    start = pd.Timestamp(baseline_windows["window_start_utc"][anchor_index])
    end = start + pd.Timedelta(minutes=episode_spec["duration_minutes"])
    identifier = episode_id or f"{scenario['scenario_id']}-E{episode_index + 1:02d}"
    seed = SEED + (len(SCENARIO_DEFINITIONS) + 1) * 100 + episode_index
    if evaluation_track == "model_evaluation":
        seed = SEED + int(scenario["scenario_id"][1:]) * 100 + episode_index
    episode_frame = apply_scenario_episode(
        source_test,
        start,
        episode_spec,
        scenario,
        seed,
        interruptions=interruptions,
    )
    episode_end = end
    context_rows, selected = _episode_context(
        source_test, baseline_windows, start, episode_end
    )
    context_frame = episode_frame.loc[
        episode_frame["timestamp"].isin(context_rows["timestamp"])
    ].copy()
    episode = {
        "evaluation_track": evaluation_track,
        "scenario_id": scenario["scenario_id"],
        "scenario_name": scenario["name"],
        "truth_class": scenario["truth_class"],
        "episode_id": identifier,
        "episode_start_utc": start,
        "episode_end_utc": end,
    }
    window_records, features = _make_window_records(
        episode_frame, selected, baseline_windows, scaler, feature_names, episode
    )
    context_frame["episode_id"] = identifier
    context_frame["scenario_id"] = scenario["scenario_id"]
    manifest = {
        "evaluation_track": evaluation_track,
        "episode_id": identifier,
        "scenario_id": scenario["scenario_id"],
        "scenario_name": scenario["name"],
        "truth_class": scenario["truth_class"],
        "synthetic_ground_truth_label": int(scenario["truth_class"] == "synthetic_leak"),
        "episode_start_utc": start.isoformat(),
        "episode_end_utc": end.isoformat(),
        "duration_minutes": int(episode_spec["duration_minutes"]),
        "duration_hours": float(episode_spec["duration_minutes"] / 60.0),
        "anchor_window_index": int(anchor_index),
        "anchor_timestamp_utc": start.isoformat(),
        "seed": int(seed),
        "flow_mode": scenario["flow_mode"],
        "flow_rate_lpm": episode_spec.get("flow_rate_lpm"),
        "pressure_drop_percent": (
            float(episode_spec.get("pressure_drop_fraction", 0.0)) * 100.0
        ),
        "flow_modification": scenario["flow_modification"],
        "pressure_modification": scenario["pressure_modification"],
        "physical_justification": scenario["physical_justification"],
        "window_count": len(window_records),
        "background_source_partition": "test",
        "reused_background_anchor": (
            ANCHOR_LABELS[ANCHOR_WINDOW_INDICES.index(anchor_index)]
            if anchor_index in ANCHOR_WINDOW_INDICES
            else "heldout-test"
        ),
        "background_source_note": (
            "Copied held-out test timestamps; overlapping windows and episode copies are correlated."
        ),
    }
    return window_records, features, context_frame, manifest


def _build_prepared_payload():
    context = _load_test_inputs()
    test = context["test_minutes"]
    scaler = context["scaler"]
    feature_names = context["feature_names"]
    baseline_windows = context["baseline_windows"]
    for index in ANCHOR_WINDOW_INDICES:
        if index >= len(baseline_windows["window_start_utc"]):
            raise ValueError(f"Episode anchor {index} is outside held-out test windows")

    all_windows, all_features, all_minutes, episode_rows = [], [], [], []
    for scenario in SCENARIO_DEFINITIONS:
        for episode_index, episode_spec in enumerate(scenario["episodes"]):
            windows, features, minutes, manifest = _create_episode(
                test, baseline_windows, scaler, feature_names, scenario, episode_spec,
                episode_index, ANCHOR_WINDOW_INDICES[episode_index],
            )
            if not windows:
                raise ValueError(f"No valid windows were built for {manifest['episode_id']}")
            all_windows.extend(windows)
            all_features.extend(features)
            all_minutes.append(minutes)
            episode_rows.append(manifest)

    sustained = ALERT_REPLAY_DEFINITION["sustained_episode"]
    sustained_scenario = {
        "scenario_id": sustained["scenario_id"],
        "name": "Sustained continuous leak (alert replay only)",
        "truth_class": "synthetic_leak",
        "flow_mode": "additive_leak",
        "episodes": [],
        "flow_modification": "Add 10 L/min continuously for 50 hours.",
        "pressure_modification": "Apply a 20% relative pressure reduction.",
        "physical_justification": sustained["description"],
    }
    sustained_spec = _episode(
        sustained["duration_minutes"],
        sustained["flow_rate_lpm"],
        sustained["pressure_drop_fraction"],
    )
    windows, features, minutes, manifest = _create_episode(
        test,
        baseline_windows,
        scaler,
        feature_names,
        sustained_scenario,
        sustained_spec,
        1,
        sustained["anchor_window_index"],
        evaluation_track="alert_replay",
        episode_id=sustained["episode_id"],
    )
    if not windows:
        raise ValueError("No complete windows were built for sustained alert replay")
    all_windows.extend(windows)
    all_features.extend(features)
    all_minutes.append(minutes)
    episode_rows.append(manifest)

    interruption = ALERT_REPLAY_DEFINITION["interrupted_episode"]
    interrupted_scenario = {
        "scenario_id": interruption["scenario_id"],
        "name": "Interrupted abnormal flow (alert replay only)",
        "truth_class": "synthetic_leak",
        "flow_mode": "additive_leak",
        "episodes": [],
        "flow_modification": "8 L/min additive leak with a 90-minute off interval after 12 hours.",
        "pressure_modification": "15% relative pressure reduction during leak-on minutes.",
        "physical_justification": (
            "Separate alert-persistence replay. The 90-minute interruption is long enough for "
            "the 60-minute input window and 15-minute stride to yield a scored normal gap longer "
            "than the configured 30-minute grace."
        ),
    }
    interrupted_spec = _episode(
        interruption["duration_minutes"],
        interruption["flow_rate_lpm"],
        interruption["pressure_drop_fraction"],
    )
    windows, features, minutes, manifest = _create_episode(
        test,
        baseline_windows,
        scaler,
        feature_names,
        interrupted_scenario,
        interrupted_spec,
        0,
        interruption["anchor_window_index"],
        evaluation_track="alert_replay",
        episode_id=interruption["episode_id"],
        interruptions=[{
            "start_minute": interruption["interruption_start_minute"],
            "duration_minutes": interruption["interruption_duration_minutes"],
        }],
    )
    if not windows:
        raise ValueError("No complete windows were built for interrupted-flow replay")
    all_windows.extend(windows)
    all_features.extend(features)
    all_minutes.append(minutes)
    episode_rows.append(manifest)

    evaluation_windows = {
        key: np.asarray([row[key] for row in all_windows])
        for key in (
            "window_id", "evaluation_track", "scenario_id", "scenario_name",
            "episode_id", "episode_start_utc", "episode_end_utc",
            "window_start_utc", "window_end_utc", "input_sha256",
        )
    }
    evaluation_windows.update({
        "X": np.asarray(all_features, dtype=np.float32).reshape(-1, 120),
        "segment_id": np.asarray([row["segment_id"] for row in all_windows], dtype=np.int32),
        "leak_injected_minute_count": np.asarray(
            [row["leak_injected_minute_count"] for row in all_windows], dtype=np.int8
        ),
        "legitimate_modified_minute_count": np.asarray(
            [row["legitimate_modified_minute_count"] for row in all_windows], dtype=np.int8
        ),
        "modified_minute_count": np.asarray(
            [row["modified_minute_count"] for row in all_windows], dtype=np.int8
        ),
        "primary_label": np.asarray([row["primary_label"] for row in all_windows], dtype=np.int8),
        "sensitivity_label": np.asarray(
            [row["sensitivity_label"] for row in all_windows], dtype=np.int8
        ),
    })
    minute_dataset = pd.concat(all_minutes, ignore_index=True)
    if minute_dataset.duplicated(["episode_id", "timestamp"]).any():
        raise ValueError("Synthetic minute dataset contains duplicate episode timestamps")
    if not minute_dataset["partition"].eq("test").all():
        raise ValueError("Synthetic minute dataset contains non-test background rows")
    return context, evaluation_windows, pd.DataFrame(all_windows), minute_dataset, pd.DataFrame(episode_rows)


def prepare_evaluation(output_dir: Path = OUTPUT_DIR) -> dict:
    output_dir = Path(output_dir)
    generated_files = {
        "scenario_definitions.json",
        "evaluation_windows.npz",
        "ground_truth_window_labels.csv",
        "synthetic_minute_dataset.csv",
        "episode_manifest.csv",
        "evaluation_config.json",
        "model_predictions.csv",
        "overall_model_comparison.csv",
        "per_scenario_performance.csv",
        "confusion_matrices.json",
        "curve_file_manifest.json",
        "detection_delays.csv",
        "alert_replay_results.csv",
        "model_comparison.png",
        "evaluation_summary.json",
        "evaluation_report.md",
    }
    for model_name in MODEL_NAMES:
        safe_name = model_name.lower().replace(" ", "_")
        generated_files.update({
            f"roc_{safe_name}.png",
            f"precision_recall_{safe_name}.png",
            f"score_distribution_{safe_name}.png",
        })
    if output_dir.exists():
        existing_names = {item.name for item in output_dir.iterdir()}
        if not existing_names.issubset(generated_files):
            raise FileExistsError(
                "Refusing to overwrite scored results or unrecognized files in "
                f"evaluation directory: {output_dir}"
            )
    output_dir.mkdir(parents=True, exist_ok=True)
    initial_hashes = {name: _sha256(path) for name, path in _input_paths().items()}
    scenario_payload = {
        "seed": SEED,
        "window_minutes": WINDOW_MINUTES,
        "stride_minutes": STRIDE_MINUTES,
        "anchor_window_indices": list(ANCHOR_WINDOW_INDICES),
        "anchor_policy": (
            "Three test-window starts chosen at 0, 20, and 48 hours into the contiguous "
            "held-out test sequence; no model scores were used to select anchors."
        ),
        "pressure_sensor_max_psi_from_firmware": PRESSURE_SENSOR_MAX_PSI,
        "flow_range_assumption": FLOW_ASSUMPTIONS,
        "pressure_assumptions": PRESSURE_ASSUMPTIONS,
        "variation": (
            "Minute-level, seeded, 3-minute centered-smoothed normal multiplicative variation "
            "with standard deviation 0.06 for flow and 0.04 for pressure-drop factors, clipped "
            "to 0.80..1.20."
        ),
        "label_policy": LABEL_POLICY,
        "scenarios": SCENARIO_DEFINITIONS,
        "alert_replay": ALERT_REPLAY_DEFINITION,
        "episodes_are_independent_physical_experiments": False,
        "background_reuse_note": (
            "Episode copies reuse the same three held-out timestamp anchors across scenarios. "
            "The 15-minute-stride windows overlap by 45 minutes; windows and episodes are "
            "correlated and must not be interpreted as independent physical experiments."
        ),
    }
    scenario_path = output_dir / "scenario_definitions.json"
    _save_json(scenario_path, scenario_payload)

    context, windows, labels, minutes, manifest = _build_prepared_payload()
    np.savez_compressed(output_dir / "evaluation_windows.npz", **windows)
    labels.to_csv(output_dir / "ground_truth_window_labels.csv", index=False)
    minutes.to_csv(output_dir / "synthetic_minute_dataset.csv", index=False)
    manifest.to_csv(output_dir / "episode_manifest.csv", index=False)

    test = context["test_minutes"]
    hashes_after_prepare = {name: _sha256(path) for name, path in _input_paths().items()}
    if initial_hashes != hashes_after_prepare:
        raise RuntimeError("An input artifact changed during preparation")
    config = {
        "schema_version": 1,
        "seed": SEED,
        "prepared_without_model_scoring": True,
        "prepared_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "input_directory": str(INPUT_DIR.resolve()),
        "output_directory": str(output_dir.resolve()),
        "source_household_csv_sha256": context["report"]["source_sha256"],
        "input_file_sha256": initial_hashes,
        "input_file_sha256_after_prepare": hashes_after_prepare,
        "partition_policy": {
            "background_partition": "test",
            "test_minute_count": int(len(test)),
            "test_first_timestamp_utc": test["timestamp"].iloc[0].isoformat(),
            "test_last_timestamp_utc": test["timestamp"].iloc[-1].isoformat(),
            "training_and_validation_backgrounds_used": False,
            "only_test_window_archive_used_for_anchor_and_equivalence_check": True,
        },
        "preprocessing": {
            "window_minutes": WINDOW_MINUTES,
            "stride_minutes": STRIDE_MINUTES,
            "feature_count": len(context["feature_names"]),
            "feature_order": context["feature_names"],
            "scaler_fit_partition": "training",
            "scaler_applied_once_to_each_unscaled_minute_row": True,
            "pressure_missing_policy": (
                "Use the preprocessed test minute aggregates unchanged; retain missing pressure "
                "and reject windows with missing inputs. No synthetic pressure readings are created."
            ),
            "collection_gap_policy": (
                "Use existing segment IDs and only saved test windows whose source rows are "
                "60 consecutive minutes in one segment."
            ),
        },
        "thresholds": context["thresholds"],
        "threshold_calibration_partition": "validation",
        "scenarios_sha256": _sha256(scenario_path),
        "scenario_definitions_path": str(scenario_path.resolve()),
        "window_count_including_alert_only": int(len(labels)),
        "primary_model_evaluation_window_count": int(
            labels["evaluation_track"].eq("model_evaluation").sum()
        ),
        "alert_replay_episode_count": int(
            manifest["evaluation_track"].eq("alert_replay").sum()
        ),
        "episode_count_including_alert_only": int(len(manifest)),
        "model_level_episode_count": int(
            manifest["evaluation_track"].eq("model_evaluation").sum()
        ),
        "label_policy": LABEL_POLICY,
        "integrity": {
            "original_csv_modified": False,
            "minute_aggregates_modified": False,
            "database_accessed": False,
            "models_retrained": False,
            "model_artifacts_modified": False,
        },
    }
    _save_json(output_dir / "evaluation_config.json", config)
    return {
        "output_dir": str(output_dir.resolve()),
        "episode_count": len(manifest),
        "model_level_episodes": int(manifest["evaluation_track"].eq("model_evaluation").sum()),
        "windows": len(labels),
        "model_level_windows": config["primary_model_evaluation_window_count"],
        "mixed_windows": int(labels["mixed_transition_window"].sum()),
        "seed": SEED,
    }


def _safe_metric(metric, labels: np.ndarray, scores: np.ndarray):
    if len(labels) == 0 or len(np.unique(labels)) < 2:
        return None
    try:
        return float(metric(labels, scores))
    except ValueError:
        return None


def calculate_metrics(labels, scores, predictions) -> dict:
    labels = np.asarray(labels, dtype=np.int8)
    scores = np.asarray(scores, dtype=np.float64)
    predictions = np.asarray(predictions, dtype=np.int8)
    if labels.shape != scores.shape or labels.shape != predictions.shape:
        raise ValueError("Labels, scores, and predictions must have identical shapes")
    if np.isin(labels, [-1]).any():
        raise ValueError("Mixed/unlabeled windows must be excluded before metric calculation")
    if not np.isin(labels, [0, 1]).all() or not np.isin(predictions, [0, 1]).all():
        raise ValueError("Metrics require binary labels and predictions")
    tn, fp, fn, tp = confusion_matrix(labels, predictions, labels=[0, 1]).ravel()
    total = int(len(labels))
    safe_divide = lambda numerator, denominator: (
        float(numerator / denominator) if denominator else None
    )
    return {
        "window_count": total,
        "positive_windows": int((labels == 1).sum()),
        "negative_windows": int((labels == 0).sum()),
        "anomalous_window_count": int(predictions.sum()),
        "anomalous_window_percent": (
            float(predictions.mean() * 100.0) if total else None
        ),
        "true_positives": int(tp),
        "true_negatives": int(tn),
        "false_positives": int(fp),
        "false_negatives": int(fn),
        "accuracy": float(accuracy_score(labels, predictions)) if total else None,
        "precision": float(precision_score(labels, predictions, zero_division=0)) if total else None,
        "recall": float(recall_score(labels, predictions, zero_division=0)) if total else None,
        "f1_score": float(f1_score(labels, predictions, zero_division=0)) if total else None,
        "specificity": safe_divide(tn, tn + fp),
        "false_positive_rate": safe_divide(fp, fp + tn),
        "false_negative_rate": safe_divide(fn, fn + tp),
        "roc_auc": _safe_metric(roc_auc_score, labels, scores),
        "pr_auc_average_precision": _safe_metric(average_precision_score, labels, scores),
    }


def _load_models():
    import tensorflow as tf

    return {
        "Dense Autoencoder": tf.keras.models.load_model(
            MODEL_ARTIFACTS["Dense Autoencoder"], compile=False
        ),
        "Isolation Forest": joblib.load(MODEL_ARTIFACTS["Isolation Forest"]),
        "One-Class SVM": joblib.load(MODEL_ARTIFACTS["One-Class SVM"]),
    }


def score_model(name: str, model, values: np.ndarray) -> np.ndarray:
    """Keep the saved Phase 2 scoring direction and score convention exactly."""
    values = np.asarray(values, dtype=np.float32)
    if values.ndim != 2 or values.shape[1] != 120:
        raise ValueError(f"{name} requires a (n, 120) scaled feature matrix")
    if name == "Dense Autoencoder":
        reconstructed = model(values, training=False).numpy()
        return np.mean(np.square(values - reconstructed), axis=1)
    if name == "Isolation Forest":
        return -model.score_samples(values)
    if name == "One-Class SVM":
        return -model.decision_function(values).ravel()
    raise ValueError(f"Unknown anomaly model: {name}")


def _write_predictions(output_dir: Path, windows: dict, model_artifacts: dict) -> pd.DataFrame:
    X = windows["X"]
    prediction_rows = []
    model_scores = {}
    for model_name in MODEL_NAMES:
        scores = score_model(model_name, model_artifacts[model_name], X)
        if scores.shape != (len(X),) or not np.isfinite(scores).all():
            raise ValueError(f"{model_name} produced invalid anomaly scores")
        model_scores[model_name] = scores
        threshold = EXPECTED_THRESHOLDS[model_name]
        flags = scores >= threshold
        for index, score in enumerate(scores):
            prediction_rows.append({
                "window_id": str(windows["window_id"][index]),
                "evaluation_track": str(windows["evaluation_track"][index]),
                "scenario_id": str(windows["scenario_id"][index]),
                "scenario_name": str(windows["scenario_name"][index]),
                "episode_id": str(windows["episode_id"][index]),
                "window_start_utc": str(windows["window_start_utc"][index]),
                "window_end_utc": str(windows["window_end_utc"][index]),
                "input_sha256": str(windows["input_sha256"][index]),
                "leak_injected_minute_count": int(
                    windows["leak_injected_minute_count"][index]
                ),
                "primary_label": int(windows["primary_label"][index]),
                "sensitivity_label": int(windows["sensitivity_label"][index]),
                "model": model_name,
                "threshold": threshold,
                "anomaly_score": float(score),
                "is_anomaly": int(flags[index]),
                "primary_label": int(windows["primary_label"][index]),
                "sensitivity_label": int(windows["sensitivity_label"][index]),
                "mixed_transition_window": bool(
                    windows["primary_label"][index] == -1
                ),
            })

    for index in range(len(X)):
        per_model_hashes = [
            prediction_rows[model_index * len(X) + index]["input_sha256"]
            for model_index in range(len(MODEL_NAMES))
        ]
        if len(set(per_model_hashes)) != 1:
            raise RuntimeError("Models did not receive identical evaluation window inputs")
    scored = pd.DataFrame(prediction_rows)
    scored.to_csv(output_dir / "model_predictions.csv", index=False)
    return scored


def _evaluate_primary_and_sensitivity(
    predictions: pd.DataFrame, output_dir: Path
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    comparison_rows, scenario_rows, confusion_payload = [], [], {}
    model_benchmarks = json.loads(
        (RESULTS_DIR / "performance_benchmarks.json").read_text(encoding="utf-8")
    )["models"]
    primary = predictions.loc[
        predictions["evaluation_track"].eq("model_evaluation")
        & ~predictions["mixed_transition_window"]
    ].copy()
    if primary.empty:
        raise ValueError("No primary labeled windows are available")

    for model_name in MODEL_NAMES:
        model_frame = primary.loc[primary["model"].eq(model_name)]
        scores = model_frame["anomaly_score"].to_numpy(dtype=float)
        labels = model_frame["primary_label"].to_numpy(dtype=np.int8)
        flags = model_frame["is_anomaly"].to_numpy(dtype=np.int8)
        metrics = calculate_metrics(labels, scores, flags)
        sensitivity_frame = predictions.loc[
            predictions["evaluation_track"].eq("model_evaluation")
            & predictions["model"].eq(model_name)
        ]
        sensitivity_metrics = calculate_metrics(
            sensitivity_frame["sensitivity_label"].to_numpy(dtype=np.int8),
            sensitivity_frame["anomaly_score"].to_numpy(dtype=float),
            sensitivity_frame["is_anomaly"].to_numpy(dtype=np.int8),
        )
        benchmark = model_benchmarks[model_name]
        row = {
            "model": model_name,
            "threshold": EXPECTED_THRESHOLDS[model_name],
            **metrics,
            "sensitivity_any_leak_minute_f1": sensitivity_metrics["f1_score"],
            "sensitivity_any_leak_minute_recall": sensitivity_metrics["recall"],
            "training_seconds_previously_measured": benchmark["training_seconds"],
            "inference_mean_ms_previously_measured": benchmark[
                "single_window_inference_latency"
            ]["mean_milliseconds"],
            "inference_p95_ms_previously_measured": benchmark[
                "single_window_inference_latency"
            ]["p95_milliseconds"],
            "model_file_size_bytes_previously_measured": benchmark["model_file_size_bytes"],
            "acceptance_recall_pass": (
                metrics["recall"] is not None
                and metrics["recall"] >= ACCEPTANCE_TARGETS["recall"]
            ),
            "acceptance_precision_pass": (
                metrics["precision"] is not None
                and metrics["precision"] >= ACCEPTANCE_TARGETS["precision"]
            ),
            "acceptance_f1_pass": (
                metrics["f1_score"] is not None
                and metrics["f1_score"] >= ACCEPTANCE_TARGETS["f1_score"]
            ),
        }
        comparison_rows.append(row)
        tn, fp, fn, tp = confusion_matrix(labels, flags, labels=[0, 1]).ravel()
        confusion_payload[model_name] = {
            "labels": ["normal", "synthetic_leak"],
            "matrix_rows_true_columns_predicted": [[int(tn), int(fp)], [int(fn), int(tp)]],
            "mixed_transition_windows_excluded": int(
                predictions.loc[
                    predictions["evaluation_track"].eq("model_evaluation")
                    & predictions["model"].eq(model_name)
                    & predictions["mixed_transition_window"]
                ].shape[0]
            ),
        }

        scenario_frame = predictions.loc[
            predictions["evaluation_track"].eq("model_evaluation")
            & predictions["model"].eq(model_name)
        ]
        for scenario_id, group in scenario_frame.groupby("scenario_id", sort=True):
            clean = group.loc[~group["mixed_transition_window"]]
            if len(clean):
                scenario_metrics = calculate_metrics(
                    clean["primary_label"].to_numpy(dtype=np.int8),
                    clean["anomaly_score"].to_numpy(dtype=float),
                    clean["is_anomaly"].to_numpy(dtype=np.int8),
                )
            else:
                scenario_metrics = calculate_metrics(
                    group["sensitivity_label"].to_numpy(dtype=np.int8),
                    group["anomaly_score"].to_numpy(dtype=float),
                    group["is_anomaly"].to_numpy(dtype=np.int8),
                )
                scenario_metrics["primary_metrics_note"] = (
                    "No non-mixed primary windows; values describe the any-leak sensitivity labels."
                )
            scenario_rows.append({
                "model": model_name,
                "scenario_id": scenario_id,
                "scenario_name": group["scenario_name"].iloc[0],
                **scenario_metrics,
                "mixed_transition_windows_excluded": int(group["mixed_transition_window"].sum()),
                "anomaly_windows_including_mixed": int(group["is_anomaly"].sum()),
            })
    comparison = pd.DataFrame(comparison_rows)
    scenarios = pd.DataFrame(scenario_rows)
    comparison.to_csv(output_dir / "overall_model_comparison.csv", index=False)
    scenarios.to_csv(output_dir / "per_scenario_performance.csv", index=False)
    _save_json(output_dir / "confusion_matrices.json", confusion_payload)
    return comparison, scenarios, confusion_payload


def _write_curves_and_distributions(
    predictions: pd.DataFrame, output_dir: Path
) -> dict:
    curve_files = {}
    for model_name in MODEL_NAMES:
        subset = predictions.loc[
            predictions["evaluation_track"].eq("model_evaluation")
            & predictions["primary_label"].isin([0, 1])
            & predictions["model"].eq(model_name)
        ]
        labels = subset["primary_label"].to_numpy(dtype=np.int8)
        scores = subset["anomaly_score"].to_numpy(dtype=float)
        if len(np.unique(labels)) < 2:
            curve_files[model_name] = {
                "roc_curve": None,
                "precision_recall_curve": None,
                "reason": "The primary evaluation sample has only one class.",
            }
            continue
        fpr, tpr, _ = roc_curve(labels, scores)
        precision, recall, _ = precision_recall_curve(labels, scores)
        safe_name = model_name.lower().replace(" ", "_")

        fig, ax = plt.subplots(figsize=(6, 5))
        ax.plot(fpr, tpr, label=f"AUC={roc_auc_score(labels, scores):.3f}")
        ax.plot([0, 1], [0, 1], linestyle="--", color="gray")
        ax.set(xlabel="False positive rate", ylabel="True positive rate", title=f"ROC — {model_name}")
        ax.legend()
        fig.tight_layout()
        roc_path = output_dir / f"roc_{safe_name}.png"
        fig.savefig(roc_path, dpi=150)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(6, 5))
        ax.plot(recall, precision, label=f"AP={average_precision_score(labels, scores):.3f}")
        ax.set(xlabel="Recall", ylabel="Precision", title=f"Precision–recall — {model_name}")
        ax.legend()
        fig.tight_layout()
        pr_path = output_dir / f"precision_recall_{safe_name}.png"
        fig.savefig(pr_path, dpi=150)
        plt.close(fig)
        curve_files[model_name] = {
            "roc_curve": roc_path.name,
            "precision_recall_curve": pr_path.name,
        }

        full = predictions.loc[
            predictions["evaluation_track"].eq("model_evaluation")
            & predictions["model"].eq(model_name)
        ]
        fig, ax = plt.subplots(figsize=(7, 5))
        for label, label_name in ((0, "Scenario normal"), (1, "Leak-positive windows")):
            group = full.loc[full["sensitivity_label"].eq(label), "anomaly_score"]
            if len(group):
                ax.hist(group, bins=40, alpha=0.55, density=True, label=label_name)
        ax.axvline(EXPECTED_THRESHOLDS[model_name], color="black", linestyle="--", label="Frozen threshold")
        ax.set(xlabel="Anomaly score", ylabel="Density", title=f"Anomaly score distribution — {model_name}")
        ax.legend()
        fig.tight_layout()
        fig.savefig(output_dir / f"score_distribution_{safe_name}.png", dpi=150)
        plt.close(fig)
    _save_json(output_dir / "curve_file_manifest.json", curve_files)
    return curve_files


def _detection_delays(predictions: pd.DataFrame, output_dir: Path) -> pd.DataFrame:
    rows = []
    leak_manifest = pd.read_csv(output_dir / "episode_manifest.csv")
    leak_manifest = leak_manifest.loc[
        leak_manifest["evaluation_track"].eq("model_evaluation")
        & leak_manifest["truth_class"].eq("synthetic_leak")
    ]
    for episode in leak_manifest.to_dict(orient="records"):
        start = pd.Timestamp(episode["episode_start_utc"])
        for model_name in MODEL_NAMES:
            subset = predictions.loc[
                predictions["episode_id"].eq(episode["episode_id"])
                & predictions["model"].eq(model_name)
                & predictions["leak_injected_minute_count"].gt(0)
                & predictions["is_anomaly"].eq(1)
            ]
            if subset.empty:
                delay, detected = None, False
            else:
                first_detected = pd.Timestamp(
                    subset.sort_values("window_end_utc").iloc[0]["window_end_utc"]
                )
                delay = max(0.0, (first_detected - start).total_seconds() / 60.0)
                detected = True
            rows.append({
                "model": model_name,
                "episode_id": episode["episode_id"],
                "scenario_id": episode["scenario_id"],
                "severity_flow_rate_lpm": episode.get("flow_rate_lpm"),
                "duration_minutes": int(episode["duration_minutes"]),
                "detected": detected,
                "detection_delay_minutes": delay,
                "missed_leak_episode": not detected,
                "interpretation": (
                    "First threshold-crossing window containing injected leak flow; this is "
                    "synthetic onset delay on overlapping window samples."
                ),
            })
    return pd.DataFrame(rows)


def _alert_replay_for_episode(
    model_frame: pd.DataFrame,
    episode_start: pd.Timestamp,
    episode_end: pd.Timestamp,
    replay_id: str,
    model_name: str,
    masked_interval: tuple[pd.Timestamp, pd.Timestamp] | None = None,
) -> dict:
    frame = model_frame.sort_values("window_end_utc").copy()
    frame["window_start_ts"] = pd.to_datetime(frame["window_start_utc"], utc=True)
    frame["window_end_ts"] = pd.to_datetime(frame["window_end_utc"], utc=True)
    masked_count = 0
    if masked_interval:
        outage_start, outage_end = masked_interval
        intersects = (
            frame["window_start_ts"].lt(outage_end)
            & frame["window_end_ts"].ge(outage_start)
        )
        masked_count = int(intersects.sum())
        frame = frame.loc[~intersects].copy()

    grace = pd.Timedelta(minutes=ALERT_REPLAY_DEFINITION["grace_minutes"])
    open_start = None
    last_anomaly = None
    last_scored = None
    stage1_times, stage2_times = [], []
    alert_count = 0
    for row in frame.to_dict(orient="records"):
        at = pd.Timestamp(row["window_end_ts"])
        if last_scored is not None and at - last_scored > grace:
            open_start = None
            last_anomaly = None
        is_anomaly = bool(row["is_anomaly"])
        if is_anomaly:
            if open_start is None:
                open_start = at
                alert_count += 1
                stage1_times.append(None)
                stage2_times.append(None)
            last_anomaly = at
            elapsed = at - open_start
            if elapsed >= pd.Timedelta(hours=24) and stage1_times[-1] is None:
                stage1_times[-1] = at.isoformat()
            if elapsed >= pd.Timedelta(hours=48) and stage2_times[-1] is None:
                stage2_times[-1] = at.isoformat()
        elif (
            open_start is not None
            and last_anomaly is not None
            and at - last_anomaly > grace
        ):
            open_start = None
            last_anomaly = None
        last_scored = at
    # A missing/insufficient interval longer than grace closes the event; never extend through it.
    actual_stage1 = [value for value in stage1_times if value is not None]
    actual_stage2 = [value for value in stage2_times if value is not None]
    first_anomaly = (
        frame.loc[frame["is_anomaly"].eq(1), "window_end_ts"].min()
        if not frame.empty and frame["is_anomaly"].eq(1).any()
        else None
    )
    return {
        "replay_id": replay_id,
        "model": model_name,
        "episode_start_utc": episode_start.isoformat(),
        "episode_end_utc": episode_end.isoformat(),
        "scored_windows": int(len(frame)),
        "masked_windows": masked_count,
        "anomalous_windows": int(frame["is_anomaly"].sum()),
        "alert_episodes_started": alert_count,
        "stage1_warning_count_24h": len(actual_stage1),
        "stage1_first_utc": actual_stage1[0] if actual_stage1 else None,
        "stage2_warning_count_48h": len(actual_stage2),
        "stage2_first_utc": actual_stage2[0] if actual_stage2 else None,
        "expected_stage1_if_anomalies_remain_continuous_utc": (
            (first_anomaly + pd.Timedelta(hours=24)).isoformat()
            if replay_id == "AR-SUSTAINED-50H" and first_anomaly is not None else None
        ),
        "expected_stage2_if_anomalies_remain_continuous_utc": (
            (first_anomaly + pd.Timedelta(hours=48)).isoformat()
            if replay_id == "AR-SUSTAINED-50H" and first_anomaly is not None else None
        ),
        "policy": "Replay only; no real household alerts dispatched.",
    }


def _write_alert_replays(predictions: pd.DataFrame, output_dir: Path) -> pd.DataFrame:
    manifest = pd.read_csv(output_dir / "episode_manifest.csv")
    result_rows = []

    def replay(episode_id, replay_id, masked=False):
        episode = manifest.loc[manifest["episode_id"].eq(episode_id)].iloc[0]
        start = pd.Timestamp(episode["episode_start_utc"])
        end = pd.Timestamp(episode["episode_end_utc"])
        if end - start < pd.Timedelta(hours=48) and replay_id == "AR-SUSTAINED-50H":
            raise ValueError("Held-out episode is shorter than the 48-hour replay")
        selected = predictions.loc[predictions["episode_id"].eq(episode_id)]
        for model_name in MODEL_NAMES:
            model_frame = selected.loc[selected["model"].eq(model_name)]
            masked_interval = None
            if masked:
                replay_config = ALERT_REPLAY_DEFINITION["missing_sensor_replay"]
                masked_interval = (
                    start + pd.Timedelta(minutes=replay_config["outage_start_minute"]),
                    start + pd.Timedelta(
                        minutes=replay_config["outage_start_minute"]
                        + replay_config["outage_duration_minutes"]
                    ),
                )
            result_rows.append(_alert_replay_for_episode(
                model_frame, start, end, replay_id, model_name, masked_interval
            ))

    sustained_id = ALERT_REPLAY_DEFINITION["sustained_episode"]["episode_id"]
    missing_id = ALERT_REPLAY_DEFINITION["missing_sensor_replay"]["episode_id"]
    replay(sustained_id, "AR-SUSTAINED-50H")
    replay(missing_id, "AR-MISSING-SENSOR", masked=True)
    replay("AR-INT-001", "AR-INTERRUPTED-FLOW")
    replay("S02-E01", "AR-LEGIT-HIGH-2H")
    replay("S02-E03", "AR-LEGIT-HIGH-6H")
    results = pd.DataFrame(result_rows)
    results.to_csv(output_dir / "alert_replay_results.csv", index=False)
    return results


def _comparison_chart(comparison: pd.DataFrame, output_dir: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    x = np.arange(len(comparison))
    axes[0].bar(x - 0.18, comparison["recall"], width=0.36, label="Recall")
    axes[0].bar(x + 0.18, comparison["precision"], width=0.36, label="Precision")
    axes[0].axhline(0.90, color="tab:blue", linestyle=":", label="Recall target 0.90")
    axes[0].axhline(0.80, color="tab:orange", linestyle=":", label="Precision target 0.80")
    axes[0].set_xticks(x, comparison["model"], rotation=20, ha="right")
    axes[0].set_ylim(0, 1.05)
    axes[0].set_title("Primary synthetic evaluation")
    axes[0].legend(fontsize=8)
    axes[1].bar(x, comparison["inference_mean_ms_previously_measured"])
    axes[1].set_xticks(x, comparison["model"], rotation=20, ha="right")
    axes[1].set_ylabel("Previously measured mean latency (ms/window)")
    axes[1].set_title("Prior inference latency")
    fig.tight_layout()
    fig.savefig(output_dir / "model_comparison.png", dpi=160)
    plt.close(fig)


def evaluate_prepared(output_dir: Path = OUTPUT_DIR) -> dict:
    output_dir = Path(output_dir)
    config_path = output_dir / "evaluation_config.json"
    if not config_path.is_file():
        raise FileNotFoundError("Run the prepare command before scoring the evaluation")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not config.get("prepared_without_model_scoring"):
        raise ValueError("Evaluation was not prepared in the score-free phase")
    scenario_path = Path(config["scenario_definitions_path"])
    if _sha256(scenario_path) != config["scenarios_sha256"]:
        raise ValueError("Scenario definitions changed after preparation")
    current_hashes = {name: _sha256(path) for name, path in _input_paths().items()}
    if current_hashes != config["input_file_sha256"]:
        raise ValueError("A source or model artifact changed since preparation")
    if _sha256(output_dir / "scenario_definitions.json") != config["scenarios_sha256"]:
        raise ValueError("Scenario definitions file hash does not match configuration")

    with np.load(output_dir / "evaluation_windows.npz", allow_pickle=False) as archive:
        windows = {key: archive[key].copy() for key in archive.files}
    labels = pd.read_csv(output_dir / "ground_truth_window_labels.csv")
    if len(windows["X"]) != len(labels) or windows["X"].shape[1] != 120:
        raise ValueError("Prepared evaluation window shape or label alignment is invalid")
    if not np.array_equal(windows["window_id"], labels["window_id"].to_numpy(dtype=str)):
        raise ValueError("Prepared labels are misaligned with model input windows")
    if not np.array_equal(windows["input_sha256"], labels["input_sha256"].to_numpy(dtype=str)):
        raise ValueError("Prepared input hashes do not align with labels")
    if windows["primary_label"].shape != (len(windows["X"]),):
        raise ValueError("Prepared label vector has an invalid shape")

    model_hashes_before = {
        name: _sha256(path) for name, path in MODEL_ARTIFACTS.items()
    }
    models = _load_models()
    predictions = _write_predictions(output_dir, windows, models)
    comparison, per_scenario, confusion_payload = _evaluate_primary_and_sensitivity(
        predictions, output_dir
    )
    curves = _write_curves_and_distributions(predictions, output_dir)
    delays = _detection_delays(predictions, output_dir)
    delays.to_csv(output_dir / "detection_delays.csv", index=False)
    alert_replays = _write_alert_replays(predictions, output_dir)
    _comparison_chart(comparison, output_dir)
    del models

    model_hashes_after = {
        name: _sha256(path) for name, path in MODEL_ARTIFACTS.items()
    }
    if model_hashes_before != model_hashes_after:
        raise RuntimeError("A trained model artifact changed during evaluation")

    input_hashes_after = {name: _sha256(path) for name, path in _input_paths().items()}
    if current_hashes != input_hashes_after:
        raise RuntimeError("A source or model input changed during scoring")
    test = pd.read_csv(INPUT_DIR / "minute_aggregates.csv", parse_dates=["timestamp"])
    test = test.loc[test["partition"].eq("test")]
    if len(test) != config["partition_policy"]["test_minute_count"]:
        raise RuntimeError("Held-out test partition changed during evaluation")
    zero_flow_share = float((test["flow_rate"] <= 0.05).mean())

    primary_prediction_frame = predictions.loc[
        predictions["evaluation_track"].eq("model_evaluation")
    ]
    legitimate = primary_prediction_frame.loc[
        primary_prediction_frame["scenario_id"].isin(["S02", "S03"])
    ]
    summary = {
        "completed_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "seed": SEED,
        "background": {
            "partition": "test",
            "minute_count": int(config["partition_policy"]["test_minute_count"]),
            "episode_count": int(
                len(pd.read_csv(output_dir / "episode_manifest.csv").query(
                    "evaluation_track == 'model_evaluation'"
                ))
            ),
            "window_count_including_alert_only": int(len(windows["X"])),
            "model_evaluation_window_count": int(
                (windows["evaluation_track"] == "model_evaluation").sum()
            ),
            "primary_labeled_model_window_count": int(
                (
                    (windows["evaluation_track"] == "model_evaluation")
                    & (windows["primary_label"] >= 0)
                ).sum()
            ),
            "mixed_transition_window_count": int(
                (
                    (windows["evaluation_track"] == "model_evaluation")
                    & (windows["primary_label"] == -1)
                ).sum()
            ),
            "source_is_unlabeled_and_assumed_predominantly_normal": True,
            "windows_are_overlapping_and_backgrounds_reused": True,
        },
        "primary_class_distribution": {
            "synthetic_leak_positive_windows": int(
                (
                    (windows["evaluation_track"] == "model_evaluation")
                    & (windows["primary_label"] == 1)
                ).sum()
            ),
            "scenario_normal_negative_windows": int(
                (
                    (windows["evaluation_track"] == "model_evaluation")
                    & (windows["primary_label"] == 0)
                ).sum()
            ),
            "mixed_transition_windows_excluded_from_primary": int(
                (
                    (windows["evaluation_track"] == "model_evaluation")
                    & (windows["primary_label"] == -1)
                ).sum()
            ),
        },
        "model_thresholds": EXPECTED_THRESHOLDS,
        "threshold_policy": (
            "Frozen validation 95th percentile, NumPy higher method; anomaly when score >= threshold."
        ),
        "background_flow_profile": {
            "share_minutes_flow_le_0_05_lpm": zero_flow_share,
            "median_flow_lpm": float(test["flow_rate"].median()),
            "p95_flow_lpm": float(test["flow_rate"].quantile(0.95)),
            "max_observed_flow_lpm": float(test["flow_rate"].max()),
            "missing_pressure_minutes": int(test["pressure_level"].isna().sum()),
            "interpretation": (
                "The high zero-flow share can influence model behavior and synthetic scenario "
                "metrics; it is a property of the recorded held-out background."
            ),
        },
        "overall_model_comparison": comparison.to_dict(orient="records"),
        "per_scenario_results": per_scenario.to_dict(orient="records"),
        "confusion_matrices": confusion_payload,
        "detection_delay_summary": {
            model_name: {
                "detected_leak_episodes": int(
                    delays.loc[delays["model"].eq(model_name), "detected"].sum()
                ),
                "total_leak_episodes": int(
                    delays.loc[delays["model"].eq(model_name)].shape[0]
                ),
                "missed_leak_episodes": int(
                    delays.loc[
                        delays["model"].eq(model_name), "missed_leak_episode"
                    ].sum()
                ),
            }
            for model_name in MODEL_NAMES
        },
        "legitimate_high_consumption_false_alarm_windows": {
            model_name: int(
                legitimate.loc[
                    legitimate["model"].eq(model_name), "is_anomaly"
                ].sum()
            )
            for model_name in MODEL_NAMES
        },
        "alert_replay_rows": alert_replays.to_dict(orient="records"),
        "curve_files": curves,
        "acceptance_targets": ACCEPTANCE_TARGETS,
        "evaluation_integrity": {
            "source_input_hashes_before_scoring": current_hashes,
            "source_input_hashes_after_scoring": input_hashes_after,
            "model_artifact_hashes_before": model_hashes_before,
            "model_artifact_hashes_after": model_hashes_after,
            "identical_model_input_windows_verified": True,
            "training_or_validation_background_leakage": False,
            "thresholds_refit_or_adjusted": False,
            "models_retrained_or_modified": False,
            "original_household_csv_modified": False,
            "database_accessed_or_modified": False,
        },
        "limitations": [
            "Synthetic results are not physical leak observations or established household detection accuracy.",
            "Source background is unlabeled and assumed predominantly normal.",
            "Scenario flow/pressure mappings are assumptions because hydraulic calibration is unavailable.",
            "Windows overlap by 45 minutes and scenarios reuse held-out timestamp anchors; they are correlated.",
            "Ground-truth labels describe only injected synthetic episodes and the defined scenario policy.",
            "Alert results are offline replays; no real alerts were dispatched.",
            "No critical-alert threshold was invented or calibrated.",
        ],
    }
    _save_json(output_dir / "evaluation_summary.json", summary)
    report_text = build_human_report(summary, output_dir)
    (output_dir / "evaluation_report.md").write_text(report_text, encoding="utf-8")
    return {
        "output_dir": str(output_dir.resolve()),
        "models": comparison.to_dict(orient="records"),
        "episodes": int(summary["background"]["episode_count"]),
        "evaluation_windows": int(summary["background"]["model_evaluation_window_count"]),
        "mixed_windows": summary["background"]["mixed_transition_window_count"],
        "alert_replay_rows": int(len(alert_replays)),
        "model_artifacts_unchanged": model_hashes_before == model_hashes_after,
    }


def build_human_report(summary: dict, output_dir: Path) -> str:
    lines = [
        "# Phase 2 Synthetic Leak-Injection Evaluation",
        "",
        f"Completed: {summary['completed_at_utc']}",
        "",
        "## Scope and integrity",
        "",
        (
            f"Used {summary['background']['minute_count']:,} held-out test minutes only, "
            f"across {summary['background']['episode_count']} model-level synthetic episodes. "
            f"The model evaluation produced {summary['background']['model_evaluation_window_count']:,} "
            f"windows, including {summary['background']['mixed_transition_window_count']:,} "
            "mixed leak-transition windows excluded from primary metrics. The remaining primary "
            f"class distribution is {summary['primary_class_distribution']['synthetic_leak_positive_windows']} "
            f"synthetic-leak positive and {summary['primary_class_distribution']['scenario_normal_negative_windows']} "
            "scenario-normal negative windows. Two additional episodes are alert-replay-only."
        ),
        (
            "The original household background is unlabeled and assumed predominantly normal; "
            "that assumption is not verified. These scores are synthetic evaluation evidence, "
            "not physical leak detection accuracy."
        ),
        "",
        "The original household CSV, preprocessed files, database, and model artifacts were preserved. "
        "All three models received identical 120-feature inputs, one application of the training-fitted "
        "scaler, and frozen validation thresholds. Models were not retrained.",
        "",
        (
            f"The held-out background has {summary['background_flow_profile']['share_minutes_flow_le_0_05_lpm']:.1%} "
            f"of minutes at or below 0.05 L/min (median {summary['background_flow_profile']['median_flow_lpm']:.3f} "
            f"L/min; maximum {summary['background_flow_profile']['max_observed_flow_lpm']:.3f} L/min). "
            "The high zero-flow share can influence model behavior and is considered in interpreting results."
        ),
        "",
        "## Overall primary metrics",
        "",
        "| Model | Windows | Flagged | Flagged % | TP | TN | FP | FN | Precision | Recall | F1 | Specificity | FPR | FNR | ROC-AUC | PR-AUC |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary["overall_model_comparison"]:
        fmt = lambda value: "N/A" if value is None or pd.isna(value) else f"{value:.3f}"
        lines.append(
            f"| {row['model']} | {row['window_count']} | {row['anomalous_window_count']} | "
            f"{row['anomalous_window_percent']:.1f} | {row['true_positives']} | "
            f"{row['true_negatives']} | {row['false_positives']} | {row['false_negatives']} | "
            f"{fmt(row['precision'])} | {fmt(row['recall'])} | {fmt(row['f1_score'])} | "
            f"{fmt(row['specificity'])} | {fmt(row['false_positive_rate'])} | "
            f"{fmt(row['false_negative_rate'])} | {fmt(row['roc_auc'])} | "
            f"{fmt(row['pr_auc_average_precision'])} |"
        )
    lines.extend(["", "## Acceptance targets", ""])
    for row in summary["overall_model_comparison"]:
        lines.append(
            f"- **{row['model']}**: recall >= 0.90 "
            f"{'PASS' if row['acceptance_recall_pass'] else 'FAIL'}; precision >= 0.80 "
            f"{'PASS' if row['acceptance_precision_pass'] else 'FAIL'}; F1 >= 0.85 "
            f"{'PASS' if row['acceptance_f1_pass'] else 'FAIL'}."
        )
    lines.extend([
        "",
        "## Detection delay and legitimate-use false alarms",
        "",
    ])
    for model_name, values in summary["detection_delay_summary"].items():
        lines.append(
            f"- **{model_name}** detected {values['detected_leak_episodes']}/"
            f"{values['total_leak_episodes']} synthetic leak episodes; "
            f"{values['missed_leak_episodes']} missed."
        )
    for model_name, count in summary["legitimate_high_consumption_false_alarm_windows"].items():
        lines.append(
            f"- **{model_name}** flagged {count} windows in S02/S03 legitimate high/intermittent "
            "consumption scenarios. This is a window count, not a count of independent events."
        )
    lines.extend([
        "",
        "## Model efficiency (previously measured)",
        "",
        "| Model | Training seconds | Mean inference ms/window | P95 inference ms/window | Artifact bytes |",
        "|---|---:|---:|---:|---:|",
    ])
    for row in summary["overall_model_comparison"]:
        lines.append(
            f"| {row['model']} | {row['training_seconds_previously_measured']:.3f} | "
            f"{row['inference_mean_ms_previously_measured']:.3f} | "
            f"{row['inference_p95_ms_previously_measured']:.3f} | "
            f"{row['model_file_size_bytes_previously_measured']:,} |"
        )
    lines.extend(["", "## Scenario metrics", ""])
    for scenario_id in sorted({
        row["scenario_id"] for row in summary["per_scenario_results"]
    }):
        lines.append(f"### {scenario_id}")
        lines.append("")
        lines.append("| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for row in summary["per_scenario_results"]:
            if row["scenario_id"] != scenario_id:
                continue
            fmt = lambda value: "N/A" if value is None or pd.isna(value) else f"{value:.3f}"
            lines.append(
                f"| {row['model']} | {row['window_count']} | {row['positive_windows']} | "
                f"{row['false_positives']} | {row['false_negatives']} | {fmt(row['precision'])} | "
                f"{fmt(row['recall'])} | {fmt(row['f1_score'])} | {fmt(row['roc_auc'])} | "
                f"{fmt(row['pr_auc_average_precision'])} |"
            )
        lines.append("")
    lines.extend([
        "## Alert-level replay",
        "",
        "The replay applies the existing 24/48-hour persistence behavior and 30-minute grace to "
        "thresholded score windows. A separate 50-hour synthetic stream on held-out test timestamps "
        "provided enough complete windows to observe both stages. A 60-minute simulated sensor outage "
        "masks overlapping inference opportunities and splits the persistence run. The separate "
        "interrupted-flow scenario uses a 90-minute no-leak interval; all three models started two "
        "distinct replay episodes. The 2-hour and 6-hour legitimate-use replays generated no 24-hour "
        "or 48-hour stages. All replay results are offline; no household notifications were generated.",
        "",
        "| Replay | Model | Anomalous windows | Stage 1 | Stage 2 | Masked windows |",
        "|---|---|---:|---:|---:|---:|",
    ])
    for row in summary["alert_replay_rows"]:
        lines.append(
            f"| {row['replay_id']} | {row['model']} | {row['anomalous_windows']} | "
            f"{row['stage1_warning_count_24h']} | {row['stage2_warning_count_48h']} | "
            f"{row['masked_windows']} |"
        )
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {item}" for item in summary["limitations"])
    lines.extend([
        "",
        "## Output files",
        "",
        f"All generated results: `{output_dir.resolve()}`",
        "",
        "See `scenario_definitions.json` for prespecified parameters, `evaluation_config.json` "
        "for provenance and hashes, `model_predictions.csv` for timestamped scores, "
        "`ground_truth_window_labels.csv` for labels, and `evaluation_summary.json` for full metrics.",
        "",
    ])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=("prepare", "evaluate"),
        help="prepare score-free scenarios/windows, or score already prepared windows",
    )
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    if args.command == "prepare":
        result = prepare_evaluation(args.output_dir)
    else:
        result = evaluate_prepared(args.output_dir)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
