import hashlib
import json
from pathlib import Path


ROOT=Path(__file__).resolve().parent
OUTPUT=ROOT/"output"
MODELS=OUTPUT/"models"


def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def main():
    import joblib
    scaler=MODELS/"standard_scaler.joblib"
    metadata=MODELS/"model_metadata.joblib"
    svm=MODELS/"one_class_svm.joblib"
    configs=joblib.load(metadata)
    replay=json.loads((OUTPUT/"ml_alert_replay.json").read_text(encoding="utf-8"))
    sensitivity=json.loads((OUTPUT/"persistence_threshold_sensitivity.json").read_text(encoding="utf-8"))
    report={
        "saved_artifacts":{
            "scaler_sha256":sha(scaler),
            "metadata_sha256":sha(metadata),
            "one_class_svm_sha256":sha(svm),
            "dense_autoencoder_sha256":sha(MODELS/"dense_autoencoder.keras"),
            "isolation_forest_sha256":sha(MODELS/"isolation_forest.joblib"),
        },
        "final_model":"One-Class SVM",
        "one_class_svm_threshold":configs["One-Class SVM"]["threshold"],
        "episode_catalog_count":len(json.loads((OUTPUT/"synthetic_episode_catalog.json").read_text(encoding="utf-8"))),
        "alert_replay_scenarios":{
            scenario["scenario"]:{
                "expected_stage1":scenario["expected"]["stage1"],
                "observed_stage1":scenario["observed"]["stage1"],
                "expected_stage2":scenario["expected"]["stage2"],
                "observed_stage2":scenario["observed"]["stage2"],
                "pass":scenario["pass"],
                "detection_source":sorted(set(
                    alert["detection_source"] for alert in scenario["alerts"]
                    if alert["detection_source"] is not None
                )),
            } for scenario in replay
        },
        "persistence_sensitivity":[
            {k:r[k] for k in (
                "persistence_threshold_hours","detected_episodes","missed_episodes",
                "false_alerts","mean_detection_delay_minutes","episode_precision","episode_recall"
            )} for r in sensitivity
        ],
    }
    (OUTPUT/"patch_verification_metadata.json").write_text(
        json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    main()
