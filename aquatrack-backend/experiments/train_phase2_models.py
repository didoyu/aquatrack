"""Train and evaluate AquaTrack anomaly models on prepared Household 2 windows."""
from __future__ import annotations

import argparse
import json
import os
import platform
import random
import threading
import time
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import psutil
import sklearn


ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT = ROOT / "output" / "phase2_actual"
DEFAULT_OUTPUT = DEFAULT_INPUT / "training_results"
SEED = 42
FEATURES = ("flow_rate", "pressure_level")
FEATURE_COUNT = 120
EXPECTED_WINDOWS = {"train": 1347, "validation": 286, "test": 277}
THRESHOLD_PERCENTILE = 95
THRESHOLD_METHOD = "higher"
EPOCHS = 60
BATCH_SIZE = 128


def select_threshold(validation_scores, percentile: int = THRESHOLD_PERCENTILE) -> float:
    scores = np.asarray(validation_scores, dtype=np.float64)
    if scores.ndim != 1 or scores.size == 0 or not np.isfinite(scores).all():
        raise ValueError("Validation scores must be a non-empty finite one-dimensional array")
    if not 0 < percentile < 100:
        raise ValueError("Threshold percentile must be between 0 and 100")
    return float(np.percentile(scores, percentile, method=THRESHOLD_METHOD))


def summarize_scores(scores, threshold: float) -> dict:
    values = np.asarray(scores, dtype=np.float64)
    if values.ndim != 1 or values.size == 0 or not np.isfinite(values).all():
        raise ValueError("Scores must be a non-empty finite one-dimensional array")
    flagged = int(np.count_nonzero(values >= threshold))
    return {
        "window_count": int(values.size),
        "threshold": float(threshold),
        "flagged_anomaly_count": flagged,
        "flagged_anomaly_percent": float(100.0 * flagged / values.size),
        "score_min": float(np.min(values)),
        "score_median": float(np.median(values)),
        "score_mean": float(np.mean(values)),
        "score_max": float(np.max(values)),
    }


def make_prediction_frame(partition: str, model_name: str, windows: dict,
                          scores: np.ndarray, threshold: float) -> pd.DataFrame:
    values = np.asarray(scores, dtype=np.float64)
    if len(values) != len(windows["X"]):
        raise ValueError("Each prediction score must map to exactly one window")
    return pd.DataFrame({
        "partition": partition,
        "model": model_name,
        "window_start_utc": windows["window_start_utc"],
        "window_end_utc": windows["window_end_utc"],
        "segment_id": windows["segment_id"],
        "anomaly_score": values,
        "threshold": float(threshold),
        "flagged_anomaly": values >= threshold,
    })


def _expected_feature_names() -> list[str]:
    return [
        f"minute_{minute_index:02d}_{feature}"
        for minute_index in range(60)
        for feature in FEATURES
    ]


