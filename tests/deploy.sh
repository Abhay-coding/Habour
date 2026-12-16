#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
sh -n deploy/install.sh
. ./deploy/activate.sh
stage=$(mktemp -d)
unit=$stage/current
previous=$stage/previous
systemctl() { return 0; }
healthy() { ! grep -q broken "$unit"; }
echo original > "$unit"
echo upgrade > "$stage/new"
echo broken > "$stage/bad"
switch_release "$stage/new"
grep -qx upgrade "$unit"
grep -qx original "$previous"
if switch_release "$stage/bad"; then exit 1; fi
grep -qx upgrade "$unit"
grep -qx original "$previous"
switch_release "$previous"
grep -qx original "$unit"
grep -qx upgrade "$previous"
echo "Upgrade, failed activation and manual rollback passed"
