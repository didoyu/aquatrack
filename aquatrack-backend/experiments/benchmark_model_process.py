"""Measure one model in a separate process using its actual score and threshold."""
import argparse
import json
import psutil
import statistics
import time
import tracemalloc
import sys
import hashlib
from pathlib import Path

import joblib
import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True,
                        choices=["Dense Autoencoder", "Isolation Forest", "One-Class SVM"])
    parser.add_argument("--repetitions", type=int, default=30)
    args = parser.parse_args()

    backend = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(backend))
    data_path = backend/"experiments"/"output"/"synthetic_household.csv"
    data = __import__("pandas").read_csv(data_path)
    data["timestamp"] = __import__("pandas").to_datetime(data["timestamp"])
    train_end = int(len(data)*0.60)
    val_end = int(len(data)*0.80)
    test = data.iloc[val_end:].copy()

    models_dir = backend/"experiments"/"output"/"models"
    scaler = joblib.load(models_dir/"standard_scaler.joblib")
    metadata = joblib.load(models_dir/"model_metadata.joblib")
    test[["flow_rate","pressure_level"]] = scaler.transform(test[["flow_rate","pressure_level"]])

    xs=[]; ys=[]
    values=test[["flow_rate","pressure_level"]].to_numpy(np.float32)
    labels=test["label"].to_numpy(np.int8)
    for end in range(59,len(test),15):
        start=end-59
        xs.append(values[start:end+1])
        ys.append(int(labels[start:end+1].max()==1))
    xs=np.asarray(xs,np.float32).reshape(len(xs),-1)
    ys=np.asarray(ys,np.int8)

    if args.model=="Dense Autoencoder":
        from tensorflow import keras
        model=keras.models.load_model(models_dir/"dense_autoencoder.keras",compile=False)
        def score(batch):
            reconstructed=model.predict(batch,verbose=0)
            return np.mean(np.square(batch-reconstructed),axis=1)
    elif args.model=="Isolation Forest":
        model=joblib.load(models_dir/"isolation_forest.joblib")
        def score(batch):
            return -model.score_samples(batch)
    else:
        model=joblib.load(models_dir/"one_class_svm.joblib")
        def score(batch):
            return -model.decision_function(batch).ravel()
    threshold=float(metadata[args.model]["threshold"])

    process=psutil.Process()
    rss_before=process.memory_info().rss/(1024**2)
    tracemalloc.start()
    tracemalloc_before=tracemalloc.get_traced_memory()[0]/(1024**2)

    single=[]; batch=[]; single_predictions=[]; batch_predictions=[]
    for _ in range(3):
        score(xs[:1])
        score(xs[:256])
    for _ in range(args.repetitions):
        start=time.perf_counter_ns()
        single_scores=score(xs[:1])
        single.append((time.perf_counter_ns()-start)/1e6)
        single_predictions=(single_scores>=threshold).astype(np.int8)
        start=time.perf_counter_ns()
        batch_scores=score(xs[:256])
        batch.append((time.perf_counter_ns()-start)/1e6/256)
        batch_predictions=(batch_scores>=threshold).astype(np.int8)
    tracemalloc_current,tracemalloc_peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_after=process.memory_info().rss/(1024**2)

    def summarize(values):
        values=np.asarray(values)
        return {"mean_ms":float(values.mean()),"median_ms":float(np.median(values)),
                "std_ms":float(values.std()),"min_ms":float(values.min()),
                "max_ms":float(values.max()),"p95_ms":float(np.percentile(values,95))}
    report={
        "measurement_scope":"desktop separate process",
        "model":args.model,
        "single_window":{"batch_size":1,"repetitions":args.repetitions,
                         "timing":summarize(single)},
        "batch_window":{"actual_batch_size":256,"repetitions":args.repetitions,
                        "timing":summarize(batch)},
        "threshold":threshold,
        "classification_counts":{
            "single_normal":int((single_predictions==0).sum()),
            "single_anomaly":int((single_predictions==1).sum()),
            "batch_normal":int((batch_predictions==0).sum()),
            "batch_anomaly":int((batch_predictions==1).sum()),
        },
        "memory_mb":{"baseline_rss":rss_before,"peak_rss":rss_after,
                     "incremental_rss":rss_after-rss_before,
                     "tracemalloc_baseline":tracemalloc_before,
                     "tracemalloc_current":tracemalloc_current/(1024**2),
                     "tracemalloc_peak":tracemalloc_peak/(1024**2),
                     "tracemalloc_incremental":tracemalloc_peak/(1024**2)-tracemalloc_before},
        "artifact_size_bytes":(models_dir/{
            "Dense Autoencoder":"dense_autoencoder.keras",
            "Isolation Forest":"isolation_forest.joblib",
            "One-Class SVM":"one_class_svm.joblib",
        }[args.model]).stat().st_size,
    }
    output=backend/"experiments"/"output"
    (output/f"benchmark_{args.model.lower().replace(' ','_')}.json").write_text(
        json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    main()
