#!/bin/bash
# Local installer only. Does not activate a service or change radio state.
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID == 0 && -t 0 && -t 1 ]] || { echo 'Run with sudo from a private installer console.'; exit 1; }
systemctl is-active --quiet NetworkManager
/usr/bin/python3 -IB -c 'import dbus, socket; assert hasattr(socket, "SO_BINDTODEVICE")'
for binary in /usr/sbin/dnsmasq /usr/sbin/nft /usr/sbin/useradd; do
  [[ -x $binary ]] || { echo "Missing $binary"; exit 1; }
done
unit=/etc/systemd/system/aquatrack-hub-setup.service
dest=/opt/aquatrack-hub
for path in "$unit" "$dest" /etc/aquatrack-hub /var/lib/aquatrack-hub; do
  [[ ! -e $path && ! -L $path ]] || { echo "Already exists: $path"; exit 1; }
done
if getent passwd aquatrack-form >/dev/null || getent group aquatrack-form >/dev/null; then
  echo 'Reserved web identity already exists'; exit 1
fi
if /usr/sbin/nft list table inet aquatrack_setup >/dev/null 2>&1; then
  echo 'Reserved nftables table already exists'; exit 1
fi
/usr/sbin/useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin aquatrack-form
install -d -m 0755 "$dest"
install -d -m 0700 /etc/aquatrack-hub /var/lib/aquatrack-hub
install -m 0644 aqua_wifi.py hub_network.py hub_control.py hub_page.py hub_label.py "$dest/"
install -m 0644 aquatrack-hub-setup.service "$unit"
systemd-analyze verify "$unit"
/usr/bin/python3 -IB "$dest/hub_label.py"
echo 'Files installed. Store the label privately. Service has not been enabled or started.'

