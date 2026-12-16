#!/bin/sh
# Debian/Ubuntu with Python 3.11+, venv and systemd
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3,11)'
if ! id harbor >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/harbor --shell /usr/sbin/nologin harbor
fi
install -d -m 755 /opt/harbor /opt/harbor/harbor/static
install -m 644 requirements.txt /opt/harbor/
install -m 644 harbor/*.py /opt/harbor/harbor/
install -m 644 harbor/static/* /opt/harbor/harbor/static/
python3 -m venv /opt/harbor/venv
/opt/harbor/venv/bin/pip install -r /opt/harbor/requirements.txt
install -m 644 deploy/harbor.service /etc/systemd/system/harbor.service
systemctl daemon-reload
systemctl enable harbor
systemctl restart harbor
echo "Loopback service on port 8787. Read the setup code with sudo journalctl -u harbor -n 20."
