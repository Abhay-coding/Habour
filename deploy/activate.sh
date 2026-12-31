#!/bin/sh
# Invoked by install.sh after staging a complete release. The unit pins its venv.
activate() {
  old_instance=$(python3 -m harbor.probe --port "$port" --capture) || return 1
  install -m 644 "$1" "$unit.next" &&
    mv -f "$unit.next" "$unit" &&
    systemctl daemon-reload &&
    systemctl restart harbor &&
    healthy "$old_instance" "${2:-required}"
}

healthy() {
  python3 -m harbor.probe --port "$port" --startup --previous "${1:-}" \
    --checks 7 --monitor "${2:-if-present}" &&
    systemctl is-active --quiet harbor
}

switch_release() {
  if [ -f "$unit" ]; then
    install -m 600 "$unit" "$stage/before.service" || return 1
  fi
  if activate "$1" "${2:-required}"; then
    if [ -f "$stage/before.service" ]; then
      install -m 600 "$stage/before.service" "$previous" || return 1
    fi
    return 0
  fi
  echo "Harbor failed its startup check." >&2
  if [ -f "$stage/before.service" ]; then
    if activate "$stage/before.service" if-present; then
      echo "Previous service restored." >&2
    else
      echo "Previous service also failed. Check journalctl -u harbor." >&2
    fi
  fi
  return 1
}
