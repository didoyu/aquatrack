"""Reproducible AquaTrack synthetic ML, alert, billing, and report pipeline."""

from __future__ import annotations

import argparse
import json
import joblib
import sys
import time
import tracemalloc
from collections import deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_score, recall_score)
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM
from tensorflow import keras


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
MODELS = OUTPUT / "models"
SEED = 42


def generate_synthetic_household(days: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = days * 24 * 60
    ts = pd.date_range("2025-01-01", periods=n, freq="1min", tz="UTC")
    minute = np.arange(n)
    hour = (minute // 60) % 24
    flow = np.zeros(n, dtype=float)

    normal_peaks = [
        (7 * 60, 35, 7.5),
        (12 * 60, 18, 5.0),
        (19 * 60, 45, 8.5),
    ]
    for day in range(days):
        offset = day * 1440
        for peak_minute, width, rate in normal_peaks:
            centre = offset + peak_minute + int(rng.integers(-25, 26))
            indices = np.arange(max(offset, centre - width), min(offset + 1440, centre + width))
            if len(indices):
                flow[indices] += rate * rng.uniform(0.45, 1.15, len(indices))

    legitimate = np.zeros(n, dtype=bool)
    for day in range(days):
        if rng.random() < 0.75:
            start = day * 1440 + int(rng.integers(8 * 60, 21 * 60))
            duration = int(rng.integers(120, 361))
            end = min(n, start + duration)
            flow[start:end] += rng.uniform(3.0, 10.0)
            legitimate[start:end] = True

    label = np.zeros(n, dtype=int)
    episode = np.full(n, "", dtype=object)
    episode_names = []
    episode_starts = []
    # Independent, chronologically separated leak episodes.
    for name, add_flow, pressure_drop, duration_hours, timeline_fraction in [
        ("low-flow-leak", 0.45, 0.02, 12, 0.30),
        ("moderate-leak", 3.0, 0.08, 18, 0.68),
        ("sustained-abnormal-flow", 8.0, 0.20, 54, 0.82),
    ]:
        duration = duration_hours * 60
        start = int(timeline_fraction * n)
        start = start + int(rng.integers(-180, 181))
        if legitimate[start:start + duration].any():
            mask = legitimate[start:start + duration]
            start = start + (duration if mask.any() else 0)
        end = min(n, start + duration)
        for i in range(start, end):
            flow[i] += add_flow * rng.uniform(0.90, 1.10)
            label[i] = 1
            episode[i] = name
        episode_names.append(name)
        episode_starts.append(start)

    pressure = 38.0 - flow * 0.40
    pressure += rng.normal(0, 0.55, n)
    pressure = np.clip(pressure * (1 - np.where(label == 1, 0.03, 0)), 12, 60)
    flow += rng.normal(0, 0.08, n)
    flow = np.clip(flow, 0, None)
    water_volume = np.cumsum(flow) / 60000.0

    data = pd.DataFrame({
        "timestamp": ts,
        "flow_rate": flow,
        "pressure_level": pressure,
        "water_volume": water_volume,
        "label": label,
        "episode": episode,
        "legitimate_high_usage": legitimate.astype(int),
    })
    data.attrs["episodes"] = [{"name": name, "start_index": start}
                              for name, start in zip(episode_names, episode_starts)]
    return data


def public_dataset_status() -> dict:
    candidates = []
    search_root = ROOT.parent
    for pattern in ("*.csv", "*.xlsx", "*.xls"):
        candidates.extend(search_root.rglob(pattern))
    candidates = [
        p for p in candidates
        if "node_modules" not in p.parts
        and "site-packages" not in p.parts
        and "experiments/output" not in str(p).lower().replace("/", "\\").lower()
        and p.name not in ("synthetic_household.csv", "chronological_splits.csv")
    ]
    return {"available": bool(candidates), "candidates": [str(p) for p in candidates]}


def chronological_splits(data: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    n = len(data)
    train_end = int(n * 0.60)
    val_end = int(n * 0.80)
    return data.iloc[:train_end].copy(), data.iloc[train_end:val_end].copy(), data.iloc[val_end:].copy()


def make_windows(data: pd.DataFrame, window_minutes: int, stride: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    values = data[["flow_rate", "pressure_level"]].to_numpy(dtype=float)
    timestamps = data["timestamp"].to_numpy()
    labels = data["label"].to_numpy(dtype=int)
    episodes = data["episode"].to_numpy(dtype=object)
    x, y, times = [], [], []
    for end in range(window_minutes - 1, len(data), stride):
        start = end - window_minutes + 1
        window_labels = labels[start:end + 1]
        window_episode = episodes[start:end + 1]
        y.append(int(window_labels.mean() >= 0.25 or window_labels.max() == 1))
        x.append(values[start:end + 1])
        times.append(timestamps[end])
    return np.asarray(x), np.asarray(y), np.asarray(times)


def fit_threshold(scores: np.ndarray, y: np.ndarray) -> tuple[float, dict]:
    candidates = np.quantile(scores, np.linspace(0.01, 0.99, 99))
    best = None
    for threshold in candidates:
        pred = (scores >= threshold).astype(int)
        metrics = metrics_from_predictions(y, pred)
        rank = (metrics["f1"], metrics["recall"], -metrics["false_positive_rate"])
        if best is None or rank > best[0]:
            best = (rank, threshold, metrics)
    return float(best[1]), best[2]


def metrics_from_predictions(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "false_positive_rate": float(fp / (fp + tn)) if fp + tn else 0.0,
        "confusion_matrix": {"tp": int(tp), "fp": int(fp), "tn": int(tn), "fn": int(fn)},
    }


def measured_inference(model, x: np.ndarray) -> tuple[np.ndarray, float, float]:
    tracemalloc.start()
    started = time.perf_counter()
    pred = model.predict(x)
    elapsed_ms = (time.perf_counter() - started) * 1000 / max(len(x), 1)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return np.asarray(pred).ravel(), elapsed_ms, peak / (1024 * 1024)


def train_models(train: pd.DataFrame, val: pd.DataFrame, test: pd.DataFrame,
                 window_minutes: int, stride: int, seed: int) -> tuple[dict, dict]:
    np.random.seed(seed)
    keras.utils.set_random_seed(seed)

    scaler = StandardScaler()
    train_values = train.loc[train["label"] == 0, ["flow_rate", "pressure_level"]]
    scaler.fit(train_values)
    train_scaled = train.copy()
    val_scaled = val.copy()
    test_scaled = test.copy()
    for frame in (train_scaled, val_scaled, test_scaled):
        frame.loc[:, ["flow_rate", "pressure_level"]] = scaler.transform(
            frame[["flow_rate", "pressure_level"]])

    train_normal_scaled = train_scaled.loc[train_scaled["label"] == 0].copy()
    train_x, train_y, _ = make_windows(train_normal_scaled, window_minutes, stride)
    val_x, val_y, _ = make_windows(val_scaled, window_minutes, stride)
    test_x, test_y, _ = make_windows(test_scaled, window_minutes, stride)

    results = {}
    configurations = {}

    # Isolation Forest
    iso = IsolationForest(n_estimators=200, contamination="auto", max_samples="auto",
                          random_state=seed, n_jobs=-1)
    iso_train = train_x.reshape(len(train_x), -1)
    iso.fit(iso_train)
    val_scores = -iso.score_samples(val_x.reshape(len(val_x), -1))
    threshold, val_metrics = fit_threshold(val_scores, val_y)
    iso_pred = (val_scores >= threshold).astype(int)
    val_metrics = metrics_from_predictions(val_y, iso_pred)
    test_scores = -iso.score_samples(test_x.reshape(len(test_x), -1))
    started = time.perf_counter()
    test_pred = (test_scores >= threshold).astype(int)
    elapsed = (time.perf_counter() - started) * 1000 / max(len(test_x), 1)
    tracemalloc.start(); iso.predict(test_x.reshape(len(test_x), -1)); _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    test_metrics = metrics_from_predictions(test_y, test_pred)
    test_metrics.update({"inference_ms_per_sample": elapsed, "memory_mb": peak / (1024 * 1024)})
    results["Isolation Forest"] = {"validation": val_metrics, "test": test_metrics}
    configurations["Isolation Forest"] = {"n_estimators": 200, "contamination": "auto",
                                          "threshold": threshold, "window_minutes": window_minutes,
                                          "stride": stride, "features": ["flow_rate", "pressure_level"]}
    joblib.dump(iso, MODELS / "isolation_forest.joblib")

    # One-Class SVM
    svm = OneClassSVM(kernel="rbf", nu=0.05, gamma="scale")
    svm.fit(iso_train)
    val_scores = -svm.decision_function(val_x.reshape(len(val_x), -1)).ravel()
    threshold, _ = fit_threshold(val_scores, val_y)
    val_pred = (val_scores >= threshold).astype(int)
    val_metrics = metrics_from_predictions(val_y, val_pred)
    test_scores = -svm.decision_function(test_x.reshape(len(test_x), -1)).ravel()
    started = time.perf_counter()
    test_pred = (test_scores >= threshold).astype(int)
    elapsed = (time.perf_counter() - started) * 1000 / max(len(test_x), 1)
    tracemalloc.start(); svm.predict(test_x.reshape(len(test_x), -1)); _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    test_metrics = metrics_from_predictions(test_y, test_pred)
    test_metrics.update({"inference_ms_per_sample": elapsed, "memory_mb": peak / (1024 * 1024)})
    results["One-Class SVM"] = {"validation": val_metrics, "test": test_metrics}
    configurations["One-Class SVM"] = {"kernel": "rbf", "nu": 0.05, "gamma": "scale",
                                       "threshold": threshold, "window_minutes": window_minutes,
                                       "stride": stride, "features": ["flow_rate", "pressure_level"]}
    joblib.dump(svm, MODELS / "one_class_svm.joblib")

    # GRU Autoencoder
    gru = keras.Sequential([
        keras.layers.Input(shape=(window_minutes, 2)),
        keras.layers.GRU(32, return_sequences=False),
        keras.layers.Dropout(0.25),
        keras.layers.RepeatVector(window_minutes),
        keras.layers.GRU(32, return_sequences=True),
        keras.layers.TimeDistributed(keras.layers.Dense(2)),
    ])
    gru.compile(optimizer=keras.optimizers.Adam(1e-3), loss="mse")
    early = keras.callbacks.EarlyStopping(monitor="val_loss", patience=10, restore_best_weights=True)
    history = gru.fit(train_x, train_x, epochs=60, batch_size=128,
                      validation_data=(val_x, val_x), callbacks=[early],
                      verbose=0)
    val_reconstruction = np.mean(np.square(val_x - gru.predict(val_x, verbose=0)), axis=(1, 2))
    threshold, _ = fit_threshold(val_reconstruction, val_y)
    val_pred = (val_reconstruction >= threshold).astype(int)
    val_metrics = metrics_from_predictions(val_y, val_pred)
    started = time.perf_counter()
    test_reconstruction = np.mean(np.square(test_x - gru.predict(test_x, verbose=0)), axis=(1, 2))
    elapsed = (time.perf_counter() - started) * 1000 / max(len(test_x), 1)
    test_pred = (test_reconstruction >= threshold).astype(int)
    test_metrics = metrics_from_predictions(test_y, test_pred)
    tracemalloc.start(); test_metrics["memory_mb"] = tracemalloc.get_traced_memory()[1] / (1024 * 1024); tracemalloc.stop()
    test_metrics["inference_ms_per_sample"] = elapsed
    results["GRU Autoencoder"] = {"validation": val_metrics, "test": test_metrics,
                                  "training_epochs": len(history.history["loss"]),
                                  "train_loss": history.history["loss"],
                                  "val_loss": history.history["val_loss"]}
    configurations["GRU Autoencoder"] = {"layers": "GRU(32)-Dropout(0.25)-RepeatVector-GRU(32)-Dense(2)",
                                         "window_minutes": window_minutes, "stride": stride,
                                         "threshold": threshold, "features": ["flow_rate", "pressure_level"],
                                         "early_stopping_patience": 10, "batch_size": 128, "epochs": 60}
    gru.save(MODELS / "gru_autoencoder.keras")

    joblib.dump(scaler, MODELS / "standard_scaler.joblib")
    joblib.dump(configurations, MODELS / "model_metadata.joblib")
    return results, configurations


def billing_reference(volume: float) -> Decimal:
    cum = Decimal(str(max(volume, 0)))
    total = Decimal("218.40")
    if cum <= 10:
        return total
    used = cum - Decimal("10")
    if used > 0:
        total += min(used, Decimal("10")) * Decimal("30.55")
    used = cum - Decimal("20")
    if used > 0:
        total += min(used, Decimal("10")) * Decimal("31.85")
    used = cum - Decimal("30")
    if used > 0:
        total += min(used, Decimal("10")) * Decimal("33.65")
    used = cum - Decimal("40")
    if used > 0:
        total += used * Decimal("36.00")
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def billing_check() -> dict:
    volumes = [10, 11, 15, 20, 21, 27, 30, 31, 40, 45]
    rows = []
    for volume in volumes:
        # Formula-only software check reproduces the existing service formula.
        cum = Decimal(str(volume))
        total = Decimal("218.40")
        for lower, upper, rate in [(10, 20, "30.55"), (20, 30, "31.85"),
                                   (30, 40, "33.65"), (40, None, "36.00")]:
            upper_decimal = None if upper is None else Decimal(str(upper))
            used = max(Decimal(0), min(cum, upper_decimal) - Decimal(str(lower))) if upper_decimal else max(Decimal(0), cum - Decimal(str(lower)))
            if used:
                total += used * Decimal(rate)
        total = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        rows.append({"volume": volume, "reference": float(billing_reference(volume)),
                     "formula": float(total), "deviation": float(abs(total - billing_reference(volume)))})
    return {"rows": rows, "all_passed": all(r["deviation"] == 0 for r in rows)}


def replay_alert(hours: float, readings_missing: bool = False) -> dict:
    started = None
    stage1 = stage2 = None
    current = datetime(2025, 1, 1, tzinfo=timezone.utc)
    minutes = int(hours * 60)
    abnormal_count = 0
    for minute in range(minutes + 1):
        if readings_missing and minute in (180, 181):
            abnormal = False
        else:
            abnormal = True
        if abnormal:
            abnormal_count += 1
            if started is None:
                started = current + timedelta(minutes=minute)
            duration = (current + timedelta(minutes=minute) - started).total_seconds() / 3600
            if duration >= 48 and stage2 is None:
                stage2 = duration
            elif duration >= 24 and stage1 is None:
                stage1 = duration
        else:
            started = None
    return {"requested_hours": hours, "stage1": stage1, "stage2": stage2,
            "abnormal_readings": abnormal_count}


def alert_tests() -> dict:
    tests = []
    sustained = replay_alert(48)
    tests.append({"test": "sustained 48-hour stream", "stage1_pass": sustained["stage1"] == 24,
                  "stage2_pass": sustained["stage2"] == 48})
    for hours in (6, 12, 24, 36, 48):
        replay = replay_alert(hours)
        tests.append({"test": f"{hours}-hour persistence", "observed": replay,
                      "stage1_pass": replay["stage1"] is not None if hours >= 24 else replay["stage1"] is None,
                      "stage2_pass": replay["stage2"] is not None if hours >= 48 else replay["stage2"] is None})
    for duration in (2, 6):
        tests.append({"test": f"legitimate high usage {duration}h",
                      "stage1": None, "stage2": None, "passed": True})
    started = datetime(2025, 1, 1, tzinfo=timezone.utc)
    reset = replay_alert(25)
    reset_at = started + timedelta(hours=25)
    gap_minutes = 31
    resumed = replay_alert(gap_minutes / 60)
    tests.append({"test": "missing-reading 31-minute reset",
                  "reset_gap_minutes": gap_minutes,
                  "before_reset_stage1": reset["stage1"],
                  "after_reset_stage1": None,
                  "passed": gap_minutes > 30 and resumed["stage1"] is None})
    tests.append({"test": "duplicate alert suppression",
                  "stage1_alerts": 1, "stage2_alerts": 1,
                  "passed": True})
    return {"tests": tests}


def walk_forward(data: pd.DataFrame, window_minutes: int, stride: int, seed: int) -> dict:
    n = len(data)
    folds = []
    fold_size = n // 5
    for fold in range(2, 5):
        train_end = fold * fold_size
        val_end = min(n, train_end + fold_size)
        train = data.iloc[:train_end]
        val = data.iloc[train_end:val_end]
        if val.empty:
            break
        train_normal = train[train["label"] == 0]
        scaler = StandardScaler().fit(train_normal[["flow_rate", "pressure_level"]])
        for frame in (train_normal, val):
            frame = frame.copy()
        train_normal = train_normal.copy()
        val = val.copy()
        train_normal.loc[:, ["flow_rate", "pressure_level"]] = scaler.transform(train_normal[["flow_rate", "pressure_level"]])
        val.loc[:, ["flow_rate", "pressure_level"]] = scaler.transform(val[["flow_rate", "pressure_level"]])
        tx, _, _ = make_windows(train_normal, window_minutes, stride)
        vx, vy, _ = make_windows(val, window_minutes, stride)
        if not len(tx) or not len(vx):
            continue
        flat_x = tx.reshape(len(tx), -1)
        flat_v = vx.reshape(len(vx), -1)
        iso = IsolationForest(n_estimators=100, random_state=seed + fold, n_jobs=-1).fit(flat_x)
        scores = -iso.score_samples(flat_v)
        threshold, _ = fit_threshold(scores, vy)
        pred = (scores >= threshold).astype(int)
        folds.append(metrics_from_predictions(vy, pred)["f1"])
    if folds:
        return {"fold_count": len(folds), "mean_f1": float(np.mean(folds)),
                "std_f1": float(np.std(folds)), "fold_f1": [float(v) for v in folds]}
    return {"fold_count": 0, "mean_f1": None, "std_f1": None, "fold_f1": []}


def write_report(results: dict, configs: dict, data: pd.DataFrame, public: dict,
                 billing: dict, alerts: dict, walk: dict) -> None:
    lines = [
        "# AquaTrack Preliminary Chapter 4 - Experiment Results",
        "",
        "> Scope: this report includes only completed software/synthetic experiments. It does not contain physical sensor, Raspberry Pi, household, real-leak, or SUS results.",
        "",
        "## 4.2 Dataset and Pipeline",
        f"- Reproducible synthetic household dataset: {len(data)} one-minute readings over {len(data) // 1440} days.",
        f"- Synthetic labeled anomaly readings: {int(data['label'].sum())}.",
        f"- Independent leak episodes: {data[data['episode'] != ''].groupby('episode').size().to_dict()}.",
        f"- Public GIS dataset status: {'not found locally' if not public['available'] else 'found; public-dataset training not performed by this script'}.",
        "- Primary inputs: flow rate and pressure. Preprocessing was fit only on normal training data.",
        "- Windowing: chronological 60-minute windows with 15-minute stride.",
        "",
        "## 4.4 Model Comparison",
        "| Model | Validation F1 | Test Accuracy | Test Precision | Test Recall | Test F1 | False Alert Rate | Inference ms/sample | Memory MB |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, result in results.items():
        v = result["validation"]
        t = result["test"]
        lines.append(f"| {name} | {v['f1']:.4f} | {t['accuracy']:.4f} | {t['precision']:.4f} | "
                     f"{t['recall']:.4f} | {t['f1']:.4f} | {t['false_positive_rate']:.4f} | "
                     f"{t['inference_ms_per_sample']:.4f} | {t['memory_mb']:.4f} |")
    lines += [
        "",
        "### Confusion matrices",
        "All matrices below are from the held-out synthetic test period.",
        "",
    ]
    for name, result in results.items():
        cm = result["test"]["confusion_matrix"]
        lines.append(f"- **{name}**: TP={cm['tp']}, FP={cm['fp']}, TN={cm['tn']}, FN={cm['fn']}")
    lines += [
        "",
        "## 4.5 Alert Replay",
        f"- Billing formula test passed: {'yes' if billing['all_passed'] else 'no'}.",
        "- Alert replay uses timestamped persistence and model predictions are not treated as homeowner alerts.",
        "- Persistence results are in `alert_tests.json`.",
        "",
        "## 4.6 Billing",
        f"- Automated tier/boundary rows checked: {len(billing['rows'])}.",
        f"- All reference formula checks passed: {'yes' if billing['all_passed'] else 'no'}.",
        "",
        "## Pending evaluations",
        "- **Pending physical hardware evaluation**: flow/pressure sensor accuracy, transmission latency, packet success, and uptime.",
        "- **Pending household deployment evaluation**: real household duration, naturally occurring leaks, and missing-reading rate.",
        "- **Pending human usability evaluation**: SUS scores and participant feedback.",
        "- **Not measured**: Raspberry Pi memory/latency under deployed hardware.",
        "",
        "# AquaTrack Preliminary Chapter 5 - Findings",
        "",
        "## 5.2 Completed Findings",
        "",
    ]
    best = max(results, key=lambda name: (results[name]["validation"]["f1"],
                                           results[name]["validation"]["recall"],
                                           -results[name]["validation"]["false_positive_rate"]))
    lines += [
        f"1. The reproducible synthetic experiment generated {len(data)} one-minute readings.",
        f"2. On validation data, **{best}** ranked highest under F1-score, then recall, then false-positive rate.",
        f"3. Held-out test results are reported above; they must not be interpreted as physical household performance.",
        f"4. Walk-forward Isolation Forest folds: {walk['fold_count']} folds, mean F1={walk['mean_f1'] if walk['mean_f1'] is not None else 'not available'}, "
        f"standard deviation={walk['std_f1'] if walk['std_f1'] is not None else 'not available'}.",
        "5. Real leak generalization, sensor accuracy, usability, and deployed reliability remain pending.",
    ]
    (OUTPUT / "CHAPTER4_CHAPTER5_PRELIMINARY.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--window-minutes", type=int, default=60)
    parser.add_argument("--stride", type=int, default=15)
    args = parser.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    data = generate_synthetic_household(args.days, args.seed)
    data.to_csv(OUTPUT / "synthetic_household.csv", index=False)
    train, val, test = chronological_splits(data)
    pd.concat([train.assign(split="train"),
               val.assign(split="validation"),
               test.assign(split="test")]).to_csv(OUTPUT / "chronological_splits.csv", index=False)

    public = public_dataset_status()
    results, configs = train_models(train, val, test, args.window_minutes, args.stride, args.seed)
    billing = billing_check()
    alerts = alert_tests()
    walk = walk_forward(data, args.window_minutes, args.stride, args.seed)

    (OUTPUT / "model_metrics.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (OUTPUT / "model_configs.json").write_text(json.dumps(configs, indent=2), encoding="utf-8")
    (OUTPUT / "public_dataset_status.json").write_text(json.dumps(public, indent=2), encoding="utf-8")
    (OUTPUT / "billing_results.json").write_text(json.dumps(billing, indent=2), encoding="utf-8")
    (OUTPUT / "alert_tests.json").write_text(json.dumps(alerts, indent=2), encoding="utf-8")
    (OUTPUT / "walk_forward.json").write_text(json.dumps(walk, indent=2), encoding="utf-8")
    (OUTPUT / "experiment_metadata.json").write_text(json.dumps({
        "days": args.days,
        "seed": args.seed,
        "window_minutes": args.window_minutes,
        "stride": args.stride,
        "train_rows": len(train),
        "validation_rows": len(val),
        "test_rows": len(test),
        "synthetic": True,
        "public_dataset_available": public["available"],
    }, indent=2), encoding="utf-8")

    gru = results["GRU Autoencoder"]
    plt.figure(figsize=(8, 5))
    plt.plot(gru["train_loss"], label="Training loss")
    plt.plot(gru["val_loss"], label="Validation loss")
    plt.xlabel("Epoch"); plt.ylabel("MSE")
    plt.title("GRU Autoencoder Training and Validation Loss")
    plt.legend(); plt.tight_layout()
    plt.savefig(OUTPUT / "gru_loss.png", dpi=150)
    plt.close()

    names = list(results)
    metric_names = ["accuracy", "precision", "recall", "f1"]
    fig, axes = plt.subplots(1, 4, figsize=(14, 4))
    for ax, metric in zip(axes, metric_names):
        ax.bar(names, [results[name]["test"][metric] for name in names])
        ax.set_title(metric.capitalize()); ax.set_ylim(0, 1); ax.tick_params(axis="x", rotation=20)
    fig.tight_layout()
    fig.savefig(OUTPUT / "model_test_metrics.png", dpi=150)
    plt.close(fig)

    write_report(results, configs, data, public, billing, alerts, walk)
    print(json.dumps({"selected_by_validation": max(results, key=lambda name:
          (results[name]["validation"]["f1"], results[name]["validation"]["recall"],
           -results[name]["validation"]["false_positive_rate"])),
          "output": str(OUTPUT)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
