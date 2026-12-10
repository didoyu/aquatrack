"""Verify deployed Phase 2 scoring against frozen evaluation outputs and benchmark the host."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psutil
import sklearn


BACKEND_DIR = Path(__file__).resolve().parents[1]
PHASE2_DIR = BACKEND_DIR / "experiments" / "output" / "phase2_actual"
ARTIFACT_DIR = PHASE2_DIR / "training_results"
EVALUATION_DIR = PHASE2_DIR / "synthetic_evaluation"
RESULTS_DIR = PHASE2_DIR / "integration_results"
MODEL_NAME = "Isolation Forest"
MODEL_FILE = ARTIFACT_DIR / "isolation_forest.joblib"
SCALER_FILE = PHASE2_DIR / "feature_scaler.joblib"
FEATURE_NAMES_FILE = PHASE2_DIR / "window_feature_names.json"
THRESHOLDS_FILE = ARTIFACT_DIR / "anomaly_thresholds.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    sys.path.insert(0, str(BACKEND_DIR))

    import django

    django.setup()

    from detection.phase2_inference import load_phase2_model_artifacts, score_phase2_window

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with np.load(EVALUATION_DIR / "evaluation_windows.npz", allow_pickle=False) as archive:
        windows = archive["X"].copy()
        window_ids = archive["window_id"].astype(str)
    predictions = pd.read_csv(EVALUATION_DIR / "model_predictions.csv")
    expected = predictions.loc[predictions["model"].eq(MODEL_NAME)].set_index("window_id")
    if len(windows) != len(window_ids) or len(window_ids) != len(expected):
        raise ValueError("Frozen evaluation inputs and Isolation Forest predictions are misaligned")
    if set(window_ids) != set(expected.index.astype(str)):
        raise ValueError("Frozen evaluation window IDs do not match saved prediction IDs")

    load_status = load_phase2_model_artifacts(force_reload=True, model_name=MODEL_NAME)
    if not load_status["loaded"]:
        raise RuntimeError(f"Could not load {MODEL_NAME}: {load_status['error']}")
    model_configurations = json.loads(
        (ARTIFACT_DIR / "model_configurations.json").read_text(encoding="utf-8")
    )
    threshold_config = json.loads(THRESHOLDS_FILE.read_text(encoding="utf-8"))
    threshold_entry = threshold_config["thresholds"][MODEL_NAME]

    process = psutil.Process()
    memory_before = process.memory_info().rss
    cpu_before = process.cpu_times()
    latencies_ms = []
    peak_rss = memory_before
    rows = []
    benchmark_loop_started = time.perf_counter()
    for window_id, features in zip(window_ids, windows):
        started = time.perf_counter_ns()
        score, flagged = score_phase2_window(features.reshape(1, -1))
        elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
        latencies_ms.append(elapsed_ms)
        peak_rss = max(peak_rss, process.memory_info().rss)

        reference = expected.loc[window_id]
        reference_score = float(reference["anomaly_score"])
        reference_flag = bool(reference["is_anomaly"])
        rows.append({
            "window_id": window_id,
            "django_score": score,
            "saved_score": reference_score,
            "absolute_score_difference": abs(score - reference_score),
            "django_is_anomaly": flagged,
            "saved_is_anomaly": reference_flag,
            "score_matches": abs(score - reference_score) <= 1e-12,
            "flag_matches": flagged == reference_flag,
        })

    cpu_after = process.cpu_times()
    benchmark_loop_seconds = time.perf_counter() - benchmark_loop_started
    memory_after = process.memory_info().rss
    result_frame = pd.DataFrame(rows)
    result_frame.to_csv(RESULTS_DIR / "inference_consistency.csv", index=False)
    consistent = bool(
        result_frame["score_matches"].all() and result_frame["flag_matches"].all()
    )
    cpu_seconds = (
        cpu_after.user + cpu_after.system - cpu_before.user - cpu_before.system
    )
    elapsed_seconds = sum(latencies_ms) / 1000
    latency = np.asarray(latencies_ms, dtype=np.float64)
    benchmark = {
        "model": MODEL_NAME,
        "input_count": len(latencies_ms),
        "scoring_calls": "one 120-feature window per call; model loading and disk IO excluded",
        "latency_ms": {
            "mean": float(np.mean(latency)),
            "median": float(np.median(latency)),
            "p95": float(np.percentile(latency, 95)),
            "p99": float(np.percentile(latency, 99)),
            "minimum": float(np.min(latency)),
            "maximum": float(np.max(latency)),
        },
        "throughput_windows_per_second": len(latencies_ms) / elapsed_seconds,
        "process_cpu_seconds_during_benchmark_loop": cpu_seconds,
        "benchmark_loop_wall_seconds_including_resource_sampling": benchmark_loop_seconds,
        "process_cpu_percent_of_one_core_during_benchmark_loop": (
            100 * cpu_seconds / benchmark_loop_seconds if benchmark_loop_seconds else None
        ),
        "process_rss_bytes": {
            "before_scoring": memory_before,
            "peak_observed_during_scoring": peak_rss,
            "after_scoring": memory_after,
            "change": memory_after - memory_before,
            "note": "RSS sampling occurs after each timed scoring call; excludes model load.",
        },
        "model_file_size_bytes": MODEL_FILE.stat().st_size,
        "raspberry_pi_benchmark": "pending; target hardware was not available",
        "host": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "logical_cpu_count": psutil.cpu_count(logical=True),
            "python": platform.python_version(),
            "scikit_learn": sklearn.__version__,
        },
    }
    configuration = {
        "deployment_profile": "phase2_actual",
        "default_model": MODEL_NAME,
        "mode": "shadow",
        "model_version": load_status["model_version"],
        "score_convention": "-IsolationForest.score_samples(scaled_window)",
        "threshold": load_status["threshold"],
        "threshold_policy": threshold_entry,
        "model_configuration": model_configurations["models"][MODEL_NAME],
        "features": {
            "count": int(windows.shape[1]),
            "ordering_file": str(FEATURE_NAMES_FILE.relative_to(BACKEND_DIR)),
            "scaler_file": str(SCALER_FILE.relative_to(BACKEND_DIR)),
            "input_note": "Saved evaluation windows are already scaled; the scorer applies no scaler.",
        },
        "artifacts": {
            str(path.relative_to(BACKEND_DIR)): {
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
            for path in (
                MODEL_FILE, SCALER_FILE, FEATURE_NAMES_FILE, THRESHOLDS_FILE,
                EVALUATION_DIR / "evaluation_windows.npz",
                EVALUATION_DIR / "model_predictions.csv",
            )
        },
        "evaluation_inputs": {
            "window_count": int(len(windows)),
            "input_shape": list(windows.shape),
            "unique_window_ids": int(len(set(window_ids))),
        },
    }
    consistency = {
        "model": MODEL_NAME,
        "window_count": int(len(result_frame)),
        "score_tolerance": 1e-12,
        "scores_matching": int(result_frame["score_matches"].sum()),
        "flags_matching": int(result_frame["flag_matches"].sum()),
        "maximum_absolute_score_difference": float(
            result_frame["absolute_score_difference"].max()
        ),
        "fully_consistent": consistent,
        "reference": str(
            (EVALUATION_DIR / "model_predictions.csv").relative_to(BACKEND_DIR)
        ),
    }
    test_results_path = RESULTS_DIR / "automated_test_results.txt"
    test_summary = (
        test_results_path.read_text(encoding="utf-8").strip()
        if test_results_path.exists()
        else "Automated test results have not been recorded."
    )

    (RESULTS_DIR / "model_configuration.json").write_text(
        json.dumps(configuration, indent=2) + "\n", encoding="utf-8"
    )
    (RESULTS_DIR / "inference_consistency.json").write_text(
        json.dumps(consistency, indent=2) + "\n", encoding="utf-8"
    )
    (RESULTS_DIR / "performance_benchmarks.json").write_text(
        json.dumps(benchmark, indent=2) + "\n", encoding="utf-8"
    )
    pd.DataFrame([{
        "model": MODEL_NAME,
        "mean_latency_ms": benchmark["latency_ms"]["mean"],
        "median_latency_ms": benchmark["latency_ms"]["median"],
        "p95_latency_ms": benchmark["latency_ms"]["p95"],
        "p99_latency_ms": benchmark["latency_ms"]["p99"],
        "windows_per_second": benchmark["throughput_windows_per_second"],
        "model_file_size_bytes": benchmark["model_file_size_bytes"],
        "cpu_seconds": cpu_seconds,
        "cpu_percent_of_one_core": benchmark[
            "process_cpu_percent_of_one_core_during_benchmark_loop"
        ],
        "rss_before_bytes": memory_before,
        "rss_peak_observed_bytes": peak_rss,
        "rss_after_bytes": memory_after,
    }]).to_csv(RESULTS_DIR / "performance_benchmarks.csv", index=False)

    modified_files = [
        "config/settings.py",
        ".env.example",
        "README.md",
        "detection/phase2_inference.py",
        "detection/models.py",
        "detection/migrations/0003_phase2_isolation_forest_default.py",
        "detection/test_phase2_inference.py",
        "experiments/benchmark_phase2_integration.py",
    ]
    report = f"""# Phase 2 Integration Results

