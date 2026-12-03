"""AquaTrack V3 reproducible technical ML experiment pipeline."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import psutil
import subprocess
import sys
import time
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


def sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def metrics(y, pred):
    labels = [0, 1]
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=labels).ravel()
    support = int(tp + tn + fp + fn)
    if support == 0:
        return {"accuracy": None, "precision": None, "recall": None, "f1": None,
                "false_positive_rate": None, "specificity": None,
                "tp": None, "tn": None, "fp": None, "fn": None, "support": 0}
    pos = tp + fn
    neg = tn + fp
    return {
        "accuracy": None if support == 0 else float(accuracy_score(y, pred)),
        "precision": None if pos == 0 and tp == 0 else float(precision_score(y, pred, zero_division=0)),
        "recall": None if pos == 0 else float(recall_score(y, pred, zero_division=0)),
        "f1": None if pos == 0 and tp == 0 else float(f1_score(y, pred, zero_division=0)),
        "false_positive_rate": None if neg == 0 else float(fp / neg),
        "specificity": None if neg == 0 else float(tn / neg),
        "tp": int(tp), "tn": int(tn), "fp": int(fp), "fn": int(fn), "support": support,
    }


def generate_dataset(days=30, seed=SEED):
    rng = np.random.default_rng(seed)
    n = days * 1440
    ts = pd.date_range("2025-01-01", periods=n, freq="min", tz="UTC")
    flow = np.zeros(n)
    pressure = np.full(n, 38.0)
    label = np.zeros(n, dtype=np.int8)
    episode = np.full(n, "", dtype=object)
    severity = np.full(n, "", dtype=object)

    # Difficult normal background: variable base draw, routine usage, and legitimate high usage.
    for d in range(days):
        lo = d * 1440
        for center, width, peak in [(390, 45, 7.0), (750, 30, 5.5), (1140, 60, 9.0)]:
            center = lo + center + int(rng.integers(-35, 36))
            a = max(lo, center - width)
            b = min(lo + 1440, center + width)
            flow[a:b] += peak * rng.uniform(0.35, 1.25, b-a)
        if rng.random() < 0.82:
            start = lo + int(rng.integers(420, 1260))
            duration = int(rng.integers(120, 361))
            end = min(n, start + duration)
            flow[start:end] += rng.uniform(2.5, 8.5)
    background = rng.gamma(shape=1.5, scale=0.12, size=n)
    flow += background

    train_end = int(n * 0.60)
    val_end = int(n * 0.80)
    episode_specs = []

    def add_episode(name, add_flow, drop, hours, partition):
        partition_lo, partition_hi = {
            "train": (0, train_end),
            "validation": (train_end, val_end),
            "test": (val_end, n),
        }[partition]
        duration = hours * 60
        margin = 180
        if partition_hi - partition_lo <= duration + 2 * margin:
            raise RuntimeError("Partition too short for leak episode")
        candidates = np.arange(partition_lo + margin, partition_hi - duration - margin)
        start = int(rng.choice(candidates))
        end = start + duration
        existing = label[start:end]
        if existing.any():
            available = np.arange(partition_lo + margin, partition_hi - duration - margin)
            for candidate in rng.permutation(available):
                candidate = int(candidate)
                if not label[candidate:candidate+duration].any():
                    start, end = candidate, candidate+duration
                    break
        flow[start:end] += add_flow * rng.uniform(0.82, 1.18, duration)
        pressure[start:end] *= (1.0 - drop)
        label[start:end] = 1
        episode[start:end] = name
        severity[start:end] = name
        episode_specs.append({
            "name": name, "partition": partition,
            "start_index": start, "end_index": end,
            "duration_hours": hours, "flow_add_lpm": add_flow,
            "pressure_drop_fraction": drop,
        })

    # Multiple independent episodes in validation and test, plus training episodes.
    for name, add, drop, hours in [
        ("small-leak", 0.35, 0.015, 8),
        ("small-leak", 0.50, 0.022, 13),
        ("moderate-leak", 2.20, 0.060, 16),
        ("severe-leak", 7.50, 0.180, 20),
    ]:
        add_episode(name, add, drop, hours, "train")
    for name, add, drop, hours in [
        ("small-leak", 0.38, 0.018, 9),
        ("small-leak", 0.55, 0.025, 14),
        ("moderate-leak", 2.40, 0.065, 17),
        ("severe-leak", 8.20, 0.190, 22),
        ("small-leak", 0.42, 0.020, 11),
    ]:
        add_episode(name, add, drop, hours, "validation")
    for name, add, drop, hours in [
        ("small-leak", 0.40, 0.020, 10),
        ("small-leak", 0.48, 0.023, 14),
        ("moderate-leak", 2.20, 0.070, 18),
        ("moderate-leak", 3.10, 0.090, 20),
        ("severe-leak", 7.80, 0.185, 24),
        ("small-leak", 0.52, 0.028, 12),
    ]:
        add_episode(name, add, drop, hours, "test")

    flow += rng.normal(0, 0.10, n)
    flow = np.clip(flow, 0, None)
    pressure += rng.normal(0, 0.75, n)
    pressure = np.clip(pressure, 12, 60)

    # Flow-volume integral; flow is liters/minute, sampling is one minute.
    volume = np.cumsum(flow) / 1000.0
    return pd.DataFrame({
        "timestamp": ts,
        "flow_rate": flow,
        "pressure_level": pressure,
        "water_volume_cubic_m": volume,
        "label": label,
        "episode": episode,
        "severity": severity,
    }), episode_specs


def make_windows(frame, size=60, stride=15):
    x = frame[FEATURES].to_numpy(np.float32)
    y = frame["label"].to_numpy(np.int8)
    ts = frame["timestamp"].to_numpy()
    sev = frame["severity"].to_numpy(dtype=object)
    xs, ys, timestamps, severities = [], [], [], []
    for end in range(size-1, len(frame), stride):
        start = end-size+1
        segment_y = y[start:end+1]
        # Training exclusion rule: exclude if ANY reading is anomalous.
        ys.append(int(segment_y.max() == 1))
        xs.append(x[start:end+1])
        timestamps.append(ts[end])
        active = [v for v in sev[start:end+1] if v]
        severities.append(active[-1] if active else "normal")
    return np.asarray(xs, np.float32), np.asarray(ys, np.int8), np.asarray(timestamps), severities


def threshold(scores, y):
    candidates = np.unique(np.quantile(scores, np.linspace(0.005, 0.995, 199)))
    best = None
    for threshold in candidates:
        pred = (scores >= threshold).astype(np.int8)
        m = metrics(y, pred)
        if m["f1"] is None:
            continue
        rank = (m["f1"], m["recall"], -(m["false_positive_rate"] or 0))
        if best is None or rank > best[0]:
            best = (rank, float(threshold), m)
    if best is None:
        return 0.0, metrics(y, np.zeros_like(y))
    return best[1], best[2]


def split(data):
    train_end = int(len(data)*0.60)
    val_end = int(len(data)*0.80)
    return data.iloc[:train_end].copy(), data.iloc[train_end:val_end].copy(), data.iloc[val_end:].copy()


def train_flat_models(train, val, test, seed):
    scaler = StandardScaler()
    scaler.fit(train.loc[train["label"] == 0, FEATURES])
    scaled_frames = []
    for frame in (train, val, test):
        frame = frame.copy()
        frame[FEATURES] = scaler.transform(frame[FEATURES])
        scaled_frames.append(frame)
    train_s, val_s, test_s = scaled_frames

    tx, ty, _, _ = make_windows(train_s)
    window_labels = []
    for end in range(60-1, len(train_s), 15):
        start = end-60+1
        window_labels.append(not bool(train_s["label"].iloc[start:end+1].any()))
    normal_windows = np.asarray(window_labels, dtype=bool)
    tx = tx[normal_windows]
    ty = ty[normal_windows]
    vx, vy, vt, vs = make_windows(val_s)
    ex, ey, et, es = make_windows(test_s)

    train_x = tx.reshape(len(tx), -1)
    val_x = vx.reshape(len(vx), -1)
    test_x = ex.reshape(len(ex), -1)
    models = {}
    configs = {}

    iso = IsolationForest(n_estimators=300, contamination="auto", max_samples="auto",
                          random_state=seed, n_jobs=-1).fit(train_x)
    iso_scores_val = -iso.score_samples(val_x)
    iso_thr, iso_val = threshold(iso_scores_val, vy)
    iso_scores_test = -iso.score_samples(test_x)
    models["Isolation Forest"] = {
        "validation": iso_val,
        "test": metrics(ey, (iso_scores_test >= iso_thr).astype(np.int8)),
        "test_scores": iso_scores_test,
    }
    configs["Isolation Forest"] = {"n_estimators":300, "contamination":"auto",
                                   "threshold":iso_thr, "features":FEATURES,
                                   "seed":seed, "window_minutes":60, "stride":15}

    svm = OneClassSVM(kernel="rbf", nu=0.05, gamma="scale").fit(train_x)
    svm_scores_val = -svm.decision_function(val_x).ravel()
    svm_thr, svm_val = threshold(svm_scores_val, vy)
    svm_scores_test = -svm.decision_function(test_x).ravel()
    models["One-Class SVM"] = {
        "validation": svm_val,
        "test": metrics(ey, (svm_scores_test >= svm_thr).astype(np.int8)),
        "test_scores": svm_scores_test,
    }
    configs["One-Class SVM"] = {"kernel":"rbf","nu":0.05,"gamma":"scale",
                                "threshold":svm_thr,"features":FEATURES,
                                "seed":seed,"window_minutes":60,"stride":15}

    dim = train_x.shape[1]
    dense = keras.Sequential([
        keras.layers.Input(shape=(dim,)),
        keras.layers.Dense(64, activation="relu"),
        keras.layers.Dense(16, activation="relu"),
        keras.layers.Dense(64, activation="relu"),
        keras.layers.Dense(dim),
    ])
    dense.compile(keras.optimizers.Adam(1e-3), loss="mse")

    # Internal chronological split is performed on source readings before windows,
    # so no window can span the fitting/early-stopping boundary.
    source_split = int(len(train_s)*0.85)
    dense_fit_frame = train_s.iloc[:source_split].copy()
    dense_stop_frame = train_s.iloc[source_split:].copy()
    dense_fit_x, _, _, _ = make_windows(dense_fit_frame)
    dense_stop_x, _, _, _ = make_windows(dense_stop_frame)
    dense_fit_x = dense_fit_x[np.asarray([
        not bool(dense_fit_frame["label"].iloc[end-60+1:end+1].any())
        for end in range(60-1, len(dense_fit_frame), 15)
    ])].reshape(-1, dim)
    dense_stop_x = dense_stop_x[np.asarray([
        not bool(dense_stop_frame["label"].iloc[end-60+1:end+1].any())
        for end in range(60-1, len(dense_stop_frame), 15)
    ])].reshape(-1, dim)
    history = dense.fit(dense_fit_x, dense_fit_x,
                        epochs=60, batch_size=128, shuffle=False,
                        validation_data=(dense_stop_x, dense_stop_x),
                        callbacks=[keras.callbacks.EarlyStopping(
                            monitor="val_loss", patience=10, restore_best_weights=True)],
                        verbose=0)
    dense_val = np.mean(np.square(val_x-dense.predict(val_x, verbose=0)), axis=1)
    dense_thr, dense_val_metrics = threshold(dense_val, vy)
    dense_test = np.mean(np.square(test_x-dense.predict(test_x, verbose=0)), axis=1)
    models["Dense Autoencoder"] = {
        "validation": dense_val_metrics,
        "test": metrics(ey, (dense_test >= dense_thr).astype(np.int8)),
        "test_scores": dense_test,
        "train_loss": [float(v) for v in history.history["loss"]],
        "validation_loss": [float(v) for v in history.history["val_loss"]],
    }
    configs["Dense Autoencoder"] = {
        "architecture":"Input-64-16-64-Output","latent_units":16,"activation":"relu",
        "optimizer":"Adam","learning_rate":0.001,"loss":"mse","batch_size":128,
        "epochs":60,"early_stopping_patience":10,"threshold":dense_thr,
        "features":FEATURES,"seed":seed,"window_minutes":60,"stride":15,
    }

    import joblib
    MODELS.mkdir(parents=True, exist_ok=True)
    joblib.dump(scaler, MODELS/"standard_scaler.joblib")
    joblib.dump(configs, MODELS/"model_metadata.joblib")
    joblib.dump(iso, MODELS/"isolation_forest.joblib")
    joblib.dump(svm, MODELS/"one_class_svm.joblib")
    dense.save(MODELS/"dense_autoencoder.keras")

    return models, configs, (train_s, val_s, test_s), (vx,vy,vt,vs), (ex,ey,et,es)


def scenario_metrics(pred, actual, severities):
    out = {}
    for scenario in ("normal","small-leak","moderate-leak","severe-leak"):
        idx = np.asarray([v == scenario for v in severities])
        if idx.any():
            out[scenario] = metrics(actual[idx], pred[idx])
    return out


def walk_forward(data, seed):
    n=len(data)
    test_start=int(n*0.80)
    starts=[int(n*0.40), int(n*0.50), int(n*0.60), int(n*0.70)]
    folds=[]
    for index,start in enumerate(starts,1):
        cal_end=start+int(n*0.05)
        eval_end=start+int(n*0.10)
        if eval_end>=test_start:
            continue
        train=data.iloc[:start].copy()
        cal=data.iloc[start:cal_end].copy()
        eval=data.iloc[cal_end:eval_end].copy()
        scaler=StandardScaler()
        scaler.fit(train.loc[train["label"]==0,FEATURES])
        frames=[]
        for frame in (train,cal,eval):
            f=frame.copy()
            f[FEATURES]=scaler.transform(f[FEATURES])
            frames.append(f)
        tx,ty,_,_=make_windows(frames[0])
        normal_mask=np.asarray([
            not bool(frames[0]["label"].iloc[end-60+1:end+1].any())
            for end in range(60-1,len(frames[0]),15)
        ])
        tx=tx[normal_mask]
        ty=ty[normal_mask]
        cx,cy,_,_=make_windows(frames[1])
        ex,ey,_,_=make_windows(frames[2])
        if len(tx)==0 or len(cx)==0 or len(ex)==0 or len(np.unique(cy))<2:
            fold={"fold":index,"fold_status":"insufficient calibration/anomaly coverage",
                  "class_distributions":{"train":{}, "calibration":{}, "evaluation":{}},
                  "models":{"Dense Autoencoder":None,"Isolation Forest":None,"One-Class SVM":None}}
            folds.append(fold)
            continue
        tx=tx.reshape(len(tx),-1); cx=cx.reshape(len(cx),-1); ex=ex.reshape(len(ex),-1)
        fold_models={}

        iso=IsolationForest(n_estimators=300,contamination="auto",random_state=seed,n_jobs=-1).fit(tx)
        iso_cal=-iso.score_samples(cx); iso_thr,_=threshold(iso_cal,cy)
        fold_models["Isolation Forest"]=metrics(ey,(-iso.score_samples(ex)>=iso_thr).astype(np.int8))

        svm=OneClassSVM(kernel="rbf",nu=0.05,gamma="scale").fit(tx)
        svm_cal=-svm.decision_function(cx).ravel(); svm_thr,_=threshold(svm_cal,cy)
        fold_models["One-Class SVM"]=metrics(ey,(-svm.decision_function(ex).ravel()>=svm_thr).astype(np.int8))

        dim=tx.shape[1]
        dense=keras.Sequential([keras.layers.Input(shape=(dim,)),keras.layers.Dense(64,"relu"),
                                keras.layers.Dense(16,"relu"),keras.layers.Dense(64,"relu"),
                                keras.layers.Dense(dim)])
        dense.compile(keras.optimizers.Adam(1e-3),loss="mse")
        dense.fit(tx,tx,epochs=60,batch_size=128,shuffle=False,validation_split=0.15,
                  callbacks=[keras.callbacks.EarlyStopping(patience=10,restore_best_weights=True)],verbose=0)
        dense_cal=np.mean(np.square(cx-dense.predict(cx,verbose=0)),axis=1)
        dense_thr,_=threshold(dense_cal,cy)
        dense_eval=np.mean(np.square(ex-dense.predict(ex,verbose=0)),axis=1)
        fold_models["Dense Autoencoder"]=metrics(ey,(dense_eval>=dense_thr).astype(np.int8))

        def dist(frame):
            return {"normal":int((frame["label"]==0).sum()),"anomaly":int((frame["label"]==1).sum())}
        folds.append({"fold":index,"fold_status":"completed",
                      "class_distributions":{"train":dist(train),"calibration":dist(cal),"evaluation":dist(eval)},
                      "models":fold_models})

    summary={}
    for name in ("Dense Autoencoder","Isolation Forest","One-Class SVM"):
        summary[name]={}
        for field in ("accuracy","precision","recall","f1","false_positive_rate","specificity"):
            values=[f["models"][name][field] for f in folds if f["models"][name] and f["models"][name][field] is not None]
            summary[name][field]={
                "mean":float(np.mean(values)) if values else None,
                "std":float(np.std(values)) if values else None,
                "N/A_reason":"No sufficiently populated fold metric" if not values else None,
            }
    return {"fold_count":len(folds),"folds":folds,"summary":summary}


def locate_public():
    candidates=[]
    exact=Path("C:/Users/user/Downloads/CSV/location_aware_gis_leakage_dataset.csv")
    if exact.exists():
        candidates=[exact.resolve()]
    return {"status":"available" if candidates else "pending",
            "available":bool(candidates),"candidates":[str(p) for p in candidates]}


def evaluate_public_dataset(path):
    try:
        frame=pd.read_csv(path)
    except Exception as exc:
        return {"status":"pending","reason":f"unable to read: {exc}"}
    pressure_candidates=[c for c in frame.columns if c.lower() in ("pressure","pressure_level")]
    flow_candidates=[c for c in frame.columns if c.lower() in ("flow_rate","flow","flowlevel")]
    label_candidates=[c for c in frame.columns if c.lower() in ("leakage_flag","leak_label","label","leak")]
    if not (pressure_candidates and flow_candidates and label_candidates):
        return {"status":"pending","reason":"Required flow, pressure, and label columns not found",
                "columns":list(frame.columns)}
    p,c = pressure_candidates[0],flow_candidates[0]
    ycol=label_candidates[0]
    frame=frame[[p,c,ycol]].replace([np.inf,-np.inf],np.nan).dropna()
    y=frame[ycol].astype(int).to_numpy()
    x=frame[[c,p]].to_numpy(np.float32)
    n=len(x)
    train_end=int(n*0.60); val_end=int(n*0.80)
    train,cal,test=x[:train_end],x[train_end:val_end],x[val_end:]
    y_train,y_cal,y_test=y[:train_end],y[train_end:val_end],y[val_end:]
    normal=np.asarray(y_train==0)
    scaler=StandardScaler().fit(train[normal])
    train=scaler.transform(train[normal]); cal=scaler.transform(cal); test=scaler.transform(test)

    out={"status":"completed","record_count":n,
         "partition_rows":{"train":len(y_train),"validation":len(y_cal),"held_out_test":len(y_test)},
         "class_distributions":{
             "train":{"normal":int((y_train==0).sum()),"anomaly":int((y_train==1).sum())},
             "validation":{"normal":int((y_cal==0).sum()),"anomaly":int((y_cal==1).sum())},
             "held_out_test":{"normal":int((y_test==0).sum()),"anomaly":int((y_test==1).sum())},
         },
         "feature_columns":{"flow":c,"pressure":p,"label":ycol},
         "timestamp_usage":"Not used; records were treated as unordered.",
         "window_architecture":"Record-level, no household 60-minute windows.",
         "models":{}}
    iso=IsolationForest(n_estimators=300,contamination="auto",random_state=42,n_jobs=-1).fit(train)
    iso_cal=-iso.score_samples(cal); iso_thr,_=threshold(iso_cal,y_cal)
    out["models"]["Isolation Forest"]={
        "validation":metrics(y_cal,(iso_cal>=iso_thr).astype(np.int8)),
        "held_out_test":metrics(y_test,(-iso.score_samples(test)>=iso_thr).astype(np.int8))}
    svm=OneClassSVM(kernel="rbf",nu=0.05,gamma="scale").fit(train)
    svm_cal=-svm.decision_function(cal).ravel(); svm_thr,_=threshold(svm_cal,y_cal)
    out["models"]["One-Class SVM"]={
        "validation":metrics(y_cal,(svm_cal>=svm_thr).astype(np.int8)),
        "held_out_test":metrics(y_test,(-svm.decision_function(test).ravel()>=svm_thr).astype(np.int8))}
    dim=train.shape[1]
    dense=keras.Sequential([keras.layers.Input(shape=(dim,)),keras.layers.Dense(8,"relu"),
                            keras.layers.Dense(2,"relu"),keras.layers.Dense(8,"relu"),
                            keras.layers.Dense(dim)])
    dense.compile(keras.optimizers.Adam(1e-3),loss="mse")
    dense.fit(train,train,epochs=60,batch_size=128,shuffle=True,validation_split=0.15,
              callbacks=[keras.callbacks.EarlyStopping(patience=10,restore_best_weights=True)],verbose=0)
    dense_cal=np.mean(np.square(cal-dense.predict(cal,verbose=0)),axis=1)
    dense_thr,_=threshold(dense_cal,y_cal)
    dense_test=np.mean(np.square(test-dense.predict(test,verbose=0)),axis=1)
    out["models"]["Dense Autoencoder"]={
        "validation":metrics(y_cal,(dense_cal>=dense_thr).astype(np.int8)),
        "held_out_test":metrics(y_test,(dense_test>=dense_thr).astype(np.int8))}
    return out


def plot_main(outputs, models, val_x, val_y, test_y, test_pred_by_model,
              test_scores, test_severities):
    plt.figure(figsize=(9,5))
    for name in ("Dense Autoencoder","Isolation Forest","One-Class SVM"):
        if name in models and "train_loss" in models[name]:
            plt.plot(models[name]["train_loss"],label="Dense training")
            plt.plot(models[name]["validation_loss"],label="Dense validation")
            break
    plt.xlabel("Epoch"); plt.ylabel("MSE"); plt.title("Dense Autoencoder Loss")
    plt.legend(); plt.tight_layout()
    plt.savefig(OUTPUT/"dense_autoencoder_loss.png",dpi=150); plt.close()

    names=list(models)
    fields=("accuracy","precision","recall","f1","false_positive_rate","specificity")
    fig,axes=plt.subplots(2,3,figsize=(15,8))
    for ax,field in zip(axes.ravel(),fields):
        ax.bar(names,[models[n]["test"][field] or 0 for n in names])
        ax.set_title(field.replace("_"," ").title()); ax.tick_params(axis="x",rotation=20)
    fig.tight_layout(); fig.savefig(OUTPUT/"model_comparison.png",dpi=150); plt.close(fig)

    dense_scores=test_scores["Dense Autoencoder"]
    threshold=models["Dense Autoencoder"]["validation"]
    plt.figure(figsize=(8,5))
    plt.hist(dense_scores[test_y==0],bins=40,alpha=0.65,label="Normal")
    plt.hist(dense_scores[test_y==1],bins=40,alpha=0.65,label="Anomaly")
    plt.xlabel("Anomaly score"); plt.ylabel("Window count")
    plt.title("Dense Autoencoder Reconstruction/Error Distribution")
    plt.legend(); plt.tight_layout()
    plt.savefig(OUTPUT/"dense_reconstruction_error_distribution.png",dpi=150); plt.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--days",type=int,default=30)
    parser.add_argument("--seed",type=int,default=SEED)
    args=parser.parse_args()
    OUTPUT.mkdir(parents=True,exist_ok=True); MODELS.mkdir(parents=True,exist_ok=True)
    data,episodes=generate_dataset(args.days,args.seed)
    dataset_path=OUTPUT/"synthetic_household.csv"
    data.to_csv(dataset_path,index=False)
    train,val,test=split(data)
    pd.concat([train.assign(partition="train"),val.assign(partition="validation"),
               test.assign(partition="held_out_test")]).to_csv(
                   OUTPUT/"chronological_splits.csv",index=False)

    public=locate_public()
    (OUTPUT/"public_dataset_status.json").write_text(json.dumps(public,indent=2),encoding="utf-8")
    public_eval={"status":"pending","reason":"Original Location-Aware GIS Leakage Dataset not found"}
    gis=Path("C:/Users/user/Downloads/CSV/location_aware_gis_leakage_dataset.csv")
    if gis.exists():
        public_eval=evaluate_public_dataset(gis)
    (OUTPUT/"public_dataset_evaluation.json").write_text(json.dumps(public_eval,indent=2),encoding="utf-8")
    models,configs,scaled,(vx,vy,vt,vs),(ex,ey,et,es)=train_flat_models(train,val,test,args.seed)
    test_pred={name:(models[name]["test_scores"]>=configs[name]["threshold"]).astype(np.int8)
               for name in ("Dense Autoencoder","Isolation Forest","One-Class SVM")}

    scores={name:models[name]["test_scores"] for name in models}
    plot_main(OUTPUT,models,vx,vy,ey,test_pred,scores,es)

    scenario={}
    for name in ("Dense Autoencoder","Isolation Forest","One-Class SVM"):
        scenario[name]={s:metrics(
            ey[np.asarray([v==s for v in es])],
            test_pred[name][np.asarray([v==s for v in es])])
                        for s in ("normal","small-leak","moderate-leak","severe-leak")}

    walk=walk_forward(data,args.seed)
    serializable_models = {}
    for name, payload in models.items():
        serializable_models[name] = {
            "validation": payload["validation"],
            "test": payload["test"],
        }
        if "train_loss" in payload:
            serializable_models[name]["train_loss"] = payload["train_loss"]
            serializable_models[name]["validation_loss"] = payload["validation_loss"]
    (OUTPUT/"model_metrics.json").write_text(
        json.dumps(serializable_models,indent=2),encoding="utf-8")
    (OUTPUT/"model_configurations.json").write_text(json.dumps(configs,indent=2),encoding="utf-8")
    (OUTPUT/"walk_forward_validation.json").write_text(json.dumps(walk,indent=2),encoding="utf-8")
    (OUTPUT/"scenario_metrics.json").write_text(json.dumps(scenario,indent=2),encoding="utf-8")
    (OUTPUT/"synthetic_episode_catalog.json").write_text(json.dumps(episodes,indent=2),encoding="utf-8")
    (OUTPUT/"dataset_partitions.json").write_text(json.dumps({
        "seed":args.seed,"rows":{"train":len(train),"validation":len(val),"held_out_test":len(test)},
        "class_distributions":{
            "train":{"normal":int((train.label==0).sum()),"anomaly":int((train.label==1).sum())},
            "validation":{"normal":int((val.label==0).sum()),"anomaly":int((val.label==1).sum())},
            "held_out_test":{"normal":int((test.label==0).sum()),"anomaly":int((test.label==1).sum())},
        },
        "synthetic_sha256":sha256(dataset_path),
        "window_minutes":60,"stride_minutes":15,
        "normal_training_rule":"Exclude every window containing any anomalous reading",
    },indent=2),encoding="utf-8")
    import importlib.metadata
    packages={name:(importlib.metadata.version(name) if (lambda n:n)(name) else None) for name in ()}
    for name in ("numpy","pandas","scikit-learn","scipy","tensorflow","matplotlib","psutil","joblib","django","djangorestframework"):
        try: packages[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError: packages[name]="not-installed"
    (OUTPUT/"environment.json").write_text(json.dumps({
        "measurement_scope":"desktop",
        "python":platform.python_version(),"python_executable":sys.executable,
        "platform":platform.platform(),"processor":platform.processor(),
        "logical_cpu_count":psutil.cpu_count(logical=True),
        "physical_cpu_count":psutil.cpu_count(logical=False),
        "memory_gib":round(psutil.virtual_memory().total/(1024**3),3),
        "packages":packages,
    },indent=2),encoding="utf-8")
    winner=max(models,key=lambda n:(models[n]["validation"]["f1"] or 0,
                                   models[n]["validation"]["recall"] or 0,
                                   -(models[n]["validation"]["false_positive_rate"] or 1)))
    print(json.dumps({"selected_by_validation":winner,"public_dataset":public["status"],
                      "output":str(OUTPUT)},indent=2))


if __name__=="__main__":
    raise SystemExit(main())
