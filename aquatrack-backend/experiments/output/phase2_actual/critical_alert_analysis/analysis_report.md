# Critical Alert Exploratory Statistical Analysis

## Scope and safeguards

- Source: the original Household 2 five-second CSV. The candidate rules and distributions use only the existing chronological training and validation partitions.
- Test-partition readings were excluded from statistics, threshold derivation, event detection, charting, and preliminary assessment; no test-labeled minutes entered the analysis. The test partition remains untouched for later evaluation.
- These readings are unlabeled. Statistical exceedances are candidate events, not confirmed leaks, and no trigger rate is a false-alarm or detection-accuracy estimate.
- Source SHA-256: `808a6e8ddd1fdd215f2a4ac147ab43480fd732bcc0d98a433b8bbe6ad8269866`.

## Measurement units and calibration

- Backend field definitions and ESP32 firmware describe flow in L/min and pressure in PSI. The firmware uses a YF-S201 pulse factor of 7.5 and a generic linear pressure conversion from 0.5–4.5 V to 0–1.6 MPa (0–232.06 PSI) through a 1.5 divider ratio.
- No device-specific calibration certificate, reference pressure gauge, validated flow-factor measurement, or raw sensor voltage is present in this CSV. Units are therefore software-declared, not independently verified measurements. The firmware itself notes YF-S201 calibration varies by model.
- Most recorded pressure is about 6.7 PSI at zero flow and about 3.1–3.3 PSI during active flow, unusually low for many household supplies; verify sensor wiring, divider, zero/span calibration, and reference gauge before treating an absolute pressure threshold as physical.

## Descriptive results (training + validation only)

- Readings analyzed: 243,119 train and 52,104 validation; test readings excluded.
- Train spans 2026-11-15T01:54:00 to 2026-11-29T03:33:00 UTC (14.07 days); validation spans 2026-11-29T03:34:00 to 2026-12-02T03:55:00 UTC (3.02 days).
- Flow: 295,223 readings; min 0.000, max 9.964, mean 0.082, median 0.000, SD 0.632 L/min. P90/P95/P99/P99.9: 0.000/0.000/4.611/6.316 L/min.
- Nonzero flow: 5,436 readings; min 1.900, max 9.964, mean 4.464, median 4.723, SD 1.450 L/min.
- Nonzero-flow P90/P95/P99/P99.9: 6.040/6.363/8.742/9.655 L/min.
- Zero-flow fraction: 98.16%. This is a property of the unlabeled records, not proof that all zero-flow periods are normal.
- Pressure: min 0.000, max 7.010, mean 6.648, median 6.700, SD 0.504 PSI. P1/P5/P95/P99: 3.260/6.430/6.980/7.000 PSI.
- Zero-flow pressure (n=289,787): mean 6.710, median 6.710, SD 0.173 PSI. Active-flow pressure (n=5,436): mean 3.364, median 3.160, SD 1.091 PSI.
- Median pressure is 3.550 PSI lower during active flow than zero flow. This association may reflect ordinary consumption and must not be interpreted as leak causation.
- Flow/pressure correlation is Pearson -0.987 and Spearman -0.978; the strong association makes an unconditioned low-pressure rule prone to confusing normal use with faults.
- The longest strictly-positive-flow run was 16.0 minutes, 2026-11-27T12:01:02.379698+00:00 to 2026-11-27T12:17:02.379698+00:00, peak 9.964 L/min; unlabeled, so it may be legitimate use.

## Data quality

- Train/validation readings with missing pressure: 0; missing flow: 0; missing leak labels: 295,223.
- Train/validation exact-zero pressure samples: 48; all active-flow zero-pressure samples: 48. These may be lower-range clipping/sensor faults, not physical pressure confirmations.
- Timestamped exact-zero pressure samples and the full active-flow run list are in `sensor_quality_events.csv` and `active_flow_runs.csv`.
- Timestamp gaps exceeding the 7.5s continuity limit: 0. The nominal sample interval is 5.0s.
- Duplicate timestamps in train/validation: 0.
- No negative flow or pressure outside the firmware's nominal 0–232.06 PSI conversion range was observed in the analyzed partitions. This only checks software ranges; it does not establish physical plausibility.

## Candidate thresholds and preliminary trigger frequency

