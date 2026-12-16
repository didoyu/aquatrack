# AquaTrack Backend on Raspberry Pi OS

This guide deploys the Django API on a Raspberry Pi running **64-bit Raspberry Pi OS**. The Pi hosts the API for the ESP32 and mobile/web clients on the same trusted LAN. It does not install or host the frontend.

## Project-specific notes

- The API is Django REST Framework and listens on TCP port `8000`.
- The ESP32 sends readings to `POST /api/ingest/readings/` and heartbeats to `POST /api/ingest/heartbeat/`.
- The existing `start.mjs` launcher is for the Windows development computer; its USB serial bridge is Windows-specific. On the Pi, use the ESP32's Wi-Fi connection and run the backend as a Linux `systemd` service.
- Raspberry Pi OS does not run Windows `.bat` files. The `systemd` service below starts the backend immediately and automatically at boot.
- SQLite is the simplest database for a single local Pi. Django is configured for PostgreSQL by default, so set `DB_ENGINE=sqlite` unless PostgreSQL is intentionally installed.
- The default Phase 2 Isolation Forest runs in **shadow mode**. Raspberry Pi performance has not yet been benchmarked; keep shadow mode until physical-device testing validates it.

## 1. Check the Pi and install OS packages

Use 64-bit Raspberry Pi OS and Python 3.11 or newer. Check the architecture and Python version:

```bash
uname -m
python3 --version
```

For a 64-bit OS, `uname -m` should report `aarch64`. Install Git, Python's virtual-environment/build tools, and OpenBLAS:

```bash
sudo apt update
sudo apt install -y git curl python3 python3-venv python3-pip python3-dev build-essential libopenblas-dev
```

The backend requirements include NumPy, pandas, SciPy, scikit-learn, and TensorFlow. Installation can take a while. If pip reports that a dependency has no compatible wheel, confirm that the Pi OS is 64-bit and the Python version is supported; do not install an unofficial wheel.

## 2. Get the project and install Python dependencies

Clone the repository (authenticate with GitHub if the repository is private):

```bash
cd ~
git clone https://github.com/didoyu/aquatrack.git
cd ~/aquatrack/aquatrack-backend
```

Create an isolated environment and install the backend packages plus Gunicorn, the WSGI server used by the boot service:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip wheel
python -m pip install -r requirements.txt
python -m pip install gunicorn
```

Do not install project packages with `sudo pip`.

The checked-in Phase 2 model files required by the default configuration should be present after cloning:

- `experiments/output/phase2_actual/training_results/isolation_forest.joblib`
- `experiments/output/phase2_actual/training_results/model_configurations.json`
- `experiments/output/phase2_actual/training_results/anomaly_thresholds.json`
- `experiments/output/phase2_actual/feature_scaler.joblib`
- `experiments/output/phase2_actual/window_feature_names.json`

## 3. Configure the environment and database

Create the local environment file and generate a unique Django secret key:

```bash
cp .env.example .env
python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())'
```

Edit `.env`. At minimum, set:

```dotenv
DJANGO_SECRET_KEY=<paste-the-generated-key>
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,<PI_LAN_IP>

DB_ENGINE=sqlite

CORS_ALLOWED_ORIGINS=http://<FRONTEND_HOST>:5173

EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend

AQUATRACK_ML_PROFILE=phase2_actual
AQUATRACK_ML_MODE=shadow
AQUATRACK_PHASE2_MODEL=Isolation Forest
```

Replace the placeholders; do not include angle brackets in the values. Add any additional frontend origins as comma-separated values. For example, include `http://localhost:5173` only if a browser frontend is actually served there. Native mobile requests do not use browser CORS.

Leave `AQUATRACK_ML_HOUSEHOLD_ID` unset until the real household ID is confirmed. The integration report records that the local Phase 2 household ID was not configured and Raspberry Pi benchmarking is pending. Do not change ML mode to `active` based only on the synthetic evaluation.

The example `.env` contains placeholder SMTP settings. Until real SMTP credentials are configured, use the console email backend shown above so alert email attempts do not target the example server. Protect the file:

```bash
chmod 600 .env
```

If PostgreSQL is required instead of SQLite, install and configure PostgreSQL separately, create the `aquatrack` database and an application database user, then set `DB_ENGINE=postgres` and the real `DB_*` values in `.env`. Do not use the PostgreSQL superuser password as the application's database password.

## 4. Initialize the database

