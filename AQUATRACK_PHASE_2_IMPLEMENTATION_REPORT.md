# AquaTrack Phase 2 implementation report

**Status — software implemented and compiled. Physical acceptance and production approval are pending.** No board was attached. No SSH, production networking action, service restart, firmware upload, database migration, model change, APK build or distribution was performed. Phase 1 changes in the working tree were retained.

## Starting point and audit

The owner reports working Pi hostname and private-IP connections on household Wi-Fi and an iPhone hotspot, stable optimized aggregation, automatic startup of PostgreSQL, Avahi and the two-thread Gunicorn Pi entry point, and session-preserving mobile recovery after reboot. These are supplied Phase 1 observations. The formal 15-minute sustained test is outstanding.

The real Arduino sketch is `esp32/sketch_nov23a/sketch_nov23a.ino`. Arduino IDE's local build cache for that sketch identifies the ESP32 Dev Module target `esp32:esp32:esp32`. The installed Espressif Arduino platform is 3.3.3. This establishes a build target, not the physical module revision. The old 1.1.0 firmware included an ignored private `aquatrack_config.h` with compiled Wi-Fi settings, fixed private server URL and device key. It used station mode, automatic reconnection, a reconnect nudge every 20 seconds, synchronous HTTP, and a heartbeat on connection. Failed uploads retained one in-memory aggregate. Disconnected attempts were rescheduled after roughly two seconds. There was no persistent per-reading history. The private header was neither edited nor copied into the software test build. Do not publish it.

| Existing hardware or behavior | Preserved value |
|---|---|
| Flow | GPIO 27, INPUT_PULLUP, falling-edge ISR, critical-section pulse count, calibration 7.5 Hz per L/min |
| Pressure | GPIO 34 input, 12-bit ADC, ADC_11db, 20 millivolt samples with 5 ms spacing |
| Conversion | Divider 1.5, sensor 0.5–4.5 V mapped to 0–1.6 MPa, 145.0377 PSI/MPa. Outside 0.1–4.9 V sends null PSI |
| Indicator | GPIO 2 indicates associated Wi-Fi, not verified uploads |
| Timing | 1,000 ms flow window using measured elapsed time, 5,000 ms pressure/upload cadence, 115200 serial |
| Consumption | Cumulative RAM liters since boot, elapsed window average flow and pulse totals, minimum 1 and maximum 3,600 reported seconds |
| Device API | HTTP port 8000. Existing X-Device-Key authentication. POST /api/ingest/heartbeat/ with firmware_version and POST /api/ingest/readings/ with a single JSON reading |
| Reading fields | flow_rate, water_volume, pressure_level, pressure_pin_voltage_v, pressure_sensor_voltage_v, flow_pulse_count, wifi_rssi_dbm, uptime_seconds, sampling_interval, edge_flag |

The repository Pi installer sets the hostname and Avahi and retains one Gunicorn gthread worker, two threads and config.wsgi:pi_application. No homeowner NetworkManager enrollment profile was found in those setup files. The live Pi radio, desktop, NetworkManager version, profiles, PolicyKit rules, Ethernet routes and automatic login settings could not be inspected without accessing the device. None were assumed verified.

## Change inventory

Paths are relative to the repository root. These are Phase 2 changes only.

| File | Action and purpose |
|---|---|
| esp32/sketch_nov23a/sketch_nov23a.ino | Modified. Firmware 1.2.0, sampling and network task handoff |
| esp32/sketch_nov23a/aquatrack_config.example.h | Modified. Device registration key only |
| esp32/sketch_nov23a/NetworkPolicy.h | Added. Validation, bounded snapshot, record storage, fallback and retry policy |
| esp32/sketch_nov23a/PortableNetwork.h | Added. Setup AP, NVS, station recovery, discovery, proof and HTTP worker |
| esp32/network_policy_test.cpp | Added. Native host assertions using the firmware policy header |
| esp32/setup_label.py | Added. Installer-only label derivation |
| aquatrack-backend/monitoring/urls.py | Modified. Additional local proof route |
| aquatrack-backend/monitoring/hub_proof.py | Added. Challenge validation using the existing device verifier |
| aquatrack-backend/monitoring/test_hub_proof.py | Added. Proof and auth regression coverage |
| aquatrack-backend/pi-onboarding/aqua_wifi.py | Added. Local owner Wi-Fi enrollment using the system bus |
| aquatrack-backend/pi-onboarding/aquatrack-wifi.desktop | Added. Pi desktop menu entry |
| aquatrack-backend/pi-onboarding/install.sh | Added. Local installer with NetworkManager preflight |
| aquatrack-backend/pi-onboarding/test_wifi.py | Added. Simulated session and enrollment tests |
| AQUATRACK_PHASE_2_IMPLEMENTATION_REPORT.md | Added. This report |