def load_prepared_inputs(input_dir: Path) -> tuple[dict, list[str], object, dict, dict]:
    input_dir = Path(input_dir)
    report_path = input_dir / "preprocessing_report.json"
    scaler_path = input_dir / "feature_scaler.joblib"
    names_path = input_dir / "window_feature_names.json"
    required = [report_path, scaler_path, names_path] + [
        input_dir / f"{partition}_windows.npz" for partition in EXPECTED_WINDOWS
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Prepared Phase 2 input files are missing: {missing}")

    preprocessing_report = json.loads(report_path.read_text(encoding="utf-8"))
    if preprocessing_report["labels"]["known_source_labels"] != 0:
        raise ValueError("Expected unlabeled source data; refusing to create or infer targets")
    feature_names = json.loads(names_path.read_text(encoding="utf-8"))
    if feature_names != _expected_feature_names():
        raise ValueError("Prepared window feature order does not match the expected 120-feature layout")

    scaler = joblib.load(scaler_path)
    if getattr(scaler, "n_features_in_", None) != len(FEATURES):
        raise ValueError("Preprocessing scaler must contain exactly the two primary features")

    partitions = {}
    for partition, expected_count in EXPECTED_WINDOWS.items():
        with np.load(input_dir / f"{partition}_windows.npz", allow_pickle=False) as archive:
            required_arrays = {"X", "window_start_utc", "window_end_utc", "segment_id"}
            if not required_arrays.issubset(archive.files):
                raise ValueError(f"{partition} window file has an unexpected schema")
            windows = {key: archive[key].copy() for key in required_arrays}
        x = np.asarray(windows["X"], dtype=np.float32)
        if x.shape != (expected_count, FEATURE_COUNT):
            raise ValueError(
                f"{partition} windows have shape {x.shape}; expected "
                f"({expected_count}, {FEATURE_COUNT})"
            )
        if not np.isfinite(x).all():
            raise ValueError(f"{partition} windows contain non-finite features")
        if any(len(windows[key]) != expected_count for key in (
            "window_start_utc", "window_end_utc", "segment_id"
        )):
            raise ValueError(f"{partition} window metadata length does not match its features")
        windows["X"] = x
        partitions[partition] = windows

    source_rows = pd.read_csv(input_dir / "minute_aggregates.csv")
    zero_flow = {}
    for partition, rows in source_rows.groupby("partition", sort=False):
        flow = pd.to_numeric(rows["flow_rate"], errors="coerce")
        zero_flow[partition] = {
            "minute_count": int(len(rows)),
            "exact_zero_count": int(flow.eq(0).sum()),
            "exact_zero_percent": float(100.0 * flow.eq(0).mean()),
            "zero_or_near_zero_count_le_0_05_lpm": int(flow.le(0.05).sum()),
            "zero_or_near_zero_percent_le_0_05_lpm": float(100.0 * flow.le(0.05).mean()),
        }
    return partitions, feature_names, scaler, preprocessing_report, zero_flow


class _ResourceSampler:
    def __init__(self, sample_interval_seconds: float = 0.1):
        self.process = psutil.Process(os.getpid())
        self.sample_interval_seconds = sample_interval_seconds
        self.stop_event = threading.Event()
        self.thread = None
        self.rss_samples = []
        self.cpu_percent_samples = []

    def __enter__(self):
        self.rss_before = int(self.process.memory_info().rss)
        self.cpu_before = self.process.cpu_times()
        self.process.cpu_percent(None)
        self.rss_samples.append(self.rss_before)

        def sample():
            while not self.stop_event.wait(self.sample_interval_seconds):
                self.rss_samples.append(int(self.process.memory_info().rss))
                self.cpu_percent_samples.append(float(self.process.cpu_percent(None)))

        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop_event.set()
        self.thread.join()
        self.rss_after = int(self.process.memory_info().rss)
        self.rss_samples.append(self.rss_after)
        cpu_after = self.process.cpu_times()
        self.cpu_seconds = float(
            (cpu_after.user + cpu_after.system)
            - (self.cpu_before.user + self.cpu_before.system)
        )

    def result(self, elapsed_seconds: float) -> dict:
        return {
            "elapsed_seconds": float(elapsed_seconds),
            "process_cpu_seconds": self.cpu_seconds,
            "rss_before_bytes": self.rss_before,
            "rss_after_bytes": self.rss_after,
            "rss_peak_sampled_bytes": max(self.rss_samples),
            "rss_peak_delta_bytes": max(self.rss_samples) - self.rss_before,
            "cpu_percent_sampled_mean": (
                float(np.mean(self.cpu_percent_samples)) if self.cpu_percent_samples else None
            ),
            "cpu_percent_sampled_max": (
                float(np.max(self.cpu_percent_samples)) if self.cpu_percent_samples else None
            ),
            "resource_sample_interval_seconds": self.sample_interval_seconds,
        }


def _measure(action) -> tuple[object, dict]:
    with _ResourceSampler() as sampler:
        started = time.perf_counter()
        value = action()
        elapsed = time.perf_counter() - started
    return value, sampler.result(elapsed)


def _score_autoencoder(model, values: np.ndarray) -> np.ndarray:
    reconstructed = model(values, training=False).numpy()
    return np.mean(np.square(values - reconstructed), axis=1)


def _score_model(name: str, model, values: np.ndarray) -> np.ndarray:
    if name == "Dense Autoencoder":
        return _score_autoencoder(model, values)
    if name == "Isolation Forest":
        return -model.score_samples(values)
    if name == "One-Class SVM":
        return -model.decision_function(values).ravel()
    raise ValueError(f"Unknown anomaly model: {name}")


def _latency_benchmark(name: str, model, test_windows: np.ndarray,
                       repetitions: int = 50) -> dict:
    sample = test_windows[:1]
    _score_model(name, model, sample)
    timings = []
    for index in range(repetitions):
        sample = test_windows[index % len(test_windows):index % len(test_windows) + 1]
        started = time.perf_counter()
        _score_model(name, model, sample)
        timings.append((time.perf_counter() - started) * 1000)
    values = np.asarray(timings)
    return {
        "method": "single-window synchronous inference after one warm-up call",
        "samples": int(repetitions),
        "mean_milliseconds": float(np.mean(values)),
        "median_milliseconds": float(np.median(values)),
        "p95_milliseconds": float(np.percentile(values, 95)),
        "max_milliseconds": float(np.max(values)),
    }


def _save_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")


def _save_loss_plot(history: dict, path: Path) -> None:
    epochs = np.arange(1, len(history["loss"]) + 1)
    fig, axis = plt.subplots(figsize=(8, 5))
    axis.plot(epochs, history["loss"], label="Training MSE")
    axis.plot(epochs, history["val_loss"], label="Validation MSE")
    axis.set_xlabel("Epoch")
    axis.set_ylabel("Mean squared error")
    axis.set_title("Phase 2 Dense Autoencoder Loss")
    axis.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _save_score_plot(scores: dict, thresholds: dict, path: Path) -> None:
    names = list(scores)
    fig, axes = plt.subplots(1, len(names), figsize=(16, 5))
    for axis, name in zip(axes, names):
        for partition, color in (("validation", "tab:blue"), ("test", "tab:orange")):
            axis.hist(
                scores[name][partition],
                bins=30,
                alpha=0.55,
                color=color,
                label=partition.capitalize(),
            )
        axis.axvline(
            thresholds[name]["threshold"],
            color="black",
            linestyle="--",
            label="Validation 95th percentile",
        )
        axis.set_title(name)
        axis.set_xlabel("Anomaly score (higher = more anomalous)")
        axis.set_ylabel("Window count")
        axis.legend(fontsize="small")
    fig.suptitle("Unlabeled Phase 2 Anomaly Score Distributions")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _write_human_report(path: Path, summary: dict) -> None:
    lines = [
        "# AquaTrack Phase 2 Actual-Data Training",
        "",
        "## Method and limitations",
        "",
        "- Household 2 prepared arrays were already scaled; no additional scaling was applied.",
        "- The 1,347 training windows were treated as an **assumed normal baseline for preliminary development only**. They have no confirmed-normal ground truth.",
        "- Models were fitted on training windows only. Validation was used for autoencoder validation loss and 95th-percentile threshold calibration; thresholds were frozen before test scoring.",
        "- No labels were generated. Anomaly rates below are not accuracy or detection metrics.",
        "- Exact zero flow is extremely common and near-zero flow is reported at <=0.05 L/min; this may cause the models to learn inactivity as the dominant baseline and flag activity patterns.",
        "- Results are exploratory. Human review and independently labeled events are needed before operational interpretation.",
        "",
        "## Dataset",
        "",
        f"- Input: `{summary['input_directory']}`",
        f"- Windows: train {summary['window_counts']['train']}, validation {summary['window_counts']['validation']}, test {summary['window_counts']['test']}",
        f"- Features per window: {summary['feature_count']} (60 minutes x flow and pressure)",
        f"- Zero/near-zero flow (<=0.05 L/min): {summary['zero_flow_profile']['all']['zero_or_near_zero_percent_le_0_05_lpm']:.2f}%",
        f"- Exact zero flow: {summary['zero_flow_profile']['all']['exact_zero_percent']:.2f}%",
        "",
        "## Models and anomaly rates",
        "",
        "| Model | Validation threshold (95th percentile) | Validation flagged | Test flagged |",
        "|---|---:|---:|---:|",
    ]
    for name, result in summary["models"].items():
        validation = result["validation"]
        test = result["test"]
        lines.append(
            f"| {name} | {result['threshold']:.8g} | "
            f"{validation['flagged_anomaly_count']}/{validation['window_count']} "
            f"({validation['flagged_anomaly_percent']:.2f}%) | "
            f"{test['flagged_anomaly_count']}/{test['window_count']} "
            f"({test['flagged_anomaly_percent']:.2f}%) |"
        )
    lines.extend([
        "",
        "Flag rates describe model outputs only; because independent labels are absent, they are not accuracy, precision, recall, F1, or confusion-matrix results.",
        "No winning model was selected from unlabeled anomaly rates.",
        "",
        "## Training and resources",
        "",
        "| Model | Fit seconds | CPU seconds | Sampled peak RSS (MiB) | Artifact size (bytes) |",
        "|---|---:|---:|---:|---:|",
    ])
    for name, result in summary["models"].items():
        benchmark = summary["performance"][name]
        resource = benchmark["training_resource_usage"]
        lines.append(
            f"| {name} | {benchmark['training_seconds']:.3f} | "
            f"{resource['process_cpu_seconds']:.3f} | "
            f"{resource['rss_peak_sampled_bytes'] / (1024 ** 2):.1f} | "
            f"{benchmark['model_file_size_bytes']} |"
        )
    lines.extend([
        "",
        "## Errors",
        "",
        "No training or evaluation errors." if not summary["errors"] else "\n".join(
            f"- {error}" for error in summary["errors"]
        ),
        "",
        "## Outputs",
        "",
    ])
    lines.extend(f"- `{name}`: `{location}`" for name, location in summary["output_files"].items())
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def train_models(input_dir: Path = DEFAULT_INPUT, output_dir: Path = DEFAULT_OUTPUT) -> dict:
    input_dir = Path(input_dir).resolve()
    output_dir = Path(output_dir).resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(
            f"Training output directory is not empty; refusing to overwrite: {output_dir}"
        )
    output_dir.mkdir(parents=True, exist_ok=True)

    partitions, feature_names, preprocessing_scaler, prep_report, zero_flow = (
        load_prepared_inputs(input_dir)
    )
    zero_flow_profile = {
        "all": {
            "minute_count": int(sum(p["minute_count"] for p in zero_flow.values())),
            "exact_zero_count": int(sum(p["exact_zero_count"] for p in zero_flow.values())),
            "exact_zero_percent": float(
                sum(p["exact_zero_count"] for p in zero_flow.values())
                / sum(p["minute_count"] for p in zero_flow.values()) * 100
            ),
            "zero_or_near_zero_count_le_0_05_lpm": int(
                sum(p["zero_or_near_zero_count_le_0_05_lpm"] for p in zero_flow.values())
            ),
            "zero_or_near_zero_percent_le_0_05_lpm": float(
                sum(p["zero_or_near_zero_count_le_0_05_lpm"] for p in zero_flow.values())
                / sum(p["minute_count"] for p in zero_flow.values()) * 100
            ),
        },
        "by_partition": zero_flow,
    }

    os.environ.setdefault("TF_DETERMINISTIC_OPS", "1")
    random.seed(SEED)
    np.random.seed(SEED)
    import tensorflow as tf
    tf.keras.utils.set_random_seed(SEED)

    x_train = partitions["train"]["X"]
    x_validation = partitions["validation"]["X"]
    x_test = partitions["test"]["X"]
    models = {}
    histories = {}
    training_resources = {}
    model_paths = {
        "Dense Autoencoder": output_dir / "dense_autoencoder.keras",
        "Isolation Forest": output_dir / "isolation_forest.joblib",
        "One-Class SVM": output_dir / "one_class_svm.joblib",
    }

    tf.keras.backend.clear_session()
    autoencoder = tf.keras.Sequential([
        tf.keras.layers.Input(shape=(FEATURE_COUNT,)),
        tf.keras.layers.Dense(64, activation="relu"),
        tf.keras.layers.Dense(16, activation="relu"),
        tf.keras.layers.Dense(64, activation="relu"),
        tf.keras.layers.Dense(FEATURE_COUNT),
    ], name="phase2_dense_autoencoder")
    autoencoder.compile(
        optimizer=tf.keras.optimizers.Adam(),
        loss="mean_squared_error",
    )
    history, training_resources["Dense Autoencoder"] = _measure(lambda: autoencoder.fit(
        x_train,
        x_train,
        validation_data=(x_validation, x_validation),
        epochs=EPOCHS,
        batch_size=BATCH_SIZE,
        shuffle=False,
        verbose=0,
    ))
    histories["Dense Autoencoder"] = {
        "loss": [float(value) for value in history.history["loss"]],
        "val_loss": [float(value) for value in history.history["val_loss"]],
    }
    models["Dense Autoencoder"] = autoencoder

    from sklearn.ensemble import IsolationForest
    from sklearn.svm import OneClassSVM

    isolation_forest = IsolationForest(
        n_estimators=300,
        contamination="auto",
        random_state=SEED,
        n_jobs=-1,
    )
    _, training_resources["Isolation Forest"] = _measure(
        lambda: isolation_forest.fit(x_train)
    )
    models["Isolation Forest"] = isolation_forest

    one_class_svm = OneClassSVM(kernel="rbf", nu=0.05, gamma="scale")
    _, training_resources["One-Class SVM"] = _measure(
        lambda: one_class_svm.fit(x_train)
    )
    models["One-Class SVM"] = one_class_svm

    training_seconds = {
        name: training_resources[name]["elapsed_seconds"] for name in models
    }
    scores = {name: {} for name in models}
    evaluation_resources = {name: {} for name in models}
    thresholds = {}
    for name, model in models.items():
        scores[name]["validation"], evaluation_resources[name]["validation"] = _measure(
            lambda model_name=name, fitted_model=model: _score_model(
                model_name, fitted_model, x_validation
            )
        )
        thresholds[name] = {
            "threshold": select_threshold(scores[name]["validation"]),
            "calibration_partition": "validation",
            "calibration_percentile": THRESHOLD_PERCENTILE,
            "quantile_method": THRESHOLD_METHOD,
            "comparison": "anomaly if score >= threshold",
        }

    test_scored_at = pd.Timestamp.now(tz="UTC").isoformat()
    for name, model in models.items():
        scores[name]["test"], evaluation_resources[name]["test"] = _measure(
            lambda model_name=name, fitted_model=model: _score_model(
                model_name, fitted_model, x_test
            )
        )

    configurations = {
        "baseline_assumption": (
            "Training windows are assumed normal for preliminary development only; "
            "they are unlabeled, not confirmed normal ground truth."
        ),
        "training_partition_only": True,
        "random_seed": SEED,
        "input_feature_count": FEATURE_COUNT,
        "feature_order": feature_names,
        "inputs_already_scaled": True,
        "scaler_applied_again": False,
        "validation_threshold_policy": (
            "Per-model 95th percentile of validation anomaly scores using the higher "
            "quantile method; threshold frozen before test scoring."
        ),
        "models": {
            "Dense Autoencoder": {
                "architecture": [FEATURE_COUNT, 64, 16, 64, FEATURE_COUNT],
                "optimizer": "Adam",
                "loss": "mean_squared_error",
                "epochs": EPOCHS,
                "epochs_completed": len(histories["Dense Autoencoder"]["loss"]),
                "batch_size": BATCH_SIZE,
                "shuffle": False,
                "training_rows": len(x_train),
                "threshold": thresholds["Dense Autoencoder"],
            },
            "Isolation Forest": {
                "n_estimators": 300,
                "contamination": "auto",
                "random_state": SEED,
                "n_jobs": -1,
                "training_rows": len(x_train),
                "threshold": thresholds["Isolation Forest"],
            },
            "One-Class SVM": {
                "kernel": "rbf",
                "nu": 0.05,
                "gamma": "scale",
                "training_rows": len(x_train),
                "threshold": thresholds["One-Class SVM"],
            },
        },
    }

    for name, path in model_paths.items():
        if name == "Dense Autoencoder":
            models[name].save(path)
        else:
            joblib.dump(models[name], path)

    output_files = {
        "dense_autoencoder_model": str(model_paths["Dense Autoencoder"]),
        "isolation_forest_model": str(model_paths["Isolation Forest"]),
        "one_class_svm_model": str(model_paths["One-Class SVM"]),
        "model_configurations": str(output_dir / "model_configurations.json"),
        "thresholds": str(output_dir / "anomaly_thresholds.json"),
        "training_history": str(output_dir / "training_history.json"),
        "validation_predictions": str(output_dir / "validation_predictions.csv"),
        "test_predictions": str(output_dir / "test_predictions.csv"),
        "score_distribution_summary": str(output_dir / "anomaly_score_distributions.csv"),
        "score_distribution_plot": str(output_dir / "anomaly_score_distributions.png"),
        "autoencoder_loss_plot": str(output_dir / "autoencoder_loss.png"),
        "performance_benchmarks": str(output_dir / "performance_benchmarks.json"),
        "training_summary": str(output_dir / "training_summary.json"),
        "human_readable_report": str(output_dir / "training_report.md"),
    }
    _save_json(Path(output_files["model_configurations"]), configurations)
    _save_json(Path(output_files["thresholds"]), {
        "method": "Validation score 95th percentile using NumPy's higher quantile method.",
        "test_partition_used_for_calibration": False,
        "thresholds": thresholds,
    })
    _save_json(Path(output_files["training_history"]), {
        "Dense Autoencoder": {
            "epochs_completed": len(histories["Dense Autoencoder"]["loss"]),
            **histories["Dense Autoencoder"],
        },
        "other_models": "Isolation Forest and One-Class SVM do not expose epoch loss histories.",
    })

    predictions = {"validation": [], "test": []}
    model_results = {}
    score_distribution_rows = []
    performance = {}
    for name, model in models.items():
        threshold = thresholds[name]["threshold"]
        model_results[name] = {"threshold": threshold}
        performance[name] = {
            "training_seconds": training_seconds[name],
            "training_resource_usage": training_resources[name],
            "validation_scoring_resource_usage": evaluation_resources[name]["validation"],
            "test_scoring_resource_usage": evaluation_resources[name]["test"],
            "single_window_inference_latency": _latency_benchmark(name, model, x_test),
            "model_file_size_bytes": model_paths[name].stat().st_size,
        }
        for partition_name in ("validation", "test"):
            partition_scores = scores[name][partition_name]
            summary = summarize_scores(partition_scores, threshold)
            model_results[name][partition_name] = summary
            predictions[partition_name].append(make_prediction_frame(
                partition_name,
                name,
                partitions[partition_name],
                partition_scores,
                threshold,
            ))
            quantiles = np.percentile(partition_scores, [0, 25, 50, 75, 90, 95, 99, 100])
            score_distribution_rows.append({
                "model": name,
                "partition": partition_name,
                "window_count": int(len(partition_scores)),
                "min": float(quantiles[0]),
                "q25": float(quantiles[1]),
                "median": float(quantiles[2]),
                "q75": float(quantiles[3]),
                "q90": float(quantiles[4]),
                "q95": float(quantiles[5]),
                "q99": float(quantiles[6]),
                "max": float(quantiles[7]),
                "validation_threshold": float(threshold),
                "flagged_anomaly_count": summary["flagged_anomaly_count"],
                "flagged_anomaly_percent": summary["flagged_anomaly_percent"],
            })

    pd.concat(predictions["validation"], ignore_index=True).to_csv(
        output_files["validation_predictions"], index=False
    )
    pd.concat(predictions["test"], ignore_index=True).to_csv(
        output_files["test_predictions"], index=False
    )
    pd.DataFrame(score_distribution_rows).to_csv(
        output_files["score_distribution_summary"], index=False
    )
    _save_loss_plot(histories["Dense Autoencoder"], Path(output_files["autoencoder_loss_plot"]))
    _save_score_plot(scores, thresholds, Path(output_files["score_distribution_plot"]))
    _save_json(Path(output_files["performance_benchmarks"]), {
        "resource_measurement": (
            "RSS peak sampled every 0.1s during each operation; CPU seconds from "
            "process user+system time. Per-window latency uses 50 synchronous calls "
            "after one warm-up call."
        ),
        "system": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "tensorflow": tf.__version__,
            "scikit_learn": sklearn.__version__,
            "logical_cpu_count": psutil.cpu_count(logical=True),
            "available_memory_bytes_at_report": int(psutil.virtual_memory().available),
        },
        "models": performance,
    })

    summary = {
        "status": "completed",
        "training_completed_at_utc": test_scored_at,
        "input_directory": str(input_dir),
        "preprocessing_report": str(input_dir / "preprocessing_report.json"),
        "window_counts": {name: int(len(partitions[name]["X"])) for name in partitions},
        "feature_count": FEATURE_COUNT,
        "feature_order": feature_names,
        "inputs_already_scaled": True,
        "scaler_applied_again": False,
        "assumed_normal_baseline": (
            "Training period assumed normal for preliminary model development only; "
            "unlabeled and not confirmed ground truth."
        ),
        "zero_flow_profile": zero_flow_profile,
        "threshold_policy": configurations["validation_threshold_policy"],
        "test_scored_after_thresholds_frozen": True,
        "models": model_results,
        "performance": performance,
        "errors": [],
        "limitations": [
            "There are no independent ground-truth labels; anomaly rates are not accuracy or detection metrics.",
            "Training windows use an assumed-normal baseline that has not been independently confirmed.",
            "About 97.9% of minute records are zero or near-zero flow (<=0.05 L/min), which can dominate the learned baseline and affect anomaly scores.",
            "Pressure is missing in 76 minute aggregates and was not imputed because its runs exceeded the configured short-gap limit; affected candidate windows were excluded.",
            "Nine collection gaps longer than 60 seconds split the source into separate segments; test candidates crossing gaps were excluded.",
            "Thresholds are preliminary validation-distribution cutoffs, not validated leak decision boundaries.",
            "The existing preprocessing scaler is retained as an input artifact; scaled arrays were used directly without a second transform.",
        ],
        "output_files": output_files,
    }
    _save_json(Path(output_files["training_summary"]), summary)
    _write_human_report(Path(output_files["human_readable_report"]), summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    summary = train_models(args.input_dir, args.output_dir)
    print(json.dumps({
        "status": summary["status"],
        "window_counts": summary["window_counts"],
        "models": {
            name: {
                "threshold": values["threshold"],
                "validation_flagged": values["validation"]["flagged_anomaly_count"],
                "validation_flagged_percent": values["validation"]["flagged_anomaly_percent"],
                "test_flagged": values["test"]["flagged_anomaly_count"],
                "test_flagged_percent": values["test"]["flagged_anomaly_percent"],
                "training_seconds": summary["performance"][name]["training_seconds"],
                "model_file_size_bytes": summary["performance"][name]["model_file_size_bytes"],
            }
            for name, values in summary["models"].items()
        },
        "output_files": summary["output_files"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
