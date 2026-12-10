# AquaTrack API Optimization Evaluation

## Outcome

The dashboard and monthly billing forecast were optimized using the existing isolated PostgreSQL benchmark fixture. Both now meet the strict 2,000 ms p95 target, and all seven benchmarked API responses match the pre-optimization snapshots after normalizing dynamic authentication tokens and the server-generated `date_joined` timestamp.

| Endpoint | Before p95 (ms) | After p95 (ms) | p95 reduction | Mean query count before → after | 2,000 ms target after |
|---|---:|---:|---:|---:|---|
| Dashboard | 2,191.685 | 661.276 | 69.83% | 22 → 18 | Pass |
| Monthly billing forecast | 2,032.799 | 590.101 | 70.97% | 18 → 14 | Pass |

Across all seven endpoints, each phase completed 350/350 measured requests successfully (50 per endpoint); none returned an HTTP error. Every endpoint's final p95 is below 2,000 ms. Small timing increases occurred on several very fast non-target endpoints; their final p95s remain below the acceptance target. See `before_after_performance_comparison.csv` for every endpoint.

## Performance investigation and changes

Baseline SQL capture identified `liters_between()` as the dominant cost. Its correlated ORM subquery repeated the previous-meter-reading lookup within multiple `CASE` branches. Across the 50 measured dashboard requests, the query consumed 94,747 ms cumulatively (1,250 ms maximum per query); for forecast, it consumed 91,700 ms (1,109 ms maximum). The replacement uses a parameterized SQL CTE and `LAG()` window operation to select interval readings and each sensor's latest preceding reading once. In the after-run, cumulative database time was 24,841 ms for dashboard and 19,747 ms for forecast, with maximum query times of 343 ms and 360 ms, respectively. Query counts for these aggregates stayed constant; the query itself became substantially cheaper.

Other measured reductions:

- Pressure baseline and recent-period averages are now conditional aggregates in one query instead of two.
- Forecast average flow's `SUM` and `COUNT` are computed in one query instead of separate queries.
- The active billing schedule and its tiers are loaded once for both current and projected bills.
- Device and sensor connection-status reads use fresh, request-scoped prefetching rather than repeated per-sensor queries. No stale-value cache was added.
- No migration or database index change was needed; the repeated correlated lookup, not a missing index, was the measured bottleneck.

Focused regression coverage now exercises independent meter counters, a meter reset, a first reading without a preceding value, an empty interval, and household isolation. The recorded fixture contains 347,238 distinct timestamps and no duplicate timestamps.

## Benchmark method and environment

- Database: isolated PostgreSQL test database `test_aquatrack`; the same 347,238-row Household 2 CSV fixture was loaded for each phase.
- Requests: 10 warm-ups and 50 measured requests per endpoint, sequentially (concurrency 1); 700 measured requests total across seven endpoints and two phases.
- Client: in-process Django REST Framework `APIClient`; elapsed request time includes local Django handling, serialization, and database operations, but excludes external network transport and mobile rendering.
- Environment: Windows 10, Python 3.11.9, Django 5.2.20, PostgreSQL 19.0 x86_64.
- The test runner created and destroyed the isolated test database. No production household records were changed and no notifications were sent.

The final response-correctness comparison covered all seven endpoints against the saved baseline. Authentication access/refresh tokens and `user.date_joined` were normalized because they are generated dynamically between test runs; the remaining response fields matched exactly.

## Verification

- Optimized API benchmark: **1 test passed**; 7/7 response snapshots equivalent; 350/350 measured requests successful.
- Complete installed-app Django suite: **60 tests passed, 0 failed**, including the two-stage alert integration/replay test.
- Final-system functional evaluation rerun: **24/24 cases passed**.
- Independent billing formula evaluation: **17/17 scenarios passed** with zero computed deviation from the independent reference formula.
- Billing tariff source/effective date remains unverified. Formula agreement is not evidence that the configured COWD tariff is the current official tariff.

The first after-benchmark attempt was marked failed because `date_joined` differed between test runs. Inspection showed this was a generated timestamp, not an API behavior change. The initial failed measurements and response-correctness evidence are preserved as `initial_failed_after_*.csv`, `initial_failed_after_database_queries.json`, and `initial_failed_response_correctness.json`; the harness now normalizes that timestamp and the final run passes. No production code was changed to mask a response difference.

## Modified paths

- `monitoring/services/aggregation.py`
- `billing/services.py`
- `monitoring/models.py`
- `monitoring/services/dashboard.py`
- `monitoring/views.py`
- `monitoring/services/device_status.py` (new)
- `billing/tests.py`
- `experiments/test_api_optimization.py`

## Reproduction

Run from `aquatrack-backend` in PowerShell with the PostgreSQL settings configured:

```powershell
$env:API_OPTIMIZATION_PHASE = 'before'
.\.venv\Scripts\python.exe manage.py test experiments.test_api_optimization -v 2

$env:API_OPTIMIZATION_PHASE = 'after'
.\.venv\Scripts\python.exe manage.py test experiments.test_api_optimization -v 2

.\.venv\Scripts\python.exe manage.py test -v 2
```

The after phase compares against `before_response_snapshots.json`. Run the before phase first to recreate the baseline snapshots. The standard Django suite includes billing, sensor/device, permissions, model-inference, and two-stage alert tests. The isolated final-system evaluation used for the 24 functionality and 17 billing cases is preserved under `final_system_evaluation_rerun/`.

## Limitations

- Results represent local in-process API execution, not deployed network latency or mobile display latency.
- The API fixture represents one household and one recorded reading stream; multi-household production-scale concurrency was not measured.
- The request-scoped status prefetch avoids per-sensor query growth, but this fixture contains only one device, so the benchmark cannot quantify a many-device N+1 reduction.
- Raspberry Pi, physical sensors, and production deployment were not benchmarked.
- Official tariff accuracy/effective date remains outside the verified evidence.