No mobile, ESP32 GPIO, Django model, migration, environment, billing, ML, leak threshold, consumption SQL, periodic timer, Gunicorn unit or Phase 1 discovery changes. No new Arduino Library Manager packages or pip/npm requirements. The build uses the ESP32 core's WiFi, WebServer, HTTPClient, ESPmDNS, Preferences, FreeRTOS, ESP random, mbedTLS and cJSON support. The Pi launcher needs system Python 3, python3-dbus, systemd-logind, NetworkManager with AddAndActivateConnection2, and authorization to manage system Wi-Fi profiles. Python label generation uses only the standard library.

## Behavior and security boundaries

### Sensor enrollment and recovery

1. The installer retains the existing randomly generated 43-character registration key and supplies a private printed setup label. The SSID suffix and 20-hex-character AP passphrase are independently derived with domain-separated HMACs. The label cannot be used as an ingest key. Key rotation requires a new firmware registration key and label. Never print the registration key on the label.
2. If no valid versioned profile exists in Preferences namespace `aqua-net`, the device starts a passphrase-protected setup AP for one client. Open **http://192.168.4.1/** manually. The form is limited to the AP-side local IP and exact Host, uses a random form nonce, denies framing and caching, and never echoes stored credentials. There is no internet redirect or requirement for a captive portal popup.
3. Enter a 1–32 byte SSID, 8–63 byte passphrase and optional RFC1918 IPv4 literal. No schemes, hostnames, custom ports, public IPs, open networks or enterprise credentials in the fallback form. Setup uses the standard backend port. The station has 30 seconds to join. Successful association and a checked NVS write close setup. Wi-Fi is saved independently of Pi availability so a restarting hub does not invalidate good credentials.
4. Failed trials keep the last saved record and resume saved-network attempts. The profile is one bounded blob with format and string checks. No periodic credentials or reading writes. Ordinary station reconnects use RAM-based Wi-Fi driver settings. First boot after upgrading old firmware needs enrollment because legacy compiled Wi-Fi settings are intentionally ignored.
5. A saved station retries at 30-second intervals. After about two minutes continuously offline setup becomes available. AP windows last ten minutes, then pause two minutes before retrying while offline. Reconnection closes setup. A brief outage or an unreachable backend alone does not open setup. To change only the fallback when the previous router is still available, temporarily make the old Wi-Fi unavailable to the sensor, open setup, then restore the router before submitting. A trial can change radio channel and interrupt the phone's setup connection.
6. The connection worker first queries the mDNS host aquatrack, then tries a different saved private IP if needed. It validates GET /api/health/ for status ok and service aquatrack. This is hostname resolution, not DNS-SD enumeration. Public answers are rejected. No external DNS service, internet time server or cloud provisioner is required.
7. Before sending the raw device credential, the worker requires GET /api/ingest/proof/ with X-Aqua-Challenge containing a 16-hex verifier prefix, a fresh 128-bit nonce and a probe HMAC. The backend checks at most four matching registered SHA-256 verifiers and returns a differently tagged HMAC. The worker checks that reply, then performs the original authenticated heartbeat. The new endpoint never accepts telemetry or bypasses ingest authentication. Old firmware continues using the existing endpoints. **Install the proof endpoint before flashing 1.2.0.** Missing proof, mismatched key or invalid reply fails closed.
8. The worker rechecks the destination each minute and invalidates it on observed Wi-Fi loss or failed HTTP upload. Discovery retries after 5, 10, 20, 40 and at most 60 seconds. HTTP connect and read timeouts are 1.5 and 3 seconds, mDNS resolution 1.5 seconds. Redirects are disabled. These are operation limits, not an overall deadline for all attempts.
9. Sampling is isolated from HTTP waits by one FreeRTOS task with a 12,288-byte stack and one-slot outbound and result queues. Only one snapshot is outstanding. A successful result subtracts its acknowledged volume and pulses, preserving increments during the request. Failure leaves the aggregate intact. There is no flash telemetry queue, unbounded history, synthetic backfill or deliberate replay of the same packet. The original sensor pressure sampling delay remains. Offline pressure history is not reconstructed.

### Remaining trust assumptions