- Flow candidates are the training-only P90/P95/P99 of nonzero flow. For each candidate, the low-pressure cutoff is the training-only P5 pressure among readings at/above that same high-flow threshold (excluding zero-pressure samples). This conditions pressure on flow to reduce the confounding effect of ordinary pressure loss during consumption.
- Candidate high-flow cutoffs: P90 6.065, P95 6.372, and P99 8.904 L/min. Conditional low-pressure P5 cutoffs are 0.383, 0.148, and 0.010 PSI.
- Conditional low-pressure reference sizes are 407, 179, and 7 positive-pressure readings, respectively; the P99 estimate is based on only 7 observations and is particularly unstable.
- Sudden-drop candidates are training-only P99 of positive pressure-decrease magnitudes over each 5/15/30/60-second horizon. A pressure-drop event begins when high flow and the threshold drop coincide; confirmation then requires continuous high flow for 15/30/60 seconds. A low-pressure event requires high flow and low pressure to persist for the confirmation duration.
- Confirmation durations of 15/30/60 seconds correspond to 3/6/12 consecutive nominal five-second sample intervals.
- Thresholds were fixed from training before validation assessment. Validation trigger counts/rates are preliminary event frequency only; they are not false-positive rates because ground truth is absent.
- Counts are per candidate rule. The same underlying unlabeled water-use episode can satisfy multiple thresholds/horizons/durations, so counts across candidates are not unique incidents or independent experiments.

### Sudden pressure decrease magnitudes

Pressure decrease is `pressure(t - horizon) - pressure(t)`; only positive decreases are included in these quantiles. Each reading is matched to the requested elapsed-time horizon within half a nominal sample interval and within continuous segments.

| Horizon | Training positive-drop P99 | Validation positive-drop P99 | Validation positive drops | Validation maximum drop |
|---:|---:|---:|---:|---:|
| 5s | 0.55 PSI | 0.55 PSI | 25,634 | 5.51 PSI |
| 15s | 0.55 PSI | 0.55 PSI | 25,608 | 5.43 PSI |
| 30s | 0.56 PSI | 0.56 PSI | 25,592 | 5.68 PSI |
| 60s | 0.57 PSI | 0.57 PSI | 25,569 | 5.57 PSI |

| Candidate | Confirmation | Validation events | Events per observed 24 h |
|---|---:|---:|---:|
| `flow_p95_lowpressure_15s` | 15 s | 0 | 0.000 |
| `flow_p95_drop_5s_15s` | 15 s | 6 | 1.990 |
| `flow_p95_drop_15s_15s` | 15 s | 4 | 1.327 |
| `flow_p95_drop_15s_30s` | 30 s | 0 | 0.000 |
| `flow_p99_drop_15s_15s` | 15 s | 0 | 0.000 |

Full thresholds, durations, train/validation event counts and rates are in `candidate_threshold_comparison.csv`; timestamped episodes are in `candidate_alert_events.csv`.

## Recommendation

Use the training P95 nonzero-flow threshold (6.372 L/min) with the training P99 pressure-drop candidates (about 0.55 PSI over 5–15 seconds) and 15/30/60-second confirmation as a small comparison set for further shadow replay—not as a chosen threshold. Validation produced 6 events for the 5-second-drop/15-second-confirmation candidate (1.990 per observed day), 4 for the 15-second-drop/15-second-confirmation candidate (1.327/day), and none at 30-second confirmation. This variability is evidence that confirmation duration materially changes trigger rates, not evidence about accuracy.

The training P5 low-pressure cutoffs conditional on flow are only 0.383, 0.148, and 0.010 PSI for P90/P95/P99 flow thresholds. These near-zero values and 48 zero-pressure samples during active flow make absolute pressure-based thresholds especially suspect. Do not deploy a Critical Alert threshold until sensor calibration is verified, legitimate high-use periods are labeled, and a later independent physical evaluation assesses missed events and false alarms.

## Files

- `analysis_summary.json` and `candidate_thresholds.json`
- `candidate_threshold_comparison.csv` and `candidate_alert_events.csv`
- `active_flow_runs.csv` and `sensor_quality_events.csv`
- `flow_pressure_distributions.png`, `pressure_drop_distributions.png`, `validation_candidate_events.png`
- `analyze_critical_alerts.py` and `verification.json`

No alert implementation, model training, test-partition evaluation, or existing-result modification was performed.