## Result

- Default: {MODEL_NAME} (`{load_status['model_version']}`), shadow mode.
- Artifact loading: passed; saved threshold: `{load_status['threshold']}`.
- Offline evaluation parity: {consistency['scores_matching']}/{consistency['window_count']} scores and {consistency['flags_matching']}/{consistency['window_count']} flags match; maximum score difference `{consistency['maximum_absolute_score_difference']}`.
- Benchmark: {benchmark['input_count']} windows; mean latency `{benchmark['latency_ms']['mean']:.6f} ms`, p95 `{benchmark['latency_ms']['p95']:.6f} ms`; CPU `{benchmark['process_cpu_percent_of_one_core_during_benchmark_loop']:.2f}%` of one core; observed RSS peak `{benchmark['process_rss_bytes']['peak_observed_during_scoring']}` bytes; model file `{benchmark['model_file_size_bytes']}` bytes.
- Raspberry Pi benchmarking: pending (hardware unavailable).

## Verification

{test_summary}

Feature-parity tests cover five-second input aggregation, the 60-minute window, 15-minute cadence,
feature ordering, and a single scaler application. Integration tests cover household scoping,
shadow-mode isolation, idempotency, insufficient readings, persistence interruption, and the
existing 24-hour/48-hour alert stages.

## Files changed for this integration

