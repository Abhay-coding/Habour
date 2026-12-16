#!/bin/sh
# Run explicitly on a configured host with a dedicated Tailscale Serve endpoint.
set -eu
port=${PORT:-8787}
case "${1:-}" in
  status) exec tailscale serve status ;;
  stop) exec tailscale serve --https=443 off ;;
  start)
    name=$(tailscale status --json | python3 -c 'import json,sys
state=json.load(sys.stdin)
if state.get("BackendState")!="Running": sys.exit("Connect Tailscale first")
print(state["Self"]["DNSName"].rstrip("."))')
    [ -n "$name" ] && [ "${HARBOR_URL:-}" = "https://$name" ] || {
      echo "Set HARBOR_URL=https://$name in harbor.env, restart Harbor, then pass the same address to this command."
      exit 1
    }
    python3 -c 'import sys,json,urllib.request as u
url="http://127.0.0.1:"+str(int(sys.argv[1]))+"/api/v1/status"
with u.build_opener(u.ProxyHandler({})).open(url,timeout=5) as r:
    if json.load(r).get("setup") is not False: sys.exit("Finish local owner setup first")' "$port"
    exec tailscale serve --bg --https=443 "http://127.0.0.1:$port"
    ;;
  *) echo "Usage: sh deploy/private-access.sh status|start|stop"; exit 1 ;;
esac
