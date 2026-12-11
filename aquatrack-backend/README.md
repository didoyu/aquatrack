# AquaTrack Backend (Django + DRF)

Local-first REST API for the AquaTrack capstone: ESP32 sensor ingest, daily/weekly/monthly
consumption summaries, two-stage leak detection (24 h / 48 h), COWD tiered billing forecast,
alerts, device administration, and storage of the ML model comparison results.

> Status: the existing Django workflows and the Phase 2 actual-data anomaly pipeline have been run
> and tested. Phase 2 Isolation Forest is the configurable default and runs in shadow mode.

For Raspberry Pi OS installation, LAN configuration, and boot-time startup, see
[RASPBERRY_PI_SETUP.md](./RASPBERRY_PI_SETUP.md).

## 1. Install (Windows / macOS / Linux)

Install: **Python 3.11+**, **Git**, **VS Code**, and **PostgreSQL**.

```bash
cd aquatrack-backend
python -m venv .venv
# Windows (PowerShell):   .venv\Scripts\Activate.ps1
# Windows (cmd):          .venv\Scripts\activate.bat
# macOS / Linux:          source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Configure

```bash
copy .env.example .env      # Windows   (macOS/Linux: cp .env.example .env)
```
Generate a unique Django key with
`python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`
and paste it into `DJANGO_SECRET_KEY` in `.env`. Keep `DJANGO_DEBUG=False`; Django refuses to start
without a key of at least 50 characters. Also set the PostgreSQL password if using PostgreSQL.

## 3. Create the database tables

Apply the committed migrations, including the Phase 2 prediction table:

```bash
python manage.py migrate
python manage.py createsuperuser          # the only account with admin access
python manage.py seed_defaults            # loads the COWD rate schedule
```

## 4. Configure PostgreSQL

Create a database named `aquatrack` in pgAdmin 4. Set `DB_ENGINE=postgres` and the correct `DB_*`
connection values in `.env` (the default username is `postgres`), then run the migrations above.
To use SQLite instead, change `DB_ENGINE=sqlite` in `.env`.

## 5. Load simulated data and run

```bash
python manage.py simulate_data --days 5 --leak-hours 60 --detect
python manage.py runserver
```

- API docs (Swagger, try requests in the browser): http://127.0.0.1:8000/api/docs/
- Django admin: http://127.0.0.1:8000/admin/

`simulate_data` creates a demo homeowner without a usable password. Use it only with a disposable
development database; it is not a production account.

Only Django superusers can create, update, or delete administrative records and access system logs
or ML evaluations. A user's role label does not grant administrative permissions.
Sign-in is email-based; there is no separate username field. Use an email-format identifier for an
admin account.

`--leak-hours 60` makes each simulated leak last 60 h so you can see Stage 1 (>=24 h) and Stage 2 (>=48 h).
Public registration capitalizes the first letter of first and last names. Passwords require at least
12 characters and have no maximum length. Change an existing admin password interactively with
`python manage.py changepassword <admin-email>`.

## 6. Run the tests

```bash
python manage.py test accounts monitoring detection billing
```
Includes the three billing examples from the paper (10 -> 218.40, 15 -> 371.15, 27 -> 746.85) and the
two-stage leak escalation.

## 7. Periodic job (offline detection, forecast refresh)

```bash
python manage.py run_periodic_tasks
```
Schedule every 5 minutes: cron on the Raspberry Pi, Task Scheduler on Windows.
The dashboard and device API report a device as offline after one minute without a successful
sensor report. The periodic job persists the offline state and creates the offline alert, so keep it
scheduled for alert delivery.

Sensor status is based on fresh telemetry: sensors show online when recent readings arrive, including
zero-flow readings, and faulty when the ESP32 is online but no recent sensor readings arrive. A stale
ESP32 is offline. Three consecutive missing pressure values are marked faulty, while intermittent
missing pressure values are degraded. Online means data is arriving, not that wiring is proven
healthy: flow pulses occur only when water moves, and a disconnected pressure input can look
plausible. Confirm flow with a known-flow test; reliable open-circuit detection needs suitable
hardware diagnostics. System logs record device reconnect/offline events, sensor telemetry/fault
observations, and new homeowner registrations; the admin page refreshes logs every five seconds.

## Local communication and SQL injection protection

AquaTrack currently uses HTTP/JSON REST endpoints for communication. The ESP32 sends readings to
`/api/ingest/readings/`, and the web dashboard refreshes by polling the API (dashboard every 10
seconds; alerts and unread-alert count every 15 seconds). MQTT and WebSockets are not currently
implemented. For the local deployment, run the API on the project computer or Raspberry Pi and
connect the frontend and ESP32 over the local network. This provides periodic updates, not
instantaneous push updates.

Database reads and writes primarily use Django's ORM, which parameterizes user-provided values.
The aggregation service also uses a parameterized raw SQL query; user values are passed separately
from the SQL text. Keep using ORM filters or bound parameters and allow-list any dynamic SQL
identifiers. Never concatenate request values into SQL. A regression test checks that SQL-like input
in a household filter is rejected. No additional SQL-injection package is needed.

## Local-only security

The launcher binds the backend to the LAN so the ESP32 can reach it. Run it only on a trusted
network; do not expose port 8000 through ngrok, another public tunnel, or router port forwarding.
The launcher does not modify Windows firewall rules. Firewall changes are deferred while testing at
another house and until deployment. Before deployment, allow inbound port 8000 only on the trusted
private network/profile needed by the ESP32; this is a scoped rule, not a blanket firewall shutdown.
Keep `DJANGO_DEBUG=False`, use a unique generated `DJANGO_SECRET_KEY`, and use a unique admin
password of at least 12 characters. The Windows firewall is not configured by this project.

## API overview

| Area | Endpoint |
|---|---|
| Auth | `POST /api/auth/register/` `login/` `refresh/`, `GET/PATCH /api/auth/me/`, `POST /api/auth/change-password/` |
| Households | `/api/households/`, `/{id}/dashboard/`, `/{id}/usage/?period=daily|weekly|monthly` |
| Readings | `GET /api/readings/?household=&start=&end=`, `/api/readings/latest/`, `/api/summaries/` |
| Leaks | `/api/leaks/`, `POST /api/leaks/{id}/inspect/` `resolve/` `false-alarm/` |
| Alerts | `/api/alerts/`, `POST /{id}/read/`, `POST read-all/`, `GET unread-count/` |
| Billing | `GET /api/billing/forecast/`, `/calculate/?cubic_meters=27`, `/rates/`, `/forecast/history/` |
| Devices (superuser writes; household-scoped reads) | `/api/devices/`, `POST /{id}/regenerate-key/`, `/api/sensors/`; system logs `/api/logs/` are superuser-only |
| ML study (superuser only) | `/api/ml/evaluations/`, `GET /api/ml/evaluations/comparison/` |
| ESP32 | `POST /api/ingest/readings/`, `POST /api/ingest/heartbeat/` (header `X-Device-Key`) |

Mobile alert notifications are sent to registered Expo push tokens. Homeowners can enable Away Mode through `PATCH /api/auth/me/`; alerts continue as push notifications and are additionally emailed when Away Mode is enabled. Configure SMTP through the `EMAIL_*` settings in `.env` to send real email; the default development backend prints emails to the server console.

Screens in the wireframes map to: Dashboard -> `dashboard/`, Usage History -> `usage/` + `readings/`,
Anomaly Detection -> `leaks/`, Warning Stage 1/2 -> `leaks/{id}` (has `recommended_steps`),
Billing -> `billing/forecast/`.

### ESP32 payload

Register a device as a superuser with `POST /api/devices/` `{ "household": 1, "device_name": "ESP32-01" }`.
The response contains `api_key` **once**. The ESP32 then sends:

```http
POST /api/ingest/readings/
X-Device-Key: <api_key>
Content-Type: application/json

