#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
root=$(pwd -P)
user=$(id -un)
[[ $EUID != 0 && $root =~ ^/[A-Za-z0-9_./-]+$ && -f .env && -x .venv/bin/python ]] || {
  echo "Run as the deployment user in a configured backend directory without spaces." >&2
  exit 1
}
sudo apt-get update
sudo apt-get install -y avahi-daemon
.venv/bin/python -m pip install gunicorn
.venv/bin/python manage.py check
old=$(hostname -s)
if [[ $old != aquatrack ]]; then
  sudo hostnamectl set-hostname aquatrack
  sudo sed -i -E "s/^(127\\.0\\.1\\.1[[:space:]]+)$old([[:space:]]|$)/\\1aquatrack\\2/" /etc/hosts
fi
sudo systemctl enable --now avahi-daemon
sudo systemctl restart avahi-daemon
unit=/etc/systemd/system/aquatrack.service
if [[ -f $unit ]]; then
  sudo cp -p "$unit" "$unit.backup-$(date +%Y%m%d%H%M%S)"
fi
sudo tee "$unit" >/dev/null <<UNIT
[Unit]
Description=AquaTrack LAN API
Wants=network-online.target postgresql.service
After=network-online.target postgresql.service
StartLimitIntervalSec=0

[Service]
User=$user
WorkingDirectory=$root
EnvironmentFile=$root/.env
ExecStart=$root/.venv/bin/gunicorn config.wsgi:pi_application --bind 0.0.0.0:8000 --workers 1 --worker-class gthread --threads 2 --timeout 120
Restart=on-failure
RestartSec=5
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable aquatrack.service
sudo systemctl restart aquatrack.service
