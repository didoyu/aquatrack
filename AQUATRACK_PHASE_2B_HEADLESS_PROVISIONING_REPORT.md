# AquaTrack Phase 2B — headless hub provisioning

**Status: implemented locally, software checks passed, production deployment not approved.** No physical Raspberry Pi or ESP32 tests were performed in this phase. No network on the Pi was touched. No service was installed, no firmware was flashed and no APK was built.

## What the homeowner needs

A phone with Wi-Fi and a browser, the hub, its private setup label, and the home network credentials. Normal first use does not require the AquaTrack app, a phone hotspot, a monitor, a keyboard, SSH or a laptop. For an on-demand change while already connected, the phone must support a configurable personal hotspot name. An offline alternative is described below.

### First setup

1. Power the hub. If Ethernet is plugged in and working, the hub is already available on that LAN. Skip hub setup unless you specifically want Wi-Fi too. If there is no working saved connection, wait about two minutes after the hub has started.
2. In the phone's Wi-Fi settings choose the exact **AquaTrack-Hub-…** name on the **hub** label. Use the label's Wi-Fi password. Stay connected if the phone says “No internet.” This network intentionally has no internet service.
3. Enter **http://192.168.77.1/** in the browser address bar. Use HTTP and the numeric address. There is no automatic redirect. If necessary temporarily turn off auto-switch to mobile data, a VPN or a proxy that prevents local access. Never enter your home password on a different page.
4. Enter the hub owner code, the exact home Wi-Fi name including spaces and capitalization, and the home Wi-Fi password. Tap **Connect hub**. The owner code and setup Wi-Fi password are different. Use a trusted WPA2-Personal network with DHCP, a 1–32 byte name and an 8–63 character printable ASCII password.
5. The hub closes setup Wi-Fi while trying the new network. A disappearing page is expected. Acknowledgment means the hub received the request. Allow about a minute, then reconnect the phone to the home network. Check **http://aquatrack.local:8000/api/health/** if desired. A healthy response identifies service aquatrack with status ok. The existing private-IP fallback remains available.
6. Set up the sensor separately using its **AquaTrack-…** sensor label and **http://192.168.4.1/**. Enter the same home network and, only if required, the Pi's private IPv4 address. The sensor and hub labels are not interchangeable.
7. Return the phone to household Wi-Fi. When the standalone Android app is released, install the approved app, grant local access, open AquaTrack, sign in and verify that the latest reading advances. Phase 2B adds no dependency on Metro or Expo Go.

### Change networks without disconnecting the old router

1. Pick one unused **AT-…** phone hotspot name from the private hub label. Do not broadcast the hub password, owner code or home password. Write down your phone's current hotspot name.
2. Temporarily set your phone's personal hotspot name to the exact one-use name. On phones where the device name controls the hotspot name, change the device name temporarily. Keep your personal hotspot password enabled. Use 2.4 GHz compatibility if available.
3. Turn on the phone hotspot near the hub for about two minutes. The hub checks NetworkManager's scan cache at one-minute intervals while already connected and requests a fresh scan. The hub never joins the phone's network. The name is a single-use request to open setup, not authorization to submit settings.
4. Turn off the phone hotspot, restore its original name and look for the secured AquaTrack Hub network. Cross off the activation name. Join the hub using the normal setup label, open the same browser address and repeat steps 4–7 above. If the previous setup attempt just ended, wait at least two minutes before trying another code.
5. An intentional setup session can interrupt the old Wi-Fi link for up to the setup window. Ethernet remains available. To cancel, close the page and wait for the window to expire. The hub attempts to restore the saved network.

A phone cannot reliably host a personal hotspot and join the hub AP simultaneously. The two operations are sequential. If that same phone is the intended household hotspot, restore its usual name and turn it back on immediately after submitting the home credentials. A second phone or normal router is more reliable for that topology.

### Failed setup and recovery

- **No setup network:** Check for a working saved Wi-Fi or Ethernet connection. When either works, automatic setup stays closed. Wait for the two-minute grace or cooldown. If the old router is available use the one-use procedure. If your phone cannot rename a hotspot or the eight names are exhausted, temporarily make the previous Wi-Fi unavailable to this hub and unplug its Ethernet cable locally if present. Wait for automatic setup. Restore the target router before submitting the new details.
- **Page unavailable:** Stay on the hub Wi-Fi, use the exact numeric URL, and reopen it in a normal browser. The window lasts five minutes. Reload after a stale-page error. An invalid owner code or malformed credentials do not initiate a station change. Eight rejected broker submissions end the window.
- **Incorrect home password:** Check whether the hub returned to the previous network. If so, use a fresh activation name to try again. If still offline, setup returns after the cooldown and offline grace, which can overlap. The hub retains previously saved profiles.
- **Ethernet arrives during automatic setup:** The page closes and the hub prefers the usable wired link. With a deliberate one-use request you can configure Wi-Fi while keeping Ethernet connected.
- **Persistent failure:** Use Ethernet and the existing desktop recovery launcher if available. Ask the installer to review radio support, regional Wi-Fi configuration, local firewall rules, subnet conflicts or the private label. Do not send passwords or a label photo to support.