{chr(10).join(f"- `{path}`" for path in modified_files)}

## Scope and limitations

Parity uses the identical 120-feature scaled windows and saved Isolation Forest predictions from
the held-out synthetic evaluation. This validates inference reproducibility, not physical
leak-detection accuracy. Model loading and I/O are excluded from scoring latency. RSS is sampled
around scoring; CPU utilization is process CPU time expressed as a percentage of one logical core.
No production database was modified by this benchmark. The local configuration has no
`AQUATRACK_ML_HOUSEHOLD_ID`, so live inference against a configured production household was not
attempted. The proposed critical alert remains unimplemented and uncalibrated.

## Start, select, or roll back

From `aquatrack-backend`, set `AQUATRACK_ML_PROFILE=phase2_actual`,
`AQUATRACK_ML_MODE=shadow`, `AQUATRACK_PHASE2_MODEL=Isolation Forest`, and the confirmed
`AQUATRACK_ML_HOUSEHOLD_ID`; apply `python manage.py migrate`, then start with
`python manage.py runserver`. Use `AQUATRACK_PHASE2_MODEL=One-Class SVM` to switch the Phase 2
artifact, or `AQUATRACK_ML_PROFILE=legacy` to restore the previous loader. Keep shadow mode until
independently labeled physical events validate the predictions.

## Saved artifacts

- `model_configuration.json`
- `inference_consistency.json` and `inference_consistency.csv`
- `performance_benchmarks.json` and `performance_benchmarks.csv`
- `automated_test_results.txt`
"""
    (RESULTS_DIR / "integration_report.md").write_text(report, encoding="utf-8")
    if not consistent:
        raise AssertionError(
            "Django Phase 2 scores or flags differ from the frozen evaluation outputs"
        )
    print(json.dumps({
        "integration_results": str(RESULTS_DIR),
        "consistency": consistency,
        "performance": benchmark,
    }, indent=2))


if __name__ == "__main__":
    main()
