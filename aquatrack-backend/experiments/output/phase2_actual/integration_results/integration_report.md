# Phase 2 Integration Results

## Result

- Default: Isolation Forest (`phase2_actual_isolation_forest`), shadow mode.
- Artifact loading: passed; saved threshold: `0.4865933669085365`.
- Offline evaluation parity: 991/991 scores and 991/991 flags match; maximum score difference `0.0`.
- Benchmark: 991 windows; mean latency `29.910446 ms`, p95 `51.293800 ms`; CPU `93.06%` of one core; observed RSS peak `180977664` bytes; model file `1591437` bytes.
- Raspberry Pi benchmarking: pending (hardware unavailable).

## Verification

Django test: detection.test_phase2_inference detection.tests
Result: 21 tests passed (OK); exit code 0; 38.886 seconds.

Django regression suite: accounts monitoring detection billing
Result: 58 tests passed (OK); exit code 0; 70.772 seconds.

Django migration consistency: manage.py makemigrations --check --dry-run
Result: No changes detected; exit code 0.

Mobile TypeScript: npm exec tsc -- --noEmit (aquatrack-mobile)
Result: Passed; exit code 0.

Django system checks reported no issues during both test runs. Test DB engine: PostgreSQL; Django created and destroyed isolated test databases. The local Phase 2 household ID is not configured, so tests verified household scope using test records and no production household inference was run.

Feature-parity tests cover five-second input aggregation, the 60-minute window, 15-minute cadence,
feature ordering, and a single scaler application. Integration tests cover household scoping,
shadow-mode isolation, idempotency, insufficient readings, persistence interruption, and the
existing 24-hour/48-hour alert stages.

## Files changed for this integration

- `config/settings.py`
- `.env.example`
- `README.md`
- `detection/phase2_inference.py`
- `detection/models.py`
- `detection/migrations/0003_phase2_isolation_forest_default.py`
- `detection/test_phase2_inference.py`
- `experiments/benchmark_phase2_integration.py`

## Scope and limitations

Parity uses the identical 120-feature scaled windows and saved Isolation Forest predictions from
the held-out synthetic evaluation. This validates inference reproducibility, not physical
leak-detection accuracy. Model loading and I/O are excluded from scoring latency. RSS is sampled
around scoring; CPU utilization is process CPU time expressed as a percentage of one logical core.
No production database was modified by this benchmark. The local configuration has no
`AQUATRACK_ML_HOUSEHOLD_ID`, so live inference against a configured production household was not
attempted. The proposed critical alert remains unimplemented and uncalibrated.

## Start, select, or roll back

From `aquatrack-backend`, set `AQUATRACK_ML_PROFILE=phase2_actual`,
`AQUATRACK_ML_MODE=shadow`, `AQUATRACK_PHASE2_MODEL=Isolation Forest`, and the confirmed
`AQUATRACK_ML_HOUSEHOLD_ID`; apply `python manage.py migrate`, then start with
`python manage.py runserver`. Use `AQUATRACK_PHASE2_MODEL=One-Class SVM` to switch the Phase 2
artifact, or `AQUATRACK_ML_PROFILE=legacy` to restore the previous loader. Keep shadow mode until
independently labeled physical events validate the predictions.

## Saved artifacts

- `model_configuration.json`
- `inference_consistency.json` and `inference_consistency.csv`
- `performance_benchmarks.json` and `performance_benchmarks.csv`
- `automated_test_results.txt`