## Architecture

The existing desktop launcher uses NetworkManager's D-Bus API. It tests a memory-only station profile, checks for activation and a private IPv4 address, saves successful settings and cleans up failed trials. Its signed-in owner and seat checks remain intact. The headless service imports the existing station logic directly. It never invokes the desktop entry point or bypasses a desktop login to expose desktop functions.

| Component | Role |
|---|---|
| Systemd supervisor | Reads the private label, observes link state, manages the five-minute window and fixed helper processes, authenticates enrollment messages and performs privileged NetworkManager operations. |
| NetworkManager adapter | Requires one Wi-Fi radio. Ethernet devices are observed only. Tests for AP capability and conflicting subnets. Starts an in-memory AP tied to its D-Bus client, explicitly closes the AP and waits before station enrollment. |
| Temporary AP | WPA2-PSK with RSN/CCMP, AP isolation requested, 2.4 GHz, manual 192.168.77.1/24, no default route, IPv6 disabled for this profile, no autoconnect. No shared mode, NAT, DNS forwarding or port forwarding. |
| Temporary DHCP | A separate dnsmasq process scoped to the Wi-Fi radio assigns .10–.40 in the setup subnet for five minutes. DNS, router advertisement via DHCP and lease-file persistence are disabled. It is not a system-wide dnsmasq service. |
| Phone form | A subprocess running as the dedicated non-login aquatrack-form user inherits a pre-bound listener and private Unix sequenced-packet socket. It receives no label file, Django environment, device key or NetworkManager object. No public control socket exists. |
| Profile trial | The profile starts with autoconnect off and persistence set to memory. The existing join function polls up to 45 times at one-second intervals. Only an activated trial with an RFC1918 IPv4 address is saved by NetworkManager Update, with autoconnect priority 100. Existing profiles are not erased. |
| Recovery | On timeout, rejection, cancellation or an exception, terminate the page and DHCP helper, deactivate the specific temporary AP, remove only the dedicated filtering table and attempt to reactivate the saved Wi-Fi profile. If it stays offline, the timer can open another bounded window. |

The supervisor checks every five seconds. Usable means an activated Ethernet or infrastructure Wi-Fi device with a private IPv4 address. It does not probe the public internet or require the Django API to be healthy. Two minutes of continuous unavailability trigger automatic setup. There is a minimum two-minute cooldown between windows and a separate systemd restart limit. A station or AP transition can take additional time. A working local IP does not guarantee the intended SSID is trustworthy, mDNS works, a phone can reach the Pi, or a router permits peer traffic.

### Security and operational controls

- Each hub has an independent random setup SSID suffix, 128-bit random AP password, 80-bit random owner code and eight 96-bit random one-use wake names. The installer prints the label on a private terminal. The file lives under root-only /etc/aquatrack-hub. Reprinting shows the original list, including consumed names. Durable hashed markers under /var/lib/aquatrack-hub prevent reuse. Keep these directories together across upgrades.
- The initial request to switch modes can be observed over the air. Its token is consumed before the radio changes. A leaked unused token can cause a temporary interruption, but cannot join the protected AP or change credentials by itself. Protect and replace a compromised label. A user who has all label secrets can reconfigure the hub.
- A temporary nftables table restricts inbound traffic on the setup radio to DHCP requests and page access from the assigned IPv4 pool. Other inbound traffic and forwarding in both directions on that radio are dropped. The listener is bound to the setup IP and Linux SO_BINDTODEVICE. Other households' LAN interfaces do not receive a setup UI. The setup IP should be reserved for this use. Non-radio interfaces with overlapping addresses block setup.
- The page enforces exact Host and POST Origin, a random 256-bit form nonce, a fixed method/path and content type, a 1,024-byte body limit, exact fields, no duplicate fields, no framing, no third-party resources and no response caching. The privileged controller independently checks the owner code with constant-time comparison and revalidates every SSID and password. Requests, credentials and exception details are not logged by the page. No Wi-Fi password is placed in process arguments.
- The supervisor has no HTTP parser. It runs with a bounded Linux capability set and systemd hardening, uses fixed executables without a shell and validates the NetworkManager interface name before constructing firewall rules. SSIDs and PSKs pass as typed D-Bus data. The broker accepts no interface selection, shell commands, file paths or service operations from the client.
- The browser uses HTTP inside a secured short-lived wireless network. There is no browser certificate or application-layer encryption. WPA2, physical custody of the label and the phone are part of the trust boundary. An adversary with the AP secret and suitable captured traffic may compromise privacy. Avoid shared, untrusted devices. Ordinary NetworkManager system profiles may store credentials on disk with OS access controls. This does not enable full-disk encryption.
- The headless service does not modify Django, ESP32 code, host validation, Avahi, the hostname, PostgreSQL, Gunicorn, scheduled jobs, auth, billing, readings, ML models or existing environment files. Existing firewall rules and services remain separate. The hub setup listener is temporary. Existing production API policy must continue restricting port 8000 to the trusted LAN.

