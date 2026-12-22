import json
import os
import shutil
import subprocess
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
