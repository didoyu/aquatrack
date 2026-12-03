# AquaTrack V3 Technical Evidence

This package contains implementation and raw experimental evidence only. It contains no academic chapters, discussions, conclusions, or recommendations.

## Dataset

- 30-day synthetic household dataset at one-minute sampling.
- Multiple independent low-flow, moderate, and severe episodes.
- Chronological 60/20/20 partitions.
- Every training window containing an anomalous reading is excluded.
- The public Location-Aware GIS Leakage Dataset is evaluated separately at record level.
- Synthetic and public datasets are not mixed.

## Models

- Dense Autoencoder
- Isolation Forest
- One-Class SVM

Model selection is based on validation F1, recall, and false-positive rate. Held-out test metrics are reported separately.

## Completed evidence

- Raw datasets and episode catalog
- Partition and class distributions
- Trained artifacts, scaler, thresholds, and configurations
- Scenario metrics
- Walk-forward validation
- Separate-process inference benchmarks
- Public dataset record-level evaluation
- Billing tests
- Django tests and execution logs
- Endpoint and sensor-ingestion measurements
- Persistence threshold results

## Pending

Physical sensor, Raspberry Pi, network, actual household, real leak, and human usability evaluations are pending and are not marked passed.
