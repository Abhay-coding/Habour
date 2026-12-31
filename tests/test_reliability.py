import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from harbor import backup, probe
from tests.test_server import client as client


@pytest.mark.parametrize("scenario", ["same", "setup", "restart", "failure", "valid"])
def test_health_window(monkeypatch, scenario):
    samples = [OSError(), ("new", False), ("new", False), ("new", False)]
    if scenario == "same":
        samples[1] = ("old", False)
    if scenario == "setup":
        samples[1] = ("new", True)
    if scenario == "restart":
        samples[2] = ("different", False)
    if scenario == "failure":
        samples[3] = OSError()

    def read(port):
        value = samples.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(probe, "sample", read)
    if scenario == "valid":
        probe.observe(1234, 3, 0, ("old", False), 1)
        assert not samples
    else:
        with pytest.raises(RuntimeError):
            probe.observe(1234, 3, 0, ("old", False), 1)


@pytest.mark.parametrize(
    "ticks, mode, ok",
    [
        ([0, 1, 2, 3, 4, 5, 6], "required", True),
        ([8] * 7, "required", False),
        ([0, 1, 1, 1, 1, 1, 1], "required", False),
        ([None] * 7, "required", False),
        ([None] * 7, "if-present", True),
        ([8] * 7, "if-present", False),
        ([0, 1, None, None, None, None, None], "if-present", False),
    ],
)
def test_update_probe_requires_recent_monitor_progress(monkeypatch, ticks, mode, ok):
    readings = iter(ticks)
    now = iter(range(0, 20, 2))
    monkeypatch.setattr(probe.time, "monotonic", lambda: next(now))
    monkeypatch.setattr(probe.time, "sleep", lambda _: None)
    monkeypatch.setattr(probe, "read_status", lambda port: ("new", False, next(readings)))
    if ok:
        probe.observe(8787, 7, 2, monitor=mode)
    else:
        with pytest.raises(RuntimeError, match="monitor"):
            probe.observe(8787, 7, 2, monitor=mode)


