# Final Two-Stage Alert Integration Evaluation

## Scope and safeguards

Evaluation exercised Django's production `process_readings` service, alert database models, and (for replay) the configured Phase 2 inference service. Deterministic cases injected controlled prediction objects; the separate replay used the saved Isolation Forest artifact and saved synthetic minute stream. All writes were confined to Django's isolated test database. Notification delivery was patched out. No model was retrained, no research artifacts were modified, and the proposed Critical Alert was not implemented.

The 24-hour Stage 1 warning, 48-hour Stage 2 warning, 60-minute input window, 15-minute inference stride, and configured anomaly grace were read from the existing settings. Accelerated timestamps replaced waiting in real time.

## Results

- Functional cases: 22/22 passed (100.00%); this is a software integration pass rate, not leak-detection accuracy.
- Deterministic integration: 21/21 passed.
- Frozen-model replay: 1/1 passed; 200 scored windows, 4 insufficient windows, 200 anomalous windows.
- Replay model: phase2_actual_isolation_forest; frozen threshold 0.4865933669085365.
- External notifications sent: False.

## Defect found and corrected

The initial run failed C12 and C16 because production alert handling compared a scored normal prediction's trigger-reading timestamp with the last anomalous window end. That mixed basis shortened the configured 30-minute grace by one minute and resolved events at the wrong simulated timestamp. The service now uses the scored Phase 2 `window_end` consistently when checking and recording resolution. Initial test outputs are preserved in files prefixed `initial_`; the final run is represented by the standard deliverable filenames.

### Alert processing latency

| Path | Calls | Mean ms | Median ms | P95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Deterministic service calls | 516 | 4.281 | 3.768 | 7.469 | 15.588 |
| Frozen-model live inference and alert path | 204 | 84.543 | 72.046 | 148.426 | 399.408 |

Processing latency measures code execution only. The simulated elapsed time to each 24/48-hour boundary is reported separately in `alert_timing_results.csv` and is not included in latency.

## Scenario detail

See `alert_test_results.csv` for each case's expected and observed result, database record identifiers, simulated alert times, and pass/fail outcome. `alert_events.csv` records persisted alert events with simulated timestamps and wall-clock database creation times. `model_replay_predictions.csv` provides every replay prediction, score, threshold, status, and processing latency.

The boundary stream checks 2h, 6h, 23h, 23h45, exactly 24h, 24h15, 47h, 47h45, exactly 48h, and 48h15. Other deterministic cases cover interruption and resolution, missing inference, duplicate windows, delayed/out-of-order readings, repeated incidents, household isolation, database connection recovery, and shadow-mode suppression.

## Limitations

- The replay input is the existing synthetic `AR-SUSTAINED-50H-001` episode and is not physical sensor evidence.
- Deterministic predictions validate alert state transitions, not model detection quality.
- A fresh Django subprocess verified persisted event recovery, but an HTTP server process restart was not exercised.
- No production household database was used and no real push/email notifications were sent.
- Raspberry Pi deployment, physical sensor tests, and homeowner usability evaluation were outside scope.

## Reproduction

From `aquatrack-backend`, run:

```powershell
.\.venv\Scripts\python.exe manage.py test detection.test_final_alert_evaluation --verbosity=2
```

The test runner creates and destroys Django's test database. The test writes its result files under `experiments/output/phase2_actual/final_alert_evaluation/`.

## Generated files

- `alert_test_results.csv`
- `alert_events.csv`
- `alert_timing_results.csv`
- `model_replay_predictions.csv`
- `evaluation_summary.json`
- `automated_test_output.txt` (captured from the test command)
- `alert_evaluation_report.md`
- Test script: `detection/test_final_alert_evaluation.py`
