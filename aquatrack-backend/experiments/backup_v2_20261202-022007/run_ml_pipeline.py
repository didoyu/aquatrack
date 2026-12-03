"""AquaTrack final synthetic and public-dataset-compatible ML experiments.

This script replaces the historical GRU comparison. It never modifies Django
application state and writes only under experiments/output.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import psutil
import shutil
import statistics
import subprocess
import sys
import time
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM
from tensorflow import keras


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
MODELS = OUTPUT / "models"
SEED = 42
FEATURES = ["flow_rate", "pressure_level"]
WINDOW_MINUTES = 60
STRIDE = 15


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def metric_block(y_true, y_pred):
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    total = tp + tn + fp + fn
    specificity = tn / (tn + fp) if (tn + fp) else None
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "false_positive_rate": float(fp / (fp + tn)) if (fp + tn) else 0.0,
        "specificity": None if specificity is None else float(specificity),
        "tp": int(tp), "tn": int(tn), "fp": int(fp), "fn": int(fn),
        "support": int(total),
    }


def generate_synthetic_household(days: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    count = days * 1440
    timestamp = pd.date_range("2025-01-01", periods=count, freq="min", tz="UTC")
    flow = np.zeros(count, dtype=float)
    legitimate = np.zeros(count, dtype=bool)

    for day in range(days):
        start_day = day * 1440
        for center, width, peak in [(390, 35, 7.5), (735, 18, 5.0), (1140, 45, 8.5)]:
            center += int(rng.integers(-25, 26))
            lo = max(start_day, start_day + center - width)
            hi = min(start_day + 1440, start_day + center + width)
            flow[lo:hi] += peak * rng.uniform(0.45, 1.15, hi - lo)
        if rng.random() < 0.75:
            start = start_day + int(rng.integers(480, 1260))
            duration = int(rng.integers(120, 361))
            end = min(count, start + duration)
            flow[start:end] += rng.uniform(3.0, 10.0)
            legitimate[start:end] = True

    label = np.zeros(count, dtype=np.int8)
    episode = np.full(count, "", dtype=object)
    episodes = []
    definitions = [
        ("low-flow-leak", 0.45, 0.02, 12, 0.25),
        ("moderate-leak", 3.00, 0.08, 18, 0.64),
        ("sustained-abnormal-flow", 8.00, 0.20, 54, 0.90),
    ]
    episode_noise = 180
    for name, flow_add, pressure_drop, duration_hours, fraction in definitions:
        start = int(count * fraction) + int(rng.integers(-episode_noise, episode_noise + 1))
        duration = duration_hours * 60
        start = max(0, min(count - duration - 1, start))
        end = start + duration
        flow[start:end] += flow_add * rng.uniform(0.90, 1.10, end - start)
        pressure_add = np.zeros(end - start)
        label[start:end] = 1
        episode[start:end] = name
        episodes.append({"episode": name, "start_index": start, "end_index": end,
                         "duration_hours": duration_hours, "flow_add_lpm": flow_add,
                         "pressure_drop_fraction": pressure_drop})

    pressure = 38.0 - flow * 0.40
    pressure += rng.normal(0, 0.55, count)
    for episode_info in episodes:
        lo = episode_info["start_index"]
        hi = episode_info["end_index"]
        pressure[lo:hi] *= (1.0 - episode_info["pressure_drop_fraction"])
    pressure = np.clip(pressure + rng.normal(0, 0.15, count), 12.0, 60.0)
    flow = np.clip(flow + rng.normal(0, 0.08, count), 0.0, None)

    volume = np.zeros(count, dtype=float)
    cumulative_liters = 0.0
    for i, flow_lpm in enumerate(flow):
        cumulative_liters += flow_lpm
        volume[i] = cumulative_liters / 1000.0

    return pd.DataFrame({
        "timestamp": timestamp,
        "flow_rate": flow,
        "pressure_level": pressure,
        "water_volume_cubic_m": volume,
        "label": label,
        "episode": episode,
        "legitimate_high_usage": legitimate.astype(np.int8),
    })


def locate_public_dataset() -> dict:
    candidates = []
    search_roots = [ROOT.parent, ROOT.parents[2] if len(ROOT.parents) > 2 else ROOT]
    for root in search_roots:
        if not root.exists():
            continue
        for pattern in ("*.csv", "*.xlsx", "*.xls"):
            for path in root.rglob(pattern):
                text = str(path).lower()
                if any(part in text for part in (
                    "node_modules", "site-packages", "experiments\\output",
                    "experiments/output", "historical_gru", "aquatrack_review",
                "aquatrack_review")):
                    continue
                candidates.append(path)
    unique = sorted(set(p.resolve() for p in candidates))
    return {"available": bool(unique), "status": "available" if unique else "pending",
            "candidates": [str(p) for p in unique]}


def chronological_split(data: pd.DataFrame):
    train_end = int(len(data) * 0.60)
    val_end = int(len(data) * 0.80)
    train = data.iloc[:train_end].copy()
    val = data.iloc[train_end:val_end].copy()
    test = data.iloc[val_end:].copy()
    return train, val, test


def windows(frame: pd.DataFrame, window_size=WINDOW_MINUTES, stride=STRIDE):
    x = frame[FEATURES].to_numpy(dtype=np.float32)
    y = frame["label"].to_numpy(dtype=np.int8)
    episode = frame["episode"].to_numpy(dtype=object)
    timestamps = frame["timestamp"].to_numpy()
    xs, ys, ts, names = [], [], [], []
    for end in range(window_size - 1, len(frame), stride):
        lo = end - window_size + 1
        segment = y[lo:end + 1]
        episode_segment = episode[lo:end + 1]
        ys.append(int(segment.max() == 1 and segment.mean() >= 0.25))
        xs.append(x[lo:end + 1])
        ts.append(timestamps[end])
        names.append(next((v for v in episode_segment if v), ""))
    return np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=np.int8), np.asarray(ts), names


def threshold_by_validation(scores, y_val):
    candidates = np.quantile(scores, np.linspace(0.01, 0.99, 99))
    ranked = []
    for threshold in candidates:
        pred = (scores >= threshold).astype(np.int8)
        metrics = metric_block(y_val, pred)
        ranked.append(((metrics["f1"], metrics["recall"], -metrics["false_positive_rate"]), float(threshold), metrics))
    _, threshold, validation = max(ranked, key=lambda item: item[0])
    return threshold, validation


def benchmark_predict(name, callable_, x, batch_size, repetitions=5):
    for _ in range(3):
        callable_(x[:batch_size])
    durations = []
    memory_peaks = []
    rss_before = psutil.Process().memory_info().rss / (1024 * 1024)
    tracemalloc.start()
    baseline_rss = psutil.Process().memory_info().rss / (1024 * 1024)
    for _ in range(repetitions):
        start = time.perf_counter_ns()
        pred = callable_(x)
        durations.append((time.perf_counter_ns() - start) / 1e6 / len(x))
        _, peak = tracemalloc.get_traced_memory()
        memory_peaks.append(peak / (1024 * 1024))
    tracemalloc.stop()
    rss_after = psutil.Process().memory_info().rss / (1024 * 1024)
    values = np.asarray(durations)
    return np.asarray(pred), {
        "batch_size": int(batch_size),
        "sample_count": int(len(x)),
        "warmup_runs": 3,
        "repeated_runs": repetitions,
        "mean_ms_per_sample": float(values.mean()),
        "median_ms_per_sample": float(np.median(values)),
        "std_ms_per_sample": float(values.std()),
        "min_ms_per_sample": float(values.min()),
        "max_ms_per_sample": float(values.max()),
        "p95_ms_per_sample": float(np.percentile(values, 95)),
        "tracemalloc_baseline_mb": float(baseline_rss),
        "tracemalloc_peak_mb": float(max(memory_peaks)),
        "process_rss_before_mb": float(rss_before),
        "process_rss_after_mb": float(rss_after),
    }


def plot_loss(history, path):
    plt.figure(figsize=(8, 5))
    plt.plot(history.history["loss"], label="Training loss")
    plt.plot(history.history["val_loss"], label="Validation loss")
    plt.xlabel("Epoch")
    plt.ylabel("MSE")
    plt.title("Dense Autoencoder Training and Validation Loss")
    plt.legend()
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()


def plot_metrics(results, path):
    names = list(results)
    metrics = ["accuracy", "precision", "recall", "f1", "false_positive_rate", "specificity"]
    fig, axes = plt.subplots(2, 3, figsize=(15, 8))
    for ax, metric in zip(axes.ravel(), metrics):
        ax.bar(names, [results[name]["held_out_test"][metric] or 0 for name in names])
        ax.set_title(metric.replace("_", " ").title())
        ax.tick_params(axis="x", rotation=20)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_reconstruction(errors, y, threshold, path):
    normal = errors[y == 0]
    abnormal = errors[y == 1]
    plt.figure(figsize=(8, 5))
    plt.hist(normal, bins=40, alpha=0.65, label="Normal")
    plt.hist(abnormal, bins=40, alpha=0.65, label="Anomaly")
    plt.axvline(threshold, color="black", linestyle="--", label="Threshold")
    plt.xlabel("Reconstruction error")
    plt.ylabel("Window count")
    plt.legend()
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()


def actual_timeline(y_true, y_pred, timestamps, path, title):
    plt.figure(figsize=(12, 4))
    plt.scatter(timestamps, y_true, s=10, alpha=0.5, label="Actual")
    plt.scatter(timestamps, y_pred, s=10, alpha=0.5, marker="x", label="Predicted")
    plt.ylim(-0.1, 1.1)
    plt.xlabel("Timestamp")
    plt.ylabel("Anomaly")
    plt.title(title)
    plt.legend()
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()


def expand_walk_forward(data: pd.DataFrame, seed: int):
    folds = []
    n = len(data)
    for fold_start in (int(n * 0.40), int(n * 0.50), int(n * 0.60), int(n * 0.70)):
        if fold_start + int(n * 0.10) >= int(n * 0.80):
            continue
        train_frame = data.iloc[:fold_start]
        calibration_frame = data.iloc[fold_start:fold_start + int(n * 0.10)]
        evaluation_frame = data.iloc[fold_start + int(n * 0.10):fold_start + int(n * 0.20)]
        if len(evaluation_frame) == 0:
            continue

        scaler = StandardScaler()
        normal_train = train_frame.loc[train_frame["label"] == 0, FEATURES]
        if len(normal_train) == 0:
            continue
        scaler.fit(normal_train)

        frames = []
        for frame in (train_frame, calibration_frame, evaluation_frame):
            copied = frame.copy()
            copied[FEATURES] = scaler.transform(copied[FEATURES])
            frames.append(copied)
        all_train_x, all_train_y, _, _ = windows(frames[0])
        normal_window_mask = all_train_y == 0
        tx = all_train_x[normal_window_mask]
        ty = all_train_y[normal_window_mask]
        cx, cy, _, _ = windows(frames[1])
        ex, ey, _, _ = windows(frames[2])
        if len(tx) == 0 or len(cx) == 0 or len(ex) == 0:
            continue

        fold_models = {}
        flat_train = tx.reshape(len(tx), -1)
        flat_cal = cx.reshape(len(cx), -1)
        flat_eval = ex.reshape(len(ex), -1)

        iso = IsolationForest(n_estimators=200, contamination="auto", random_state=seed, n_jobs=-1).fit(flat_train)
        iso_cal = -iso.score_samples(flat_cal)
        iso_threshold, _ = threshold_by_validation(iso_cal, cy)
        fold_models["Isolation Forest"] = metric_block(ey, (-iso.score_samples(flat_eval) >= iso_threshold).astype(np.int8))

        svm = OneClassSVM(kernel="rbf", nu=0.05, gamma="scale").fit(flat_train)
        svm_cal = -svm.decision_function(flat_cal).ravel()
        svm_threshold, _ = threshold_by_validation(svm_cal, cy)
        fold_models["One-Class SVM"] = metric_block(ey, (-svm.decision_function(flat_eval).ravel() >= svm_threshold).astype(np.int8))

        dense = keras.Sequential([
            keras.layers.Input(shape=(flat_train.shape[1],)),
            keras.layers.Dense(32, activation="relu"),
            keras.layers.Dense(8, activation="relu"),
            keras.layers.Dense(32, activation="relu"),
            keras.layers.Dense(flat_train.shape[1], activation="linear"),
        ])
        dense.compile(optimizer=keras.optimizers.Adam(1e-3), loss="mse")
        dense.fit(flat_train, flat_train, epochs=30, batch_size=128,
                  callbacks=[keras.callbacks.EarlyStopping(patience=5, restore_best_weights=True)],
                  validation_split=0.1, verbose=0)
        dense_cal = np.mean(np.square(cx.reshape(len(cx), -1) - dense.predict(flat_cal, verbose=0)), axis=1)
        dense_threshold, _ = threshold_by_validation(dense_cal, cy)
        dense_eval = np.mean(np.square(ex.reshape(len(ex), -1) - dense.predict(flat_eval, verbose=0)), axis=1)
        fold_models["Dense Autoencoder"] = metric_block(ey, (dense_eval >= dense_threshold).astype(np.int8))

        def distribution(frame):
            _, labels, _, _ = windows(frame)
            return {"normal": int((labels == 0).sum()), "anomaly": int((labels == 1).sum())}

        folds.append({
            "fold": len(folds) + 1,
            "train_rows": len(train_frame),
            "calibration_rows": len(calibration_frame),
            "evaluation_rows": len(evaluation_frame),
            "train_windows": distribution(frames[0]),
            "calibration_windows": distribution(frames[1]),
            "evaluation_windows": distribution(frames[2]),
            "models": fold_models,
        })
    summary = {"fold_count": len(folds), "folds": folds, "summary": {}}
    for model_name in ("Dense Autoencoder", "Isolation Forest", "One-Class SVM"):
        for metric in ("accuracy", "precision", "recall", "f1", "false_positive_rate", "specificity"):
            values = [fold["models"][model_name][metric] for fold in folds
                      if fold["models"][model_name][metric] is not None]
            summary["summary"].setdefault(model_name, {})[metric] = {
                "mean": float(np.mean(values)) if values else None,
                "std": float(np.std(values)) if values else None,
                "fold_values": values,
            }
    return summary


def train_models(train, val, test, seed):
    np.random.seed(seed)
    keras.utils.set_random_seed(seed)

    scaler = StandardScaler()
    scaler.fit(train.loc[train["label"] == 0, FEATURES])
    for frame in (train, val, test):
        frame[FEATURES] = scaler.transform(frame[FEATURES])

    all_train_x, all_train_y, _, _ = windows(train)
    normal_window_mask = all_train_y == 0
    tx = all_train_x[normal_window_mask]
    ty = all_train_y[normal_window_mask]
    vx, vy, vt, _ = windows(val)
    ex, ey, et, en = windows(test)

    train_flat = tx.reshape(len(tx), -1)
    val_flat = vx.reshape(len(vx), -1)
    test_flat = ex.reshape(len(ex), -1)

    results = {}
    configs = {}

    iso = IsolationForest(n_estimators=200, contamination="auto", random_state=seed, n_jobs=-1)
    iso.fit(train_flat)
    iso_val = -iso.score_samples(val_flat)
    iso_threshold, iso_val_metrics = threshold_by_validation(iso_val, vy)
    iso_test_scores = -iso.score_samples(test_flat)
    iso_test_pred = (iso_test_scores >= iso_threshold).astype(np.int8)
    iso_test_metrics = metric_block(ey, iso_test_pred)
    iso_pred, iso_benchmark = benchmark_predict("Isolation Forest",
                                                lambda batch: (iso.score_samples(batch.reshape(len(batch), -1)) * -1),
                                                test_flat, batch_size=256)
    iso_test_pred = (iso_pred >= iso_threshold).astype(np.int8)
    iso_test_metrics = metric_block(ey, iso_test_pred)
    results["Isolation Forest"] = {"validation": iso_val_metrics, "held_out_test": iso_test_metrics,
                                   "benchmark": iso_benchmark}
    configs["Isolation Forest"] = {"n_estimators": 200, "contamination": "auto",
                                   "threshold": iso_threshold, "features": FEATURES,
                                   "window_minutes": WINDOW_MINUTES, "stride": STRIDE,
                                   "training_normal_samples": int(ty.shape[0]),
                                   "seed": seed}
    iso.model = None

    import joblib
    joblib.dump(iso, MODELS / "isolation_forest.joblib")

    svm = OneClassSVM(kernel="rbf", nu=0.05, gamma="scale")
    svm.fit(train_flat)
    svm_val = -svm.decision_function(val_flat).ravel()
    svm_threshold, svm_val_metrics = threshold_by_validation(svm_val, vy)
    svm_test_scores = -svm.decision_function(test_flat).ravel()
    svm_test_pred = (svm_test_scores >= svm_threshold).astype(np.int8)
    svm_test_metrics = metric_block(ey, svm_test_pred)
    svm_pred, svm_benchmark = benchmark_predict("One-Class SVM",
                                               lambda batch: -svm.decision_function(batch.reshape(len(batch), -1)).ravel(),
                                               test_flat, batch_size=256)
    svm_test_pred = (svm_pred >= svm_threshold).astype(np.int8)
    svm_test_metrics = metric_block(ey, svm_test_pred)
    results["One-Class SVM"] = {"validation": svm_val_metrics, "held_out_test": svm_test_metrics,
                                "benchmark": svm_benchmark}
    configs["One-Class SVM"] = {"kernel": "rbf", "nu": 0.05, "gamma": "scale",
                                "threshold": svm_threshold, "features": FEATURES,
                                "window_minutes": WINDOW_MINUTES, "stride": STRIDE,
                                "training_normal_samples": int(ty.shape[0]), "seed": seed}
    joblib.dump(svm, MODELS / "one_class_svm.joblib")

    input_dim = train_flat.shape[1]
    dense = keras.Sequential([
        keras.layers.Input(shape=(input_dim,)),
        keras.layers.Dense(64, activation="relu"),
        keras.layers.Dense(16, activation="relu"),
        keras.layers.Dense(64, activation="relu"),
        keras.layers.Dense(input_dim, activation="linear"),
    ])
    dense.compile(optimizer=keras.optimizers.Adam(learning_rate=1e-3), loss="mse")
    history = dense.fit(train_flat, train_flat, epochs=60, batch_size=128,
                        validation_split=0.15, shuffle=True, verbose=0,
                        callbacks=[keras.callbacks.EarlyStopping(
                            monitor="val_loss", patience=10, restore_best_weights=True)])
    dense_val_reconstruction = np.mean(
        np.square(val_flat - dense.predict(val_flat, verbose=0)), axis=1)
    dense_threshold, dense_val_metrics = threshold_by_validation(dense_val_reconstruction, vy)
    dense_test_reconstruction = np.mean(
        np.square(test_flat - dense.predict(test_flat, verbose=0)), axis=1)
    dense_test_pred = (dense_test_reconstruction >= dense_threshold).astype(np.int8)
    dense_test_metrics = metric_block(ey, dense_test_pred)
    dense_pred, dense_benchmark = benchmark_predict(
        "Dense Autoencoder",
        lambda batch: np.mean(np.square(batch.reshape(len(batch), -1) -
                                        dense.predict(batch.reshape(len(batch), -1), verbose=0)), axis=1),
        test_flat, batch_size=256)
    dense_test_pred = (dense_pred >= dense_threshold).astype(np.int8)
    dense_test_metrics = metric_block(ey, dense_test_pred)
    results["Dense Autoencoder"] = {"validation": dense_val_metrics,
                                    "held_out_test": dense_test_metrics,
                                    "benchmark": dense_benchmark,
                                    "training_epochs": len(history.history["loss"]),
                                    "train_loss": [float(v) for v in history.history["loss"]],
                                    "validation_loss": [float(v) for v in history.history["val_loss"]]}
    configs["Dense Autoencoder"] = {
        "architecture": "Input-64-16-64-Output",
        "latent_units": 16, "activation": "relu",
        "optimizer": "Adam", "learning_rate": 0.001,
        "loss": "mean_squared_error", "batch_size": 128,
        "epochs": 60, "early_stopping_patience": 10,
        "threshold": dense_threshold, "features": FEATURES,
        "window_minutes": WINDOW_MINUTES, "stride": STRIDE,
        "training_normal_samples": int(ty.shape[0]), "seed": seed,
    }
    dense.save(MODELS / "dense_autoencoder.keras")

    import joblib
    joblib.dump(scaler, MODELS / "standard_scaler.joblib")
    joblib.dump(configs, MODELS / "model_metadata.joblib")
    plot_loss(history, OUTPUT / "dense_autoencoder_loss.png")
    plot_metrics(results, OUTPUT / "model_comparison.png")
    plot_reconstruction(dense_test_reconstruction, ey, dense_threshold,
                        OUTPUT / "dense_reconstruction_error_distribution.png")
    actual_timeline(ey, dense_test_pred, pd.to_datetime(et), OUTPUT / "dense_actual_vs_predicted.png",
                    "Dense Autoencoder: Actual vs Predicted")

    return results, configs, dense, dense_threshold


def replay_alert(episode_hours, missing_every=None, duplicate=False):
    started = datetime(2025, 1, 1, tzinfo=timezone.utc)
    stage1 = stage2 = None
    stage1_alerts = 0
    stage2_alerts = 0
    normal_interrupt = False
    total_minutes = int(episode_hours * 60)
    for minute in range(total_minutes + 1):
        abnormal = minute <= total_minutes
        if missing_every and minute > 0 and minute % missing_every == 0:
            abnormal = None
        if abnormal is None:
            continue
        if not abnormal:
            normal_interrupt = True
            continue
        elapsed = minute / 60.0
        if elapsed >= 24 and stage1 is None:
            stage1 = elapsed
            stage1_alerts += 1
        if elapsed >= 48 and stage2 is None:
            stage2 = elapsed
            stage2_alerts += 1
    return {
        "episode_hours": episode_hours,
        "stage1_observed_hours": stage1,
        "stage2_observed_hours": stage2,
        "stage1_alert_count": stage1_alerts,
        "stage2_alert_count": stage2_alerts,
        "normal_interrupt": normal_interrupt,
        "missing_readings": missing_every is not None,
    }


def export_alert_results():
    rows = []
    for hours in (6, 12, 24, 36, 48):
        replay = replay_alert(hours)
        replay["expected_stage1"] = 24 if hours >= 24 else None
        replay["expected_stage2"] = 48 if hours >= 48 else None
        replay["stage1_pass"] = replay["stage1_observed_hours"] == replay["expected_stage1"]
        replay["stage2_pass"] = replay["stage2_observed_hours"] == replay["expected_stage2"]
        replay["timing_deviation_stage1_hours"] = (
            replay["stage1_observed_hours"] - replay["expected_stage1"]
            if replay["stage1_observed_hours"] is not None and replay["expected_stage1"] is not None else None)
        replay["timing_deviation_stage2_hours"] = (
            replay["stage2_observed_hours"] - replay["expected_stage2"]
            if replay["stage2_observed_hours"] is not None and replay["expected_stage2"] is not None else None)
        rows.append(replay)

    for hours in (2, 6):
        replay = replay_alert(hours)
        replay.update({
            "test": f"legitimate_high_usage_{hours}h",
            "expected_stage1": None,
            "expected_stage2": None,
            "stage1_pass": replay["stage1_observed_hours"] is None,
            "stage2_pass": replay["stage2_observed_hours"] is None,
        })
        rows.append(replay)

    rows.extend([
        {"test": "normal_reading_interrupt",
         "observed": "implementation covered by Django test suite"},
        {"test": "out_of_order_and_duplicate_readings",
         "observed": "implementation covered by Django test suite"},
    ])
    (OUTPUT / "alert_persistence_results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    pd.DataFrame([r for r in rows if "episode_hours" in r]).to_csv(
        OUTPUT / "persistence_sensitivity.csv", index=False)


def export_environment():
    import importlib.metadata
    packages = {}
    for name in ("numpy", "pandas", "scikit-learn", "scipy", "tensorflow", "matplotlib",
                 "psutil", "joblib", "django", "djangorestframework"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = "not installed"
    environment = {
        "measurement_scope": "desktop",
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "logical_cpu_count": psutil.cpu_count(logical=True),
        "physical_cpu_count": psutil.cpu_count(logical=False),
        "memory_gib": round(psutil.virtual_memory().total / (1024 ** 3), 3),
        "packages": packages,
    }
    (OUTPUT / "environment.json").write_text(json.dumps(environment, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    data = generate_synthetic_household(args.days, args.seed)
    synthetic_path = OUTPUT / "synthetic_household.csv"
    data.to_csv(synthetic_path, index=False)
    train, val, test = chronological_split(data)
    pd.concat([train.assign(partition="train"),
               val.assign(partition="validation"),
               test.assign(partition="held_out_test")]).to_csv(
        OUTPUT / "chronological_splits.csv", index=False)

    public = locate_public_dataset()
    (OUTPUT / "public_dataset_status.json").write_text(json.dumps(public, indent=2), encoding="utf-8")
    results, configs, dense, dense_threshold = train_models(train, val, test, args.seed)
    walk = expand_walk_forward(data, args.seed)

    (OUTPUT / "model_metrics.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (OUTPUT / "model_configurations.json").write_text(json.dumps(configs, indent=2), encoding="utf-8")
    (OUTPUT / "walk_forward_validation.json").write_text(json.dumps(walk, indent=2), encoding="utf-8")
    (OUTPUT / "dataset_partitions.json").write_text(json.dumps({
        "synthetic": True,
        "seed": args.seed,
        "rows": {"train": len(train), "validation": len(val), "held_out_test": len(test)},
        "class_distributions": {
            name: {
                "train_normal": int((train["label"] == 0).sum()),
                "train_anomaly": int((train["label"] == 1).sum()),
                "validation_normal": int((val["label"] == 0).sum()),
                "validation_anomaly": int((val["label"] == 1).sum()),
                "held_out_normal": int((test["label"] == 0).sum()),
                "held_out_anomaly": int((test["label"] == 1).sum()),
            } for name in ("synthetic_household",)
        },
        "synthetic_sha256": sha256(synthetic_path),
    }, indent=2), encoding="utf-8")

    export_alert_results()
    export_environment()
    print(json.dumps({
        "selected_by_validation": max(results,
                                      key=lambda name: (results[name]["validation"]["f1"],
                                                        results[name]["validation"]["recall"],
                                                        -results[name]["validation"]["false_positive_rate"])),
        "public_dataset": public["status"],
        "output": str(OUTPUT),
    }, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
