#!/bin/sh
# Debian/Ubuntu with Python 3.11+, venv and systemd
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3,11)'
if ! id harbor >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/harbor --shell /usr/sbin/nologin harbor
fi
case "${1:-upgrade}" in
  upgrade|rollback) ;;
  *) echo "Usage: sh deploy/install.sh [upgrade|rollback]"; exit 1 ;;
esac
. ./deploy/activate.sh
unit=/etc/systemd/system/harbor.service
previous=/opt/harbor/previous.service
port=${PORT:-8787}
install -d -m 755 /opt/harbor/releases
exec 9>/opt/harbor/deploy.lock
flock -n 9 || { echo "Another deployment is running"; exit 1; }
stage=$(mktemp -d /opt/harbor/releases/build.XXXXXXXX)
chmod 755 "$stage"
if [ "${1:-}" = rollback ]; then
  [ -f "$previous" ] || { echo "No previous service"; exit 1; }
  switch_release "$previous" if-present
else
  install -d -m 755 "$stage/harbor/static"
  install -m 644 requirements.txt "$stage/"
  install -m 644 harbor/*.py "$stage/harbor/"
  install -m 644 harbor/static/* "$stage/harbor/static/"
  python3 -m venv "$stage/venv"
  "$stage/venv/bin/pip" install -r "$stage/requirements.txt"
  (cd "$stage" && ./venv/bin/python -c 'from harbor.server import create_app')
  sed "s|/opt/harbor|$stage|g" deploy/harbor.service > "$stage/harbor.service"
  switch_release "$stage/harbor.service"
fi
if [ "${1:-}" != rollback ]; then
  for job in harbor-backup harbor-verify; do
    sed "s|/opt/harbor|$stage|g" "deploy/$job.service" > "$stage/$job.service"
    install -m 644 "$stage/$job.service" "deploy/$job.timer" /etc/systemd/system/
  done
  # Installed but not enabled. The owner decides whether Harbor may update itself.
  sed "s|/opt/harbor|$stage|g" deploy/harbor-update.service > "$stage/harbor-update.service"
  install -m 644 "$stage/harbor-update.service" deploy/harbor-update.path /etc/systemd/system/
  systemctl daemon-reload
fi
systemctl enable harbor
echo "Loopback service on port $port. Read the setup code with sudo journalctl -u harbor -n 20."
