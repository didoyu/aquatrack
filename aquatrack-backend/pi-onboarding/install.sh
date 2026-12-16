#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
systemctl is-active --quiet NetworkManager || { echo 'NetworkManager is required. No changes made.'; exit 1; }
/usr/bin/python3 -c 'import dbus'
if [[ $EUID == 0 ]]; then echo "Run as the intended desktop owner, without sudo."; exit 1; fi
id -u | sudo install -m 0644 /dev/stdin /etc/aquatrack-wifi-owner
sudo install -m 0755 aqua_wifi.py /usr/local/bin/aquatrack-wifi
sudo install -m 0644 aquatrack-wifi.desktop /usr/share/applications/aquatrack-wifi.desktop
echo "Open AquaTrack Wi-Fi from the signed-in Pi desktop."

