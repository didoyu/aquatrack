# Phase 2 Synthetic Leak-Injection Evaluation

Completed: 2026-12-08T15:27:33.557170+00:00

## Scope and integrity

Used 4,342 held-out test minutes only, across 21 model-level synthetic episodes. The model evaluation produced 689 windows, including 40 mixed leak-transition windows excluded from primary metrics. The remaining primary class distribution is 452 synthetic-leak positive and 197 scenario-normal negative windows. Two additional episodes are alert-replay-only.
The original household background is unlabeled and assumed predominantly normal; that assumption is not verified. These scores are synthetic evaluation evidence, not physical leak detection accuracy.

The original household CSV, preprocessed files, database, and model artifacts were preserved. All three models received identical 120-feature inputs, one application of the training-fitted scaler, and frozen validation thresholds. Models were not retrained.

The held-out background has 96.4% of minutes at or below 0.05 L/min (median 0.000 L/min; maximum 41.152 L/min). The high zero-flow share can influence model behavior and is considered in interpreting results.

## Overall primary metrics

| Model | Windows | Flagged | Flagged % | TP | TN | FP | FN | Precision | Recall | F1 | Specificity | FPR | FNR | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 649 | 569 | 87.7 | 444 | 72 | 125 | 8 | 0.780 | 0.982 | 0.870 | 0.365 | 0.635 | 0.018 | 0.592 | 0.724 |
| Isolation Forest | 649 | 568 | 87.5 | 451 | 80 | 117 | 1 | 0.794 | 0.998 | 0.884 | 0.406 | 0.594 | 0.002 | 0.913 | 0.965 |
| One-Class SVM | 649 | 564 | 86.9 | 438 | 71 | 126 | 14 | 0.777 | 0.969 | 0.862 | 0.360 | 0.640 | 0.031 | 0.665 | 0.771 |

## Acceptance targets

- **Dense Autoencoder**: recall >= 0.90 PASS; precision >= 0.80 FAIL; F1 >= 0.85 PASS.
- **Isolation Forest**: recall >= 0.90 PASS; precision >= 0.80 FAIL; F1 >= 0.85 PASS.
- **One-Class SVM**: recall >= 0.90 PASS; precision >= 0.80 FAIL; F1 >= 0.85 PASS.

## Detection delay and legitimate-use false alarms

- **Dense Autoencoder** detected 11/12 synthetic leak episodes; 1 missed.
- **Isolation Forest** detected 12/12 synthetic leak episodes; 0 missed.
- **One-Class SVM** detected 11/12 synthetic leak episodes; 1 missed.
- **Dense Autoencoder** flagged 112 windows in S02/S03 legitimate high/intermittent consumption scenarios. This is a window count, not a count of independent events.
- **Isolation Forest** flagged 110 windows in S02/S03 legitimate high/intermittent consumption scenarios. This is a window count, not a count of independent events.
- **One-Class SVM** flagged 112 windows in S02/S03 legitimate high/intermittent consumption scenarios. This is a window count, not a count of independent events.

## Model efficiency (previously measured)

| Model | Training seconds | Mean inference ms/window | P95 inference ms/window | Artifact bytes |
|---|---:|---:|---:|---:|
| Dense Autoencoder | 6.615 | 3.002 | 4.286 | 242,645 |
| Isolation Forest | 0.374 | 18.118 | 22.017 | 1,591,437 |
| One-Class SVM | 0.020 | 0.198 | 0.270 | 159,263 |

## Scenario metrics

### S01

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 59 | 0 | 5 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |
| Isolation Forest | 59 | 0 | 2 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |
| One-Class SVM | 59 | 0 | 5 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |

### S02

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 59 | 0 | 56 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |
| Isolation Forest | 59 | 0 | 55 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |
| One-Class SVM | 59 | 0 | 56 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |

### S03

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 59 | 0 | 56 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |
| Isolation Forest | 59 | 0 | 55 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |
| One-Class SVM | 59 | 0 | 56 | 0 | 0.000 | 0.000 | 0.000 | N/A | N/A |

### S04

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 37 | 32 | 2 | 8 | 0.923 | 0.750 | 0.828 | 0.900 | 0.984 |
| Isolation Forest | 37 | 32 | 1 | 1 | 0.969 | 0.969 | 0.969 | 0.956 | 0.993 |
| One-Class SVM | 37 | 32 | 2 | 14 | 0.900 | 0.562 | 0.692 | 0.775 | 0.954 |

