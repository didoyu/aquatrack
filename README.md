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
python manage.py migrate
cd ..
```
*(On macOS/Linux, activate with `source .venv/bin/activate` and copy with `cp .env.example .env`.)*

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

---

## Things to Manually Change Before Running

### 1. ESP32 Firmware (`esp32/sketch_nov23a/sketch_nov23a.ino`)
Set the Wi-Fi credentials and backend URL in the sketch. Copy
`esp32/sketch_nov23a/aquatrack_config.example.h` to
`esp32/sketch_nov23a/aquatrack_config.h` and put this device's API key in that local file.

- **`WIFI_SSID` / `WIFI_PASSWORD`**: Must match the Wi-Fi network/hotspot your PC and ESP32 are both connected to.
- **`SERVER_URL`**: Set all ESP32s to `http://aquatrack.local:8000`. Configure your router's local DNS (or mDNS) so `aquatrack.local` resolves to whichever laptop is running AquaTrack. The backend already listens on `0.0.0.0:8000`; allow inbound port 8000 through the laptop firewall.
- **`DEVICE_KEY`**: Register each ESP32 separately and use its unique key in that board's ignored `aquatrack_config.h`. Do not reuse one device's key for another.
- The pressure transmitter is sampled on ESP32 GPIO 34 as a 4–20 mA signal through the 150 Ω shunt. The sketch sends `pressure_level` in PSI with each reading. Set `PRESSURE_MAX_PSI` to the transducer's rated full-scale pressure; it currently uses 100 PSI from the example.

### 2. USB Serial Bridge Key (`start.mjs`)
If you register a new device key, also update `$key` in `start.mjs`:

```powershell
$key = 'ydwqBbiuvYBzxTwyiEEnI5Ju6sGGayGGBxSsNfJssrc'
```

### 3. Backend Environment (`aquatrack-backend/.env`)
Check `aquatrack-backend/.env` (copy from `aquatrack-backend/.env.example` if missing):
- `DB_ENGINE=sqlite` is configured for local development with zero DB setup; switch to `postgres` and set `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` for PostgreSQL.
- `CORS_ALLOWED_ORIGINS` includes `http://localhost:5173,http://127.0.0.1:5173`.
- `DJANGO_ALLOWED_HOSTS` must include the backend's LAN IP and `aquatrack.local` for ESP32 requests.

### 4. Windows Firewall (if ESP32 gets connection refused / timeout)
- Ensure inbound TCP port `8000` is allowed on your active Windows network profile (e.g., `Public` when connected to a phone hotspot), and that no firewall rule blocks your `.venv` Python executable.