def test_real_monitor_advances_with_optional_integrations_missing(client, tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = dict(os.environ, PORT=str(port), HARBOR_HOME=str(tmp_path), PATH="",
               HARBOR_DOCKER="0", HARBOR_URL="", HARBOR_MOUNT="")
    with subprocess.Popen([sys.executable, "-m", "harbor"], env=env, stdout=subprocess.DEVNULL) as app:
        try:
            probe.observe(port, 7, 2, retries=10, monitor="required")
            _, setup, tick = probe.read_status(port)
            assert setup is False and tick > 1
        finally:
            app.terminate()
            app.wait(timeout=10)


@pytest.mark.skipif(not shutil.which("sh"), reason="Requires POSIX shell and core utilities")
def test_activation_rolls_back_when_only_the_monitor_stalls(tmp_path):
    shell = subprocess.run(
        ["sh", "-c", "command -v install && command -v mv && command -v grep"],
        capture_output=True, timeout=10,
    )
    if shell.returncode:
        pytest.skip("POSIX shell or core utilities could not run in this environment")
    unit, running = tmp_path / "unit", tmp_path / "running"
    unit.write_text("legacy\n", encoding="ascii")
    running.write_text("legacy 1\n", encoding="ascii")
    for release in ("stalled", "healthy"):
        (tmp_path / release).write_text(release + "\n", encoding="ascii")

    class Status(BaseHTTPRequestHandler):
        count = 0

        def do_GET(self):
            assert self.path == "/api/v1/status"
            release, instance = running.read_text(encoding="ascii").split()
            type(self).count += 1
            self.send_response(200)
            self.send_header("X-Harbor-Instance", instance.zfill(32))
            if release != "legacy":
                self.send_header("X-Harbor-Monitor", str(self.count if release == "healthy" else 1))
            self.end_headers()
            self.wfile.write(b'{"setup":false,"signed":false}')

        def log_message(self, *args):
            pass

    script = """
set -eu
. ./deploy/activate.sh
stage=$1
port=$2
python=$3
unit=$stage/unit
previous=$stage/previous
instance=1
python3() {
  "$python" -c 'import sys; from harbor import probe; probe.time.sleep = lambda _: None; sys.argv = sys.argv[2:]; probe.main()' "$@"
}
systemctl() {
  if [ "$1" = restart ]; then
    instance=$((instance + 1))
    printf '%s %s\n' "$(cat "$unit")" "$instance" > "$stage/running"
  fi
}
if switch_release "$stage/stalled"; then exit 1; fi
grep -qx legacy "$unit"
switch_release "$stage/healthy"
grep -qx healthy "$unit"
if switch_release "$stage/stalled"; then exit 1; fi
grep -qx healthy "$unit"
grep -qx legacy "$previous"
switch_release "$previous" if-present
grep -qx legacy "$unit"
"""
    with HTTPServer(("127.0.0.1", 0), Status) as api:
        thread = threading.Thread(target=api.serve_forever, daemon=True)
        thread.start()
        try:
            result = subprocess.run(
                ["sh", "-c", script, "test", tmp_path.as_posix(), str(api.server_port),
                 Path(sys.executable).as_posix()],
                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=45,
            )
        finally:
            api.shutdown()
            thread.join()
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("background monitor did not advance") == 2
    assert result.stderr.count("Previous service restored.") == 2


def test_rehearsal_checks_initialized_owner(client, tmp_path, monkeypatch):
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    copy = tmp_path / "restore"
    (copy / "Library").mkdir(parents=True)
    state = copy / "state.json"
    state.write_text('{"name":"new"}')
    with pytest.raises(ValueError):
        backup.rehearse(copy)
    account = json.loads((tmp_path / "state.json").read_text())
    account["auth"] = {}
    state.write_text(json.dumps(account))
    backup.rehearse(copy)
    assert client.get("/api/v1/home").status_code == 200
    monkeypatch.setenv("HARBOR_MOUNT", str(tmp_path))
    with pytest.raises(ValueError):
        backup.rehearse(copy)


@pytest.mark.skipif(os.name != "nt", reason="Windows atomic package swap")
@pytest.mark.parametrize("scenario", ["success", "wronghash", "preflight", "rollback"])
def test_windows_replace(tmp_path, scenario):
    # Fake only process execution. File.Replace operates on disposable test bytes.
    installed = tmp_path / "Harbor.exe"
    candidate = tmp_path / "download.exe"
    installed.write_bytes(b"old")
    candidate.write_bytes(b"new")
    result = subprocess.run(
        [
            shutil.which("pwsh") or "powershell.exe",
            "-NoProfile",
            "-Command",
            """
$ErrorActionPreference='Stop'
$global:step=0
function Start-Process {
    $global:step++
    $code = [int](($env:CASE -eq 'rollback' -and $global:step -eq 2) -or
                  ($env:CASE -eq 'preflight' -and $global:step -eq 1))
    $fake = [PSCustomObject]@{ExitCode=$code}
    Add-Member -InputObject $fake -MemberType ScriptMethod -Name WaitForExit -Value {return $true}
    return $fake
}
$hash=(Get-FileHash -LiteralPath $env:CANDIDATE).Hash
if ($env:CASE -eq 'wronghash') { $hash = '0'*64 }
& ./deploy/update-windows.ps1 -Installed $env:INSTALLED -Downloaded $env:CANDIDATE -Version v1.0.0 -Sha256 $hash
""",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        env=dict(
            os.environ,
            CASE=scenario,
            INSTALLED=str(installed),
            CANDIDATE=str(candidate),
        ),
    )
    if scenario == "success":
        assert result.returncode == 0, result.stderr
        assert installed.read_bytes() == b"new"
        assert (
            next(tmp_path.glob("Harbor-update-*/previous.exe")).read_bytes() == b"old"
        )
    else:
        assert result.returncode != 0
        assert installed.read_bytes() == b"old"
        assert {
            "wronghash": "checksum mismatch",
            "preflight": "startup check",
            "rollback": "restored and checked",
        }[scenario] in result.stderr