Use a trusted private household LAN. The proof demonstrates knowledge of a device verifier, but plain HTTP cannot protect an authenticated upload from interception, an active relay, or address reassignment between checks. Device keys remain bearer secrets. The verifier prefix is a stable identifier. Use high-entropy Django-issued keys and restrict the API to the household LAN. Treat the database verifier and firmware binary as sensitive. NVS and flash encryption were not enabled. The setup AP is secured by possession of the label, and its local form is HTTP. No password values or API responses are intentionally logged by the new firmware. Protect the installer console, label, device, local accounts and build caches.

An ambiguous network failure after a database commit cannot give exactly-once delivery with the unchanged server-assigned timestamps. The next aggregate can overlap a previous accepted window. Reset loses unsent RAM and resets the existing cumulative counter. Outages over an hour retain the original sampling_interval cap. Do not run the legacy Windows USB forwarding bridge alongside direct Wi-Fi uploads during acceptance testing. No idempotency protocol or offline timestamp generation was added.

### Pi enrollment

The implementation uses a **local signed-in Pi desktop or console with a screen and keyboard**. No additional network service, setup password website, privileged web daemon, AP or SSH is needed. A headless appliance without a display needs a different onboarding channel before homeowner rollout. The launcher requires an interactive non-root session, the installed owner's UID, active local seat0 and no SSH connection. NetworkManager/PolicyKit remain the authorization boundary. Require password login and screen locking, disable automatic desktop login, and restrict other administrative users. These checks do not override broader permissions already granted by the OS.

Only one Wi-Fi radio is selected by device type. Credentials pass through hidden input and local D-Bus, not shell arguments, environment variables or a new file owned by AquaTrack. A new WPA-PSK profile with automatic IPv4 is tested in memory with autoconnect disabled. After activation and private IPv4 assignment it is persisted using Update with autoconnect priority 100. Failures or the 45-poll timeout attempt to discard only the trial profile and reactivate the previous Wi-Fi profile. Ethernet is never selected for reconfiguration. DHCP, PolicyKit and existing profile priorities can affect results. Previous saved profiles stay available. The previous network cannot be restored if it is out of range. No forced networking restart is performed. Use a trusted WPA2-personal network with a printable ASCII passphrase. Hidden networks, WPA3-only, enterprise Wi-Fi, guest isolation and multiple Wi-Fi adapters are outside the tested design.

NetworkManager API references: [AddAndActivateConnection2](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html) and [connection Update](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Settings.Connection.html).

## Executed software validation

| Check | Result and scope |
|---|---|
| Arduino CLI from installed Arduino IDE, core 3.3.3 | **PASS**. Final clean-source staging used a synthetic 43-character key, the actual updated sketch and its two local headers. 1,030,307 / 1,310,720 bytes program (78%). 49,768 / 327,680 bytes globals (15%), 277,912 remaining before runtime allocations. Heap, task stack headroom and radio behavior require the board. Do not flash the test image. |
| Host C++17 policy executable | **PASS**. Actual shared header compiled with MinGW g++ and assertions executed. Synthetic profiles, failed writes, unchanged writes, simulated reboot, malformed records, invalid IPs, mDNS candidate/fallback ordering, duplicate candidates, retry cap, timer wrap and ACK/failure accounting tested. No physical flash or real mDNS packets. |
| Pi launcher tests | **5/5 passed** on host Python. Address checks, simulated local/remote and owner checks, credential validation, success, failed start, rejection, save failure and timeout recovery with mocks. Installer passed Bash syntax. Linux D-Bus, desktop launching and actual association were not executed. |
| Setup label | Deterministic, distinct synthetic keys, length checks passed. No real label printed. |
| Django | **49/49 passed** in 40.205 s on a unique temporary local PostgreSQL test DB. Django system check clean. Includes new hub proof, malformed token, nonce and role mismatch, changed key, auth enforcement and normal heartbeat. Also accounts, billing, LAN, monitoring, consumption and detection suites. Existing unconfigured ML household warning appeared. No production data used. |
| Static review | Checked private-address policy, AP routing, key handling, API serializers, GPIO, intervals, installer, Pi startup and changed tracked-file whitespace. Git reported only Windows line-ending notices. |
| Mobile | No code changed. No new TypeScript, Expo or APK tests run in this phase. |

Build options from the cached sketch: ESP32 Dev Module, 921600 upload speed, 240 MHz CPU, 80 MHz QIO flash, 4 MB, default partition, PSRAM disabled, loop/events on core 1, debug none, erase flash none, JTAG and Zigbee disabled. Confirm against the actual board before upload.

