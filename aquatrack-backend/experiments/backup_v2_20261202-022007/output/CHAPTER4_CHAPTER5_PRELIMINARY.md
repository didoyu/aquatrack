# AquaTrack Preliminary Chapter 4 - Experiment Results

> Scope: this report includes only completed software/synthetic experiments. It does not contain physical sensor, Raspberry Pi, household, real-leak, or SUS results.

## 4.2 Dataset and Pipeline
- Reproducible synthetic household dataset: 43200 one-minute readings over 30 days.
- Synthetic labeled anomaly readings: 5040.
- Independent leak episodes: {'low-flow-leak': 720, 'moderate-leak': 1080, 'sustained-abnormal-flow': 3240}.
- Public GIS dataset status: not found locally.
- Primary inputs: flow rate and pressure. Preprocessing was fit only on normal training data.
- Windowing: chronological 60-minute windows with 15-minute stride.

## 4.4 Model Comparison
| Model | Validation F1 | Test Accuracy | Test Precision | Test Recall | Test F1 | False Alert Rate | Inference ms/sample | Memory MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Isolation Forest | 0.5748 | 0.9005 | 0.7964 | 0.9955 | 0.8848 | 0.1586 | 0.0000 | 0.3088 |
| One-Class SVM | 0.2521 | 0.4084 | 0.3936 | 1.0000 | 0.5648 | 0.9603 | 0.0000 | 0.0095 |
| GRU Autoencoder | 0.5769 | 0.8394 | 0.7319 | 0.9182 | 0.8145 | 0.2096 | 0.5009 | 0.0000 |

### Confusion matrices
All matrices below are from the held-out synthetic test period.

- **Isolation Forest**: TP=219, FP=56, TN=297, FN=1
- **One-Class SVM**: TP=220, FP=339, TN=14, FN=0
- **GRU Autoencoder**: TP=202, FP=74, TN=279, FN=18

## 4.5 Alert Replay
- Billing formula test passed: yes.
- Alert replay uses timestamped persistence and model predictions are not treated as homeowner alerts.
- Persistence results are in `alert_tests.json`.

## 4.6 Billing
- Automated tier/boundary rows checked: 10.
- All reference formula checks passed: yes.

## Pending evaluations
- **Pending physical hardware evaluation**: flow/pressure sensor accuracy, transmission latency, packet success, and uptime.
- **Pending household deployment evaluation**: real household duration, naturally occurring leaks, and missing-reading rate.
- **Pending human usability evaluation**: SUS scores and participant feedback.
- **Not measured**: Raspberry Pi memory/latency under deployed hardware.

# AquaTrack Preliminary Chapter 5 - Findings

## 5.2 Completed Findings

1. The reproducible synthetic experiment generated 43200 one-minute readings.
2. On validation data, **GRU Autoencoder** ranked highest under F1-score, then recall, then false-positive rate.
3. Held-out test results are reported above; they must not be interpreted as physical household performance.
4. Walk-forward Isolation Forest folds: 3 folds, mean F1=0.5010436704457087, standard deviation=0.3853172918902729.
5. Real leak generalization, sensor accuracy, usability, and deployed reliability remain pending.