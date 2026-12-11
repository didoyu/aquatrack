# AquaTrack

Water flow monitoring system with an ESP32 sensor node, Django backend, and React (Vite) frontend.

## First-Time Setup (After `git clone`)

### Prerequisites
- **Python 3.12+**
- **Node.js 18+** & **npm**
- **Arduino IDE** (for uploading the ESP32 firmware)

### 1. Clone the repository
```bash
git clone https://github.com/didoyu/aquatrack.git
cd aquatrack
```

### 2. Backend Setup (`aquatrack-backend`)
```powershell
cd aquatrack-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```
*(On macOS/Linux, activate with `source .venv/bin/activate` and copy with `cp .env.example .env`.)*
Paste the generated key into `DJANGO_SECRET_KEY` in `.env` and keep `DJANGO_DEBUG=False` before
running migrations:
```bash
python manage.py migrate
cd ..
```

### 3. Frontend Setup (`aquatrack-frontend`)
```bash
cd aquatrack-frontend
npm install
cd ..
```

---

## Quick Start

Run the unified launcher from the repository root:

```bash
node start.mjs
```

Or on Windows, double-click / run:

```bat
start-aquatrack.bat
```

This starts:
- **Backend (Django):** `0.0.0.0:8000` (uses `aquatrack-backend/.venv` if present)
- **Frontend (Vite):** `http://localhost:5173`
- **USB Serial Bridge (Windows):** Automatically reads `COM3` (or the first available COM port) at `115200` baud and forwards readings to `http://127.0.0.1:8000/api/ingest/` if Wi-Fi is unavailable. Close the Arduino IDE Serial Monitor so `COM3` is not busy.

This launcher is for local use on a trusted network only. Do not expose port 8000 through
ngrok, another public tunnel, or router port forwarding. The launcher does not change Windows
firewall rules; firewall restrictions are deferred until deployment.

---

## Things to Manually Change Before Running

### 1. ESP32 Firmware (`esp32/sketch_nov23a/sketch_nov23a.ino`)
Set the Wi-Fi credentials and backend URL in the sketch. Copy
`esp32/sketch_nov23a/aquatrack_config.example.h` to
`esp32/sketch_nov23a/aquatrack_config.h` and put this device's API key in that local file.

- **`WIFI_SSID` / `WIFI_PASSWORD`**: Must match the Wi-Fi network/hotspot your PC and ESP32 are both connected to.
- **`SERVER_URL`**: Set it to `http://<laptop-LAN-IP>:8000`, or configure local DNS so `aquatrack.local` resolves to the laptop running AquaTrack. The backend listens on `0.0.0.0:8000`; firewall restrictions are deferred during local testing.
- **`DEVICE_KEY`**: Register each ESP32 separately and use its unique key in that board's ignored `aquatrack_config.h`. Do not reuse one device's key for another.
- The pressure transmitter is sampled on ESP32 GPIO 34 as a 4–20 mA signal through the 150 Ω shunt. The sketch sends `pressure_level` in PSI with each reading. Set `PRESSURE_MAX_PSI` to the transducer's rated full-scale pressure; it currently uses 100 PSI from the example.

### 2. USB Serial Bridge
On Windows, the USB bridge reads `DEVICE_KEY` from the same ignored `aquatrack_config.h` as the firmware. No separate key update is needed.

### 3. Backend Environment (`aquatrack-backend/.env`)
Check `aquatrack-backend/.env` (copy from `aquatrack-backend/.env.example` if missing):
- Set `DJANGO_DEBUG=False` and put a unique generated key in `DJANGO_SECRET_KEY`; Django refuses to
  start with a missing or short key.
- Set `DB_ENGINE=sqlite` for local development with zero DB setup, or use `postgres` and set `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`.
- `CORS_ALLOWED_ORIGINS` includes `http://localhost:5173,http://127.0.0.1:5173`.
- `DJANGO_ALLOWED_HOSTS` must include the backend's LAN IP and `aquatrack.local` for ESP32 requests.

### 4. Local account and network safety
- Use a unique admin password of at least 12 characters. Change an existing password interactively
  with `python manage.py changepassword <admin-email>`; do not put it in a command or source file.
- `simulate_data` creates a demo homeowner without a usable password. Use simulated data only in a
  disposable local database.
- The backend listens on the LAN for the ESP32. Use a trusted network and do not allow inbound port
  8000 on a Public profile. Firewall restrictions are deferred until deployment; do not use public
  tunnels or port forwarding.
- At deployment, allow inbound port 8000 only on the trusted private network/profile needed by the
  ESP32. This is a scoped allow rule, not a blanket firewall shutdown.