Reproduce the host tests from the project root with an installed C++17 compiler and Python:

```powershell
$env:Path = "C:\msys64\ucrt64\bin;" + $env:Path
g++ -std=c++17 -Wall -Wextra -static esp32/network_policy_test.cpp -o "$env:TEMP\aqua-policy.exe"
& "$env:TEMP\aqua-policy.exe"
Push-Location aquatrack-backend/pi-onboarding
..\.venv\Scripts\python.exe -B -m unittest test_wifi
Pop-Location
```

For the Django suite use a local PostgreSQL development configuration with permission to create isolated test databases. Do not run against the Pi.

```powershell
cd aquatrack-backend
.\.venv\Scripts\python.exe -B manage.py shell -c "from django.db import connection; import uuid; from django.core.management import call_command; assert connection.vendor=='postgresql' and connection.settings_dict['HOST'] in ['localhost','127.0.0.1','::1']; connection.settings_dict['TEST']['NAME']='test_aqua_'+uuid.uuid4().hex; call_command('test','accounts','billing','config.test_lan','monitoring.test_hub_proof','monitoring.tests','monitoring.test_consumption','detection.tests',verbosity=1)"
```

## Future deployment runbook — requires approval

Use an installer, an offline transfer drive and local Pi console. These commands have not been run on the Pi. Keep the existing production environment, service, data and already-deployed performance fixes. Do not copy the whole development backend or any private headers. Stop on unexpected output or an existing installation conflict.

### 1. Stage only the required changes

From the Windows repository root while Phase 2 changes are uncommitted, replace E: with the transfer drive. The URL patch is deliberately narrow.

```powershell
$stage = 'E:\AquaTrack-Phase2'
New-Item -ItemType Directory -Path $stage -ErrorAction Stop
git diff --output="$stage\routes.patch" HEAD -- aquatrack-backend/monitoring/urls.py
Copy-Item aquatrack-backend/monitoring/hub_proof.py $stage
Copy-Item aquatrack-backend/pi-onboarding $stage -Recurse
```

Check the patch contains only the proof import and route. On the Pi, log into the intended owner's local account. Substitute the mounted folder and actual backend path. Confirm systemd's working directory, current two-thread entry point, login policy, Wi-Fi radio and dependencies. Do not activate a connection from a remote session.

```bash
cd "$HOME/aquatrack/aquatrack-backend"
stage="/media/$USER/TRANSFER/AquaTrack-Phase2"
systemctl show aquatrack -p WorkingDirectory -p ExecStart
systemctl is-active NetworkManager aquatrack postgresql avahi-daemon
systemctl is-active aquatrack-periodic.timer
hostname
nmcli --version
nmcli -f DEVICE,TYPE,STATE device status
nmcli general permissions
loginctl show-session self -p Active -p Remote -p Seat
/usr/bin/python3 -c 'import dbus'
patch --dry-run --forward -p2 < "$stage/routes.patch"
```

If NetworkManager is not the current controller, stop and plan migration separately. Do not switch network managers or restart networking. If only the system Python binding is missing, install the Raspberry Pi OS python3-dbus package from approved local media before proceeding. The launcher uses system Python, not the Django virtual environment.

### 2. Install the proof endpoint and local launcher

Use the same shell with the verified directory and stage variable. Check the new paths are unused first. The backup records only the routing file. Existing services and database schemas require no replacement or migration.

```bash
(
  set -eu
  for file in monitoring/hub_proof.py /usr/local/bin/aquatrack-wifi \
      /usr/share/applications/aquatrack-wifi.desktop /etc/aquatrack-wifi-owner; do
    if [ -e "$file" ]; then echo "Already exists: $file"; exit 1; fi
  done
  backup="$HOME/aquatrack-before-hardware-portability"
  mkdir -m 700 "$backup"
  cp -p monitoring/urls.py "$backup/urls.py"
  patch --dry-run --forward -p2 < "$stage/routes.patch"
  install -m 0644 "$stage/hub_proof.py" monitoring/hub_proof.py
  patch --forward -p2 < "$stage/routes.patch"
  .venv/bin/python manage.py check
  .venv/bin/python manage.py shell -c "from django.urls import resolve; print(resolve('/api/ingest/proof/').func.__name__)"
  sudo systemctl restart aquatrack
  bash "$stage/pi-onboarding/install.sh"
)
```

The installer must run as the owner, with sudo available for installing files. If a removable drive uses Windows line endings, stage a local copy with LF line endings for the shell script first. No deployment step automatically joins Wi-Fi.