Implementation references: [NetworkManager activation and volatile profiles](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html), [wireless device and scanning](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Device.Wireless.html), [wireless settings](https://networkmanager.dev/docs/api/latest/settings-802-11-wireless.html), [IPv4 settings](https://networkmanager.dev/docs/api/latest/settings-ipv4.html), [dnsmasq options](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html).

## Exact change inventory

All eight files below are new. Existing files were read only. Phase 2's desktop installer, launcher and tests remain in place. Uncommitted work from earlier phases was left intact.

| Path | Purpose |
|---|---|
| aquatrack-backend/pi-onboarding/hub_label.py | Private label generation, validation and single-use activation records |
| aquatrack-backend/pi-onboarding/hub_network.py | NetworkManager radio, link, scan, AP transition and rollback adapter |
| aquatrack-backend/pi-onboarding/hub_control.py | Privileged state machine, restricted IPC, temporary filtering, DHCP and listener lifecycle |
| aquatrack-backend/pi-onboarding/hub_page.py | Unprivileged smartphone UI and HTTP validation |
| aquatrack-backend/pi-onboarding/aquatrack-hub-setup.service | Sandboxed supervisor unit with cleanup hooks |
| aquatrack-backend/pi-onboarding/install-headless.sh | Installer preflight, restricted service identity, files and owner label |
| aquatrack-backend/pi-onboarding/test_headless.py | Host-side HTTP, security, networking and recovery tests |
| AQUATRACK_PHASE_2B_HEADLESS_PROVISIONING_REPORT.md | This implementation and operator report |

## Executed validation

| Check | Actual result | Scope |
|---|---|---|
| Onboarding suites | **28/28 passed**, 23 new plus 5 existing | Windows host, Python, synthetic credentials, no hardware |
| HTTP requests | Passed within the 28 tests | Actual loopback HTTP requests with a simulated setup client source and mock broker. Tested form access, submission, missing or wrong origin/host policy, wrong subnet, bad CSRF value, duplicate/malformed fields, oversize input, no echoed password and response headers |
| Security and persistence | Passed within the 28 tests | Random label separation, malformed labels, durable marker/replay logic in a temporary directory, broker field validation, interface allowlist, blocked firewall startup and static filter assertions |
| Network transitions | Passed within the 28 tests | Fake D-Bus objects and simulated clocks. Trial creation, save after success, failure cleanup, wrong password path, AP shutdown before station activation, timeout, earlier Wi-Fi reactivation, Ethernet return, overlap rejection, short interruptions, cooldown and manual wake |
| Installer | Bash syntax passed | Git for Windows Bash, no installation |
| Relevant Django regressions | **49/49 passed** in 28.864 seconds. Django system check clean | Disposable local PostgreSQL test DB. Accounts, billing, LAN/health, device proof, monitoring, consumption and detection. The existing unconfigured ML household warning appeared. No production DB accessed. |
| Linux and radio tests | **Pending** | WSL unavailable. No real D-Bus, NetworkManager, Wi-Fi scan, AP, device binding, WPA handshake, DHCP, nftables kernel enforcement, service identity, systemd or reboot testing |

No mobile or firmware source changed, so no Android build or firmware compilation was performed for Phase 2B. The previously reported Phase 1 and Phase 2 results do not substitute for physical testing of this service.

Reproduce the host-side checks from the Windows project root:

```powershell
Push-Location aquatrack-backend/pi-onboarding
& 'C:/Program Files/Git/bin/bash.exe' -n install-headless.sh
..\.venv\Scripts\python.exe -B -m unittest test_wifi test_headless
Pop-Location
```

## Future Pi installation — installer only, approval required

Use a local installer console with recovery access. The homeowner will not need the console. Never start or test the radio change from an SSH session. Preserve the working Phase 1 and Phase 2 deployments. No migration, backend install, network-manager switch, sensor flash or network restart is required.

### 1. Transfer and inspect

Copy the entire repository folder **aquatrack-backend/pi-onboarding** to a trusted transfer drive. The installer imports the existing aqua_wifi.py. Do not copy the production .env or firmware headers. Substitute the actual mount path below. Use a new staging directory so no prior deployment is overwritten.

```bash
src="/media/$USER/TRANSFER/pi-onboarding"
stage="$(mktemp -d)"
cp -R "$src/." "$stage/"
cd "$stage"
sed -i 's/\r$//' install-headless.sh aquatrack-hub-setup.service
bash -n install-headless.sh
/usr/bin/python3 -B -m unittest test_wifi test_headless
systemctl is-active NetworkManager aquatrack avahi-daemon postgresql
systemctl is-active aquatrack-periodic.timer
systemctl show aquatrack -p WorkingDirectory -p ExecStart
hostname
nmcli --version
nmcli -f DEVICE,TYPE,STATE device status
nmcli -f WIFI-PROPERTIES.AP device show wlan0
ip -4 address
ip -4 route
iw reg get
/usr/bin/python3 -c 'import dbus, socket; print(socket.SO_BINDTODEVICE)'
command -v nft dnsmasq systemd-analyze
sudo ss -luntp
sudo nft list tables
```

Use the actual Wi-Fi interface name for the diagnostic command if different. The service discovers the single radio automatically. The host tests require desktop test dependencies to be available, but do not import the real D-Bus module during mocked operations.

Target Raspberry Pi OS with systemd, a current NetworkManager supporting volatile activation, D-Bus client binding and AP isolation, one managed AP-capable radio, a correct regulatory country and WPA2 support. Confirm that no existing service owns the relevant HTTP or DHCP bindings and no other configuration manager controls the radio. Do not proceed if the system relies on another Wi-Fi manager, a bridge or an overlapping setup subnet. Verify support for the requested security features on the installed versions. The current package versions on the Pi are unverified.

If necessary, install only missing prerequisites from approved local OS media or a prepopulated package cache. With the required packages already cached:

```bash
sudo apt-get --no-download install python3-dbus dnsmasq-base nftables
```

Do not enable a global dnsmasq service or replace the existing firewall. Review package changes first. No cloud or public service is needed by the setup workflow.

### 2. Install files and protect the label

Run only from the reviewed staging directory after approval:

```bash
sudo bash ./install-headless.sh
```

This checks dependencies and reserved paths, creates the dedicated locked account, installs root-owned code under /opt/aquatrack-hub, prepares private configuration and state directories, installs the unit and runs systemd-analyze verify. It does not start, enable or restart services. Record the printed label privately. Do not redirect it to logs or capture it in support screenshots. Do not expose the typed secret material in the desktop or mobile app.

For an authorized private reprint on the Pi:

```bash
sudo /usr/bin/python3 -IB /opt/aquatrack-hub/hub_label.py
```

The installed files are separate from the existing desktop launcher. If that launcher was installed previously, leave it alone. If it was never installed and the Pi has a desktop, use the original Phase 2 install.sh separately as the intended signed-in desktop owner after checking its destination paths. The headless path does not require that launcher to be installed.

### 3. Enable under controlled conditions

Keep a working Ethernet connection on the bench initially. The supervisor may begin automatic setup after two minutes offline. Confirm the user has approved the radio transition and a local recovery path is available.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now aquatrack-hub-setup.service
systemctl status aquatrack-hub-setup.service --no-pager
sudo journalctl -u aquatrack-hub-setup.service -n 30 --no-pager
curl --max-time 5 -fsS http://127.0.0.1:8000/api/health/
curl --max-time 5 -fsS http://aquatrack.local:8000/api/health/
```

On Ethernet without a wake request there should be no setup AP or port 80 listener from this unit. During an approved setup window inspect locally:

```bash
nmcli -f DEVICE,TYPE,STATE device status
sudo nft list table inet aquatrack_setup
sudo ss -luntp
ps -eo user,comm,args | grep -E 'hub_control|hub_page|dnsmasq'
```

Check the page process runs as aquatrack-form and the dedicated dnsmasq helper is restricted. Confirm the temporary table and helper processes disappear after closure. Use the phone to verify successful setup and authenticated mobile recovery. No secret should appear in arguments, logs or responses. Do not use nmcli --show-secrets for diagnostics.

## Physical acceptance checklist

All items remain open.

- [ ] Verify dependencies, systemd hardening, radio capabilities, country, AP isolation support, valid private label, original desktop recovery and unchanged baseline services.
- [ ] Cold boot offline. Confirm the grace period, correct protected SSID, correct credentials, phone DHCP range and no router/DNS advertisement. Test Android and iPhone no-internet behavior.
- [ ] With a saved network or Ethernet active, confirm no unsolicited setup. Check that a brief interruption and a backend-only restart do not trigger it.
- [ ] Verify online wake from both Wi-Fi and Ethernet. Cross off one code, reboot and confirm it cannot be reused. Confirm unrelated SSIDs have no effect. Check scanning does not destabilize monitoring.
- [ ] Confirm the form and DHCP are unavailable on the normal LAN. From the setup network verify that household hosts, Django, PostgreSQL, SSH and forwarding are inaccessible. Check AP shutdown, guest isolation, no client data in logs and rejection of invalid owner code and cross-origin submissions.
- [ ] Verify five-minute expiry, eight rejected submissions, cooldown, browser cancellation, incorrect password, missing SSID, unavailable DHCP, save failure, recovery to prior Wi-Fi and reopening when still offline.
- [ ] Confirm teardown before station activation on a Pi 4, successful WPA2 association, private IPv4, saved settings across reboot, preference between saved profiles and retained Ethernet connectivity. Check cable insertion during an automatic window.
- [ ] Test service termination and power recovery during setup and a trial. Confirm crash cleanup of the volatile AP, nftables table, sockets, DHCP process and previous Wi-Fi. Check resource use and systemd restart limits.
- [ ] Verify aquatrack.local, Avahi, PostgreSQL, the periodic timer, one Gunicorn process with two threads, device proof, mobile login/session recovery, live readings, dashboard, billing and leak monitoring. Repeat the outstanding 15-minute stability run on household Wi-Fi and a compatible hotspot, including WAN-disconnected operation.
- [ ] Confirm the separate ESP32 physical validation from Phase 2. A working Pi AP does not validate the sensor.

## Rollback

Use an approved local installer session with Ethernet available. Stop only the headless unit, leaving Django, NetworkManager, the Phase 2 desktop launcher and all saved household profiles in place.

```bash
sudo systemctl disable --now aquatrack-hub-setup.service
systemctl is-active NetworkManager aquatrack postgresql avahi-daemon
nmcli -f DEVICE,TYPE,STATE device status
sudo nft list tables
sudo ss -luntp
```

If the setup filtering table remains, verify that the temporary AP has actually stopped. The cleanup command refuses to remove the dedicated table while the radio reports AP mode. Do not flush the system firewall.

```bash
sudo /usr/bin/python3 -EsB /opt/aquatrack-hub/hub_control.py cleanup
```

For an optional full file rollback after verifying the paths were created by this installation, archive the private files under root access and preserve the single-use markers:

```bash
(
  set -eu
  backup="/root/aquatrack-hub-rollback-$(date +%Y%m%d-%H%M%S)"
  sudo mkdir -m 0700 "$backup"
  sudo mv /etc/systemd/system/aquatrack-hub-setup.service "$backup/"
  sudo mv /opt/aquatrack-hub "$backup/code"
  sudo mv /etc/aquatrack-hub "$backup/config"
  sudo mv /var/lib/aquatrack-hub "$backup/state"
  sudo systemctl daemon-reload
)
```

The locked service identity is deliberately retained to avoid UID reuse. A fresh install refuses a conflicting account or reserved path. An installer should restore the archived paths and identity together for reactivation, or review them before a fresh installation. Do not erase the previous saved networks or replay history. To return to a prior household network select it locally using the existing desktop network controls. No database rollback is needed.

## Remaining limitations and decision gate

This is a software implementation for controlled bench testing. It has not proven interoperability with the physical Pi, phones, actual wireless drivers or installed NetworkManager. There is no captive portal interception, household SSID list, support for WPA Enterprise, static-IP-only onboarding or guaranteed automatic wake on every phone. The homeowner types the name. The deliberate wake method depends on scanning and customizable phone hotspot names. Offline recovery and the original desktop option remain. Eight wake names are supplied; further private labels require installer involvement if the offline method is unavailable. Existing notification integrations are unchanged. Standalone Android packaging remains a later task.

Obtain explicit approval before physical installation, then complete and record the hardware checklist before recommending homeowner rollout.