{"timestamp": "2026-06-01T08:00:00+08:00", "flow_rate": 4.2, "water_volume": 1250.5,
 "pressure_level": 36.4, "pressure_pin_voltage_v": 2.2, "pressure_sensor_voltage_v": 3.3,
 "flow_pulse_count": 15, "wifi_rssi_dbm": -55, "uptime_seconds": 12345,
 "sampling_interval": 5, "edge_flag": false}
```
For buffered data after reconnecting, send `{"readings": [ ... up to 1000 ... ]}`. Re-sending is safe
(duplicates are skipped).

Firmware 1.1.0 also reports pressure ADC-pin and reconstructed sensor-output voltage, flow pulses
counted during the sample interval, Wi-Fi RSSI, and ESP32 uptime. These diagnostic fields are
optional so older firmware remains compatible. Voltage values are only as accurate as the configured
divider ratio; zero flow pulses can be normal when no water is flowing.

## How the paper's rules are implemented

| Rule | Where |
|---|---|
| 1 timestamped readings | `monitoring.WaterReading`, `ingest/readings/` |
| 2 daily/weekly/monthly summaries | `monitoring/services/aggregation.py` |
| 3 labelled dataset (0/1) | `WaterReading.leak_label`, `simulate_data`, `export_dataset` |
| 4 Stage 1 at 24 h, Stage 2 at 48 h | `detection/services.py` (`STAGE1_HOURS`, `STAGE2_HOURS` in settings) |
| 5 alert details + inspection checklist | `AlertNotification.data`, `LeakDetection` serializer |
| 6 COWD tiered bill | `billing/services.py`, rates editable in Django admin |
| 7/8 local-only, LAN access | SQLite/PostgreSQL local; add the Pi IP to `DJANGO_ALLOWED_HOSTS` |
| 9 ESP32 edge flag | `edge_flag` -> early-warning alert |
| 11 offline buffering | duplicate-safe batch upload, one-minute live status, and offline alerts in `run_periodic_tasks` |

## Phase 2 actual-data model (shadow-first)

The Phase 2 model uses the artifacts under
`experiments/output/phase2_actual/` and `experiments/output/phase2_actual/training_results/`.
It aggregates five-second readings into one-minute flow/pressure means, allows only the same
short interior pressure interpolation as offline preprocessing, rejects incomplete/gapped windows,
scales each minute once with the training scaler, and scores completed 60-minute windows every
15 minutes. Shadow predictions are stored per household/window and visible to superusers under
**Django admin -> Phase 2 predictions**. They do not set `WaterReading.is_anomalous`, open leak
events, or send homeowner notifications.

First identify the database primary key for the household corresponding to the Household 2 training
data (do not assume that its display name is its primary key):

```bash
python manage.py shell -c "from monitoring.models import Household; print(list(Household.objects.values_list('id', 'name')))"
```

In `.env`, select the Phase 2 profile and leave it in shadow mode:

```dotenv
AQUATRACK_ML_ENABLED=True
AQUATRACK_ML_PROFILE=phase2_actual
AQUATRACK_ML_MODE=shadow
AQUATRACK_PHASE2_MODEL=Isolation Forest
AQUATRACK_ML_HOUSEHOLD_ID=<confirmed database primary key>
```

Ensure these files are present before startup:
`experiments/output/phase2_actual/feature_scaler.joblib`,
`experiments/output/phase2_actual/window_feature_names.json`,
`experiments/output/phase2_actual/training_results/isolation_forest.joblib`, and
`experiments/output/phase2_actual/training_results/anomaly_thresholds.json`.
Then apply migrations and start the API:

```bash
python manage.py migrate
python manage.py runserver
```

The default Isolation Forest uses `-score_samples()` and the saved validation threshold
`0.4865933669085365`. It is limited to the configured household and rejects windows with multiple
sensors, prolonged pressure gaps, missing minute bins, or collection gaps. The 24-hour and 48-hour
alert rules are unchanged; missing data does not count as continuous anomaly time. Shadow predictions
do not open leak events or notify homeowners. The evaluation is synthetic and does not establish
physical leak-detection accuracy; do not switch to `active` until predictions are reviewed against
independently labeled physical leak events.

For active Phase 2 events, scored anomalous and normal predictions use the same `window_end`
timestamp when measuring persistence and the configured normal-reading grace period. Insufficient
or missing windows do not advance or resolve an event.

The trained Dense Autoencoder and One-Class SVM are retained. For a Phase 2 model comparison or
rollback, change `AQUATRACK_PHASE2_MODEL` to `Dense Autoencoder` or `One-Class SVM` and restart the
API. Each model uses its matching saved threshold and has a separate prediction version. The default
must remain in shadow mode while these alternatives are reviewed.

### Rollback

Set `AQUATRACK_ML_PROFILE=legacy` and restart the API to restore the previous model/artifact loader.
To roll back only the Phase 2 selection, set `AQUATRACK_PHASE2_MODEL=One-Class SVM` and restart.
Set `AQUATRACK_ML_ENABLED=False` to disable ML inference entirely while retaining existing
ESP32/rule behavior. The Phase 2 model does not overwrite the legacy model files.

### Test the integration

```bash
python manage.py test detection.test_phase2_inference detection.tests
python manage.py test accounts monitoring detection billing
python manage.py test detection.test_final_alert_evaluation
```

The tests cover model/scaler/feature-order loading, offline/live feature parity, score convention,
shadow isolation, 15-minute window de-duplication, insufficient/missing data, collection gaps,
database association, rollback selection, and the existing 24/48-hour alert stages. They do not
establish household leak-detection accuracy.

The final alert evaluation uses an isolated Django test database and suppresses notification
delivery. It writes deterministic accelerated-time scenarios and a frozen-model synthetic replay
under `experiments/output/phase2_actual/final_alert_evaluation/`; functional test pass rates are not
physical leak-detection accuracy.

Run the integration parity and host benchmark from the backend directory:

```bash
python -m experiments.benchmark_phase2_integration
```

The command compares Django scoring against the frozen synthetic-evaluation outputs and writes
latency/resource measurements to `experiments/output/phase2_actual/integration_results/`.
Raspberry Pi benchmarking requires access to the target hardware and is not implied by host results.