After the service settles:

```bash
systemctl is-active aquatrack postgresql avahi-daemon
curl --max-time 5 -fsS http://127.0.0.1:8000/api/health/
curl --max-time 5 -fsS http://aquatrack.local:8000/api/health/
curl --max-time 5 -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/ingest/proof/
```

Expect healthy AquaTrack JSON and **400** for a missing challenge. A 404 indicates a route or running-directory problem. No valid challenge or secret belongs in console history.

### 3. Prepare the sensor and flash only after approval and hardware inspection

* Retain the known-good old firmware and private installer configuration offline. Verify device identity, board, serial port and the existing device registration. Never rotate a working key just to change networks. Use a clean, private build directory to avoid compiling any old SSID or password declarations into the release binary.
* Run the following in a private console from the project root. Choose a new empty directory; protect the directory and any outputs because the compiled application contains the registration key.

```powershell
$sketch = Join-Path $env:LOCALAPPDATA 'AquaTrackInstaller\sketch_nov23a'
New-Item -ItemType Directory -Path $sketch -ErrorAction Stop
Copy-Item esp32/sketch_nov23a/sketch_nov23a.ino,esp32/sketch_nov23a/NetworkPolicy.h,esp32/sketch_nov23a/PortableNetwork.h $sketch
Copy-Item esp32/sketch_nov23a/aquatrack_config.example.h "$sketch\aquatrack_config.h"
notepad "$sketch\aquatrack_config.h"
.\aquatrack-backend\.venv\Scripts\python.exe -B esp32/setup_label.py
```

The installer replaces only the key placeholder in that private copy with the existing device key. Enter the same key at the hidden label-tool prompt. Give the homeowner only the resulting network name, setup password and address. Do not photograph or log the key. No Wi-Fi or Pi IP is compiled into this build.

```powershell
$cli = "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
$config = "$HOME\.arduinoIDE\arduino-cli.yaml"
$fqbn = 'esp32:esp32:esp32:UploadSpeed=921600,CPUFreq=240,FlashFreq=80,FlashMode=qio,FlashSize=4M,PartitionScheme=default,DebugLevel=none,PSRAM=disabled,LoopCore=1,EventsCore=1,EraseFlash=none,JTAGAdapter=default,ZigbeeMode=default'
& $cli core list --config-file $config
& $cli compile --config-file $config --fqbn $fqbn --jobs 4 $sketch
& $cli board list --config-file $config
```

**Stop here until physical deployment approval.** Verify Espressif core 3.3.3, successful compilation, attached hardware and correct port. Close serial monitors and the legacy bridge. The following is a future upload command only:

```powershell
$port = Read-Host 'Verified ESP32 COM port'
& $cli upload --config-file $config --fqbn $fqbn --port $port $sketch
```

Do not enable full flash erase. Normal Wi-Fi changes use the setup UI; they never require these installer steps.

## Proposed homeowner procedure

1. Power the hub and sensor. Keep the supplied sensor label private. Choose a trusted 2.4 GHz compatible network. On a compatible iPhone hotspot enable Maximize Compatibility if necessary. Client isolation may prevent local communication.
2. If the hub already has Ethernet or saved working Wi-Fi, leave it connected. Otherwise sign in on the hub's own screen, open **AquaTrack Wi-Fi** from the desktop's Settings or Network menu, type the exact home network name and hidden password and wait. Note the displayed hub address for fallback. If unsuccessful, check the password and try again. The installer must provide a monitor and keyboard for this version.
3. On the phone join the **AquaTrack-xxxxxx** Wi-Fi printed on the sensor label. Enter the label password, stay connected despite the no-internet message and open **http://192.168.4.1/**. Do not enter credentials into an unexpected network or site.
4. Enter the home network name and its Wi-Fi password. Normally leave the hub IP blank. If the router blocks mDNS, enter the Pi's private IPv4 without a port. Tap **Join Wi-Fi**. The temporary network disappears after success. If still present after 35 seconds reconnect, reopen the page and correct the details. If a setup window expires, wait two minutes for another window.
5. To move house, repeat hub enrollment on the new network. With the old sensor network unavailable for two minutes, repeat sensor setup. If the old network is still in range, temporarily turn off the old hotspot or move out of its range. No new buttons, GPIO wiring or firmware changes are required.
6. Rejoin household Wi-Fi on the phone. Once the future standalone Android app is delivered, install it from the approved installer, open it, allow local access, wait for verified connectivity and sign in. If necessary select the existing manual address option. Confirm the last-reading time advances. The LED alone only indicates Wi-Fi association.

