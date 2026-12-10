# AquaTrack Final System Evaluation

## Scope and safeguards

This evaluation exercised Django endpoints and ORM integration against an isolated Django test database. It loaded a copy of the recorded Household 2 CSV (the 347,238-row source) into that test database; it did not alter the source CSV or the production database. Evaluation-only alerts were inserted only into the test database. No notifications were sent. The AI models, thresholds, training artifacts, and prior research outputs were not changed. The Critical Alert was not implemented.

The synthetic ingestion path temporarily disabled experimental ML inference in test settings so that this software test would not invoke or retrain a model. Production configuration was not changed.

## Results

- Django functionality: 24/24 checks passed (100.0%); 0 failed.
- Billing formula cases: 17/17 matched an independent Decimal reference (100.0% formula agreement). This is not a verified claim of actual tariff accuracy.
- API performance: 50 measured in-process requests over 7 mobile-relevant endpoints. Per-endpoint percentiles, HTTP codes and request rows are in the API CSV files. The <2-second target is evaluated against observed p95 for each endpoint.
- Final measured API p95 target failures (<2,000 ms): dashboard 2024.465 ms; monthly_billing_forecast 2032.988 ms.
- Django APIClient measurements include local view, serializer and database work but exclude sockets, real network, TLS, mobile rendering and display latency.
- Full Django regression suite: 59 tests passed, status PASS.
- The first focused run reported one failed reading-retrieval check because its test URL passed an unescaped `+` timezone offset as a query parameter (HTTP 400). The test harness was corrected to use the household filter and rerun; this was not a production defect. Initial failed evidence is retained in files prefixed `initial_`.
- In the final API measurement set, both the dashboard and monthly billing forecast p95 missed the 2-second target. The initial measurement set also exceeded the target for both; per-request results are preserved separately. Dashboard and forecast have five measured requests each, so their p95s are preliminary small-sample observations.

## Billing tariff validity

The implementation labels its built-in schedule “COWD 2025 Residential (1/2 inch)” and uses a PHP 218.40 minimum through 10 m³ followed by PHP 30.55, 31.85, 33.65 and 36.00 per additional m³ across the declared tiers. The configured RateSchedule has a nullable effective_from field; the default does not establish an effective date. The official COWD website (https://cowd.gov.ph/) was checked, but an authoritative tariff document and effective date could not be independently confirmed. The in-repository tariff comment and table in billing/services.py are the source for the values used in the independent arithmetic calculation. Thus, the reported formula comparison does not establish that the schedule was legally applicable for any tested billing period.

## Mobile application

TypeScript validation and Expo web export passed. No mobile test script is defined in package.json. The Android emulator reported by adb was offline (`emulator-5562 offline`); no usable emulator or physical device was available. Mobile login, dashboard interactions, history charts, billing, alert interactions, navigation, device-offline display, screenshots and dashboard UI update latency are therefore unexecuted. Source review is not counted as runtime functionality testing. Push notifications are not supported by Expo web in the build output.

## Authentication and session limitation

JWT authentication, registration, login, refresh, authorization and household scoping are tested by the actual API. The mobile app clears locally stored tokens on logout, but the backend has no logout/revocation route and SimpleJWT is not configured for token blacklisting. Previously issued access tokens remain usable until expiry if copied before local logout; this behavior is recorded as a limitation, not as server-side logout.

## Reproduction

From `aquatrack-backend`, run the isolated evaluation with:

```powershell
.\.venv\Scripts\python.exe manage.py test --verbosity 2
.\.venv\Scripts\python.exe manage.py test experiments.test_final_system_evaluation --verbosity 2
```

The full backend suite should be run first, then the focused evaluation; the latter records regression status from `regression_test_output.txt`. Each Django command creates and destroys an isolated test database. The evaluation loads a copy of `experiments\output\household_2.csv` and writes the result CSV/JSON files. The mobile package has no automated test script. From `aquatrack-mobile`, run `npx tsc --noEmit` and `npx expo export --platform web`. Native runtime tests require an online emulator or connected device.

## Output files

- `functionality_test_results.csv` — executed Django functional and authorization cases.
- `billing_accuracy_results.csv` — independently computed reference bills and deviations.
- `api_performance_results.csv` / `api_raw_measurements.csv` — endpoint summary and request-level timings.
- `mobile_functionality_results.csv` — runtime status, source-only observations and build results.
- `test_environment.json` — runtime, database, CPU and isolation details.
- `evaluation_summary.json` — machine-readable result totals and limitations.
- `regression_test_output.txt` — full Django regression suite output.
- `automated_test_output.txt` — focused evaluation test output.
- `initial_*` — preserved initial results, including the test-harness retrieval failure.
- `system_evaluation_report.md` — this report.

No physical sensor calibration, leak experiment, Raspberry Pi deployment, network/mobile latency, or homeowner usability test is claimed.
