"""Opt-in service rollback trial using only a unique, temporary user unit."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from harbor import updates


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_SYSTEMD") != "1" or sys.platform != "linux",
    reason="Requires Linux user systemd and a Python environment outside the checkout",
)
def test_running_rollback(tmp_path):
    subprocess.run(
        ["systemctl", "--user", "show-environment"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    folder = runtime / "systemd" / "user"
    folder.mkdir(parents=True, exist_ok=True)
    unit = folder / ("harbor-test-" + secrets.token_hex(10) + ".service")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    source = Path(__file__).resolve().parents[1] / "harbor"
    for name in ("first", "second", "stalled"):
        app = tmp_path / name
        shutil.copytree(
            source, app / "harbor", ignore=shutil.ignore_patterns("__pycache__")
        )
        if name == "stalled":
            compute = app / "harbor" / "compute.py"
            code = compute.read_text(encoding="utf8")
            pulse = 'app.config["MONITOR_TICK"] += 1'
            assert pulse in code
            compute.write_text(code.replace(pulse, "pass"), encoding="utf8")
        (tmp_path / (name + ".service")).write_text(
            f"[Service]\nWorkingDirectory={app}\nEnvironment=PORT={port}\n"
            f"Environment=HARBOR_HOME={tmp_path}/state\n"
            f"Environment=HARBOR_DOCKER=0 HARBOR_POWER=0 HARBOR_TERMINAL=0 HARBOR_MOUNT= HARBOR_URL=\n"
            f'ExecStart="{sys.executable}" -m harbor\nUMask=0077\n'
        )
    (tmp_path / "broken.service").write_text("[Service]\nExecStart=/bin/false\n")
    # A service that serves once and then dies must also roll back.
    (tmp_path / "unstable.service").write_text(
        (tmp_path / "first.service").read_text() + "RuntimeMaxSec=3s\n"
    )
    script = """
set -eu
. ./deploy/activate.sh
stage=$1
unit=$2
port=$3
previous=$stage/previous.service
systemctl() {
  case "$1" in
    daemon-reload) command systemctl --user daemon-reload ;;
    restart) command systemctl --user restart "${unit##*/}" ;;
    is-active) command systemctl --user is-active --quiet "${unit##*/}" ;;
    *) exit 2 ;;
  esac
}
switch_release "$stage/first.service"
switch_release "$stage/second.service"
if switch_release "$stage/stalled.service"; then exit 1; fi
cmp "$unit" "$stage/second.service"
if switch_release "$stage/unstable.service"; then exit 1; fi
cmp "$unit" "$stage/second.service"
if switch_release "$stage/broken.service"; then exit 1; fi
cmp "$unit" "$stage/second.service"
healthy
switch_release "$previous"
cmp "$unit" "$stage/first.service"
healthy
"""
    try:
        subprocess.run(
            ["sh", "-c", script, "test", str(tmp_path), str(unit), str(port)],
            cwd=source.parent,
            check=True,
            timeout=240,
        )

        def user(args, **options):
            return subprocess.run(["systemctl", "--user", *args[1:-1], unit.name], **options)

        # The update helper must judge the running service, not an exit code.
        service = updates.Service(port, unit, user)
        assert service.kept() == "unchanged"
        user(["systemctl", "restart", "harbor"], check=True)
        assert service.kept() == "restored"
        user(["systemctl", "stop", "harbor"], check=True)
        assert service.kept() == ""
    finally:
        subprocess.run(["systemctl", "--user", "stop", unit.name], check=False)
        unit.unlink(missing_ok=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
