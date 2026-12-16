#!/bin/sh
# Invoked by install.sh after staging a complete release. The unit pins its venv.
activate() {
  install -m 644 "$1" "$unit.next" &&
    mv -f "$unit.next" "$unit" &&
    systemctl daemon-reload &&
    systemctl restart harbor &&
    healthy
}

healthy() {
  for delay in 1 1 2 2 3; do
    sleep "$delay"
    if systemctl is-active --quiet harbor &&
      python3 -c 'import sys,json,urllib.request as u
url="http://127.0.0.1:"+str(int(sys.argv[1]))+"/api/v1/status"
with u.build_opener(u.ProxyHandler({})).open(url,timeout=3) as r:
    assert isinstance(json.load(r)["setup"],bool)' "$port" 2>/dev/null; then
      return 0
    fi
  done
  return 1
}

switch_release() {
  if [ -f "$unit" ]; then
    install -m 600 "$unit" "$stage/before.service" || return 1
  fi
  if activate "$1"; then
    if [ -f "$stage/before.service" ]; then
      install -m 600 "$stage/before.service" "$previous" || return 1
    fi
    return 0
  fi
  echo "Harbor failed its startup check." >&2
  if [ -f "$stage/before.service" ]; then
    if activate "$stage/before.service"; then
      echo "Previous service restored." >&2
    else
      echo "Previous service also failed. Check journalctl -u harbor." >&2
    fi
  fi
  return 1
}
