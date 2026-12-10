# AquaTrack Phase 2 Actual-Data Training

## Method and limitations

- Household 2 prepared arrays were already scaled; no additional scaling was applied.
- The 1,347 training windows were treated as an **assumed normal baseline for preliminary development only**. They have no confirmed-normal ground truth.
- Models were fitted on training windows only. Validation was used for autoencoder validation loss and 95th-percentile threshold calibration; thresholds were frozen before test scoring.
- No labels were generated. Anomaly rates below are not accuracy or detection metrics.
- Exact zero flow is extremely common and near-zero flow is reported at <=0.05 L/min; this may cause the models to learn inactivity as the dominant baseline and flag activity patterns.
- Results are exploratory. Human review and independently labeled events are needed before operational interpretation.

## Dataset

- Input: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual`
- Windows: train 1347, validation 286, test 277
- Features per window: 120 (60 minutes x flow and pressure)
- Zero/near-zero flow (<=0.05 L/min): 97.90%
- Exact zero flow: 97.87%

## Models and anomaly rates

| Model | Validation threshold (95th percentile) | Validation flagged | Test flagged |
|---|---:|---:|---:|
| Dense Autoencoder | 1.532869 | 15/286 (5.24%) | 16/277 (5.78%) |
| Isolation Forest | 0.48659337 | 15/286 (5.24%) | 16/277 (5.78%) |
| One-Class SVM | 0.45180184 | 15/286 (5.24%) | 20/277 (7.22%) |

Flag rates describe model outputs only; because independent labels are absent, they are not accuracy, precision, recall, F1, or confusion-matrix results.
No winning model was selected from unlabeled anomaly rates.

## Training and resources

| Model | Fit seconds | CPU seconds | Sampled peak RSS (MiB) | Artifact size (bytes) |
|---|---:|---:|---:|---:|
| Dense Autoencoder | 6.615 | 7.859 | 458.9 | 242645 |
| Isolation Forest | 0.374 | 0.375 | 467.4 | 1591437 |
| One-Class SVM | 0.020 | 0.016 | 468.2 | 159263 |

## Errors

No training or evaluation errors.

## Outputs

- `dense_autoencoder_model`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\dense_autoencoder.keras`
- `isolation_forest_model`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\isolation_forest.joblib`
- `one_class_svm_model`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\one_class_svm.joblib`
- `model_configurations`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\model_configurations.json`
- `thresholds`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\anomaly_thresholds.json`
- `training_history`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\training_history.json`
- `validation_predictions`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\validation_predictions.csv`
- `test_predictions`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\test_predictions.csv`
- `score_distribution_summary`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\anomaly_score_distributions.csv`
- `score_distribution_plot`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\anomaly_score_distributions.png`
- `autoencoder_loss_plot`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\autoencoder_loss.png`
- `performance_benchmarks`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\performance_benchmarks.json`
- `training_summary`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\training_summary.json`
- `human_readable_report`: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\training_results\training_report.md`