## Physical acceptance checklist — all pending

Use a dedicated test registration and test household for controlled measurements. Never clear production readings. Record board and OS versions, pass/fail, time to recovery and sanitized logs. Do not run two copies of the same device.

- [ ] Confirm module, GPIO wiring, calibration, board flash size, normal boot, stack/heap margin and existing power supply stability. Confirm no extra pin is used.
- [ ] With no saved profile, verify a secured AP, one-client limit, exact label match, host and nonce rejection, no password in serial output and no setup interface reachable through the household LAN.
- [ ] Try malformed fallback, wrong password, unavailable SSID, timeout and valid credentials. Confirm prior working settings survive failed trials. Confirm AP shutdown, NVS persistence after power cycling and no unnecessary writes.
- [ ] Verify short Wi-Fi interruptions do not open setup. Test prolonged loss, closed setup window, automatic return and a second household network. Verify phone hotspot compatibility with a separate setup client.
- [ ] Check mDNS-only discovery, changed DHCP address, blocked multicast with fallback, wrong fallback, fake healthy service lacking the proof, incorrect device key, HTTP redirect, restored server and backend restart. Confirm unauthorized destinations receive no ingest credentials during discovery.
- [ ] Compare flow, PSI, invalid-pressure nulls, pulse counts, 1-second sampling, 5-second normal transmissions, cumulative liters and post-outage aggregate against the previous firmware. Check slow and ambiguous HTTP responses for overlap or missing data.
- [ ] Verify Pi desktop launch as the owner, denial from another account or remote login, wrong password recovery, Ethernet continuity, saved Wi-Fi after reboot, hostname, scheduled tasks, Gunicorn threads and mobile session recovery.
- [ ] Perform the outstanding **15-minute sustained test** with simultaneous sensor traffic, dashboard, Usage, Billing and periodic tasks. Record health latency on localhost and from the phone LAN, PostgreSQL CPU, RAM, service restarts, delivery gaps and connection warnings. Repeat on the hotspot. Confirm no unexplained sign-out or 35-second stall.
- [ ] Test with WAN disconnected and all three devices on the same LAN. Existing notification integrations are unchanged. This work introduces no external provisioning service and does not certify unrelated push features as offline.

## Rollback after an approved installation

1. Keep the proof endpoint available while 1.2.0 devices are operating. If necessary use the verified port and Arduino settings above to upload the archived known-good previous sketch with its original private header or the saved known-good release binary. Do not erase all flash. The old firmware requires its original compiled network settings. The Phase 2 NVS record can remain unused.
2. On the Pi, restore the routing file only if no unrelated edits were made since backup. Compare first. Do not restore a database, change service definitions or remove Wi-Fi profiles during code rollback.

```bash
cd "$HOME/aquatrack/aquatrack-backend"
backup="$HOME/aquatrack-before-hardware-portability"
diff -u "$backup/urls.py" monitoring/urls.py
```

After confirming the only difference is the proof import and path:

```bash
(
  set -eu
  cp -p "$backup/urls.py" monitoring/urls.py
  mv -n monitoring/hub_proof.py "$backup/hub_proof.py"
  .venv/bin/python manage.py check
  sudo systemctl restart aquatrack
)
```

3. If installed by this runbook, move the launcher files into the private backup so the menu can be restored later. Leave earlier system files alone.

```bash
sudo mv -n /usr/share/applications/aquatrack-wifi.desktop "$backup/"
sudo mv -n /usr/local/bin/aquatrack-wifi "$backup/"
sudo mv -n /etc/aquatrack-wifi-owner "$backup/"
curl --max-time 5 -fsS http://127.0.0.1:8000/api/health/
```

Use the Pi desktop's network menu locally to select the previously saved Wi-Fi if desired. Changing the active network can interrupt remote access. Keep Ethernet available. No remote switch is authorized.

## Phase 3 gate

Deployment and physical testing require explicit approval. Verify Pi OS and NetworkManager authorization, sensor enrollment, runtime timing and the sustained test before calling Phase 2 complete. Decide whether the final package includes a display or requires headless Pi enrollment. Test Android LAN permissions, cleartext HTTP handling, hostname resolution, manual fallback and offline startup in the standalone build. Decide how to protect bearer credentials in production and handle the existing external notification dependency. No new service relies on Metro, Expo Go or a development laptop after installation. No APK was built or distributed.