With the virtual environment active and `.env` configured:

```bash
python manage.py check
python manage.py migrate
python manage.py seed_defaults
python manage.py createsuperuser
```

Use a unique administrator password. `seed_defaults` loads the COWD rate schedule. Keep the SQLite database file (`db.sqlite3`) and `.env` on persistent Pi storage and include them in your backup plan; do not overwrite either during code updates.

## 5. Create the backend boot service

Find the Pi login name with `whoami`. In the unit below, replace every `pi` in the home-directory paths and `User=` with that account name. If the project was cloned elsewhere, update all paths to match.

Create `/etc/systemd/system/aquatrack.service`:

```ini
[Unit]
Description=AquaTrack Django API
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/aquatrack/aquatrack-backend
EnvironmentFile=/home/pi/aquatrack/aquatrack-backend/.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/home/pi/aquatrack/aquatrack-backend/.venv/bin/gunicorn config.wsgi:pi_application --bind 0.0.0.0:8000 --workers 1 --worker-class gthread --threads 2 --timeout 120 --access-logfile - --error-logfile -
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable the service so it starts now and on every Pi boot:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now aquatrack.service
sudo systemctl status aquatrack.service
```

View logs with:

```bash
sudo journalctl -u aquatrack.service -f
```

One process shares the loaded models. The Pi WSGI entry point serializes application work while allowing a second thread to answer health probes. Both threads can still be occupied during bursts. Verify the active unit and query version after deployment:

```bash
systemctl show aquatrack -p WorkingDirectory -p ExecStart
.venv/bin/python manage.py shell -c "from monitoring.services import aggregation as a; print(a.__file__, hasattr(a, 'liters_since'))"
curl -fsS --max-time 5 http://127.0.0.1:8000/api/health/
```

## 6. Schedule the periodic backend tasks

The backend's `run_periodic_tasks` command marks devices offline, reevaluates open leak events, and refreshes billing forecasts. It must run every five minutes. Create `/etc/systemd/system/aquatrack-periodic.service`, replacing `pi` and the paths as above:

```ini
[Unit]
Description=AquaTrack periodic backend tasks
After=network-online.target aquatrack.service

[Service]
Type=oneshot
User=pi
WorkingDirectory=/home/pi/aquatrack/aquatrack-backend
EnvironmentFile=/home/pi/aquatrack/aquatrack-backend/.env
ExecStart=/home/pi/aquatrack/aquatrack-backend/.venv/bin/python manage.py run_periodic_tasks
```

Create `/etc/systemd/system/aquatrack-periodic.timer`:

```ini
[Unit]
Description=Run AquaTrack periodic tasks every five minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
Unit=aquatrack-periodic.service

[Install]
WantedBy=timers.target
```

Enable and verify the timer:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now aquatrack-periodic.timer
systemctl list-timers aquatrack-periodic.timer
sudo journalctl -u aquatrack-periodic.service
```

## 7. Connect the ESP32 and clients

Reserve a stable private LAN address for the Pi in the router. In `esp32/sketch_nov23a/aquatrack_config.h`, set:

```cpp
const char* SERVER_URL = "http://<PI_LAN_IP>:8000";
```

The firmware appends `/api/ingest/readings/` and `/api/ingest/heartbeat/` itself. Set the ESP32 Wi-Fi credentials for the same trusted network as the Pi. Register the device in AquaTrack and configure its device key in the firmware as required by the existing ESP32 setup.

Point clients at the Pi API:

- Mobile `.env.local`: `EXPO_PUBLIC_API_URL=http://<PI_LAN_IP>:8000/api`
- Web frontend `.env`: `VITE_API_URL=http://<PI_LAN_IP>:8000/api`

Add the web frontend's exact origin (scheme, hostname, and port, without a path) to `CORS_ALLOWED_ORIGINS`. The API is bound to the LAN, so keep port `8000` restricted to the trusted private network. Do not configure router port forwarding or a public tunnel.

From another device on that LAN, verify the API:

```bash
curl http://<PI_LAN_IP>:8000/api/health/
```

Expected response:

```json
{"status":"ok","service":"aquatrack"}
```

## 8. Updating the backend

After pulling code updates, run migrations and restart the service:

```bash
cd ~/aquatrack
git pull
cd aquatrack-backend
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
sudo systemctl restart aquatrack.service
```

Do not replace `.env` or `db.sqlite3` when updating the source.