### S05

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 73 | 68 | 2 | 0 | 0.971 | 1.000 | 0.986 | 1.000 | 1.000 |
| Isolation Forest | 73 | 68 | 2 | 0 | 0.971 | 1.000 | 0.986 | 1.000 | 1.000 |
| One-Class SVM | 73 | 68 | 3 | 0 | 0.958 | 1.000 | 0.978 | 1.000 | 1.000 |

### S06

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 313 | 308 | 2 | 0 | 0.994 | 1.000 | 0.997 | 1.000 | 1.000 |
| Isolation Forest | 313 | 308 | 1 | 0 | 0.997 | 1.000 | 0.998 | 1.000 | 1.000 |
| One-Class SVM | 313 | 308 | 2 | 0 | 0.994 | 1.000 | 0.997 | 1.000 | 1.000 |

### S07

| Model | Windows | Positives | FPs | FNs | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense Autoencoder | 49 | 44 | 2 | 0 | 0.957 | 1.000 | 0.978 | 1.000 | 1.000 |
| Isolation Forest | 49 | 44 | 1 | 0 | 0.978 | 1.000 | 0.989 | 1.000 | 1.000 |
| One-Class SVM | 49 | 44 | 2 | 0 | 0.957 | 1.000 | 0.978 | 1.000 | 1.000 |

## Alert-level replay

The replay applies the existing 24/48-hour persistence behavior and 30-minute grace to thresholded score windows. A separate 50-hour synthetic stream on held-out test timestamps provided enough complete windows to observe both stages. A 60-minute simulated sensor outage masks overlapping inference opportunities and splits the persistence run. The separate interrupted-flow scenario uses a 90-minute no-leak interval; all three models started two distinct replay episodes. The 2-hour and 6-hour legitimate-use replays generated no 24-hour or 48-hour stages. All replay results are offline; no household notifications were generated.

| Replay | Model | Anomalous windows | Stage 1 | Stage 2 | Masked windows |
|---|---|---:|---:|---:|---:|
| AR-SUSTAINED-50H | Dense Autoencoder | 200 | 1 | 1 | 0 |
| AR-SUSTAINED-50H | Isolation Forest | 200 | 1 | 1 | 0 |
| AR-SUSTAINED-50H | One-Class SVM | 200 | 1 | 1 | 0 |
| AR-MISSING-SENSOR | Dense Autoencoder | 193 | 1 | 0 | 7 |
| AR-MISSING-SENSOR | Isolation Forest | 193 | 1 | 0 | 7 |
| AR-MISSING-SENSOR | One-Class SVM | 193 | 1 | 0 | 7 |
| AR-INTERRUPTED-FLOW | Dense Autoencoder | 97 | 0 | 0 | 0 |
| AR-INTERRUPTED-FLOW | Isolation Forest | 97 | 0 | 0 | 0 |
| AR-INTERRUPTED-FLOW | One-Class SVM | 97 | 0 | 0 | 0 |
| AR-LEGIT-HIGH-2H | Dense Autoencoder | 8 | 0 | 0 | 0 |
| AR-LEGIT-HIGH-2H | Isolation Forest | 8 | 0 | 0 | 0 |
| AR-LEGIT-HIGH-2H | One-Class SVM | 8 | 0 | 0 | 0 |
| AR-LEGIT-HIGH-6H | Dense Autoencoder | 28 | 0 | 0 | 0 |
| AR-LEGIT-HIGH-6H | Isolation Forest | 27 | 0 | 0 | 0 |
| AR-LEGIT-HIGH-6H | One-Class SVM | 28 | 0 | 0 | 0 |

## Limitations

- Synthetic results are not physical leak observations or established household detection accuracy.
- Source background is unlabeled and assumed predominantly normal.
- Scenario flow/pressure mappings are assumptions because hydraulic calibration is unavailable.
- Windows overlap by 45 minutes and scenarios reuse held-out timestamp anchors; they are correlated.
- Ground-truth labels describe only injected synthetic episodes and the defined scenario policy.
- Alert results are offline replays; no real alerts were dispatched.
- No critical-alert threshold was invented or calibrated.

## Output files

All generated results: `C:\Users\levil\OneDrive\Desktop\AT\aquatrack\aquatrack-backend\experiments\output\phase2_actual\synthetic_evaluation`

See `scenario_definitions.json` for prespecified parameters, `evaluation_config.json` for provenance and hashes, `model_predictions.csv` for timestamped scores, `ground_truth_window_labels.csv` for labels, and `evaluation_summary.json` for full metrics.
