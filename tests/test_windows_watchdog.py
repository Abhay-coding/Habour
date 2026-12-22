"""Opt-in crash drill for a disposable local instance of the packaged EXE."""

import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from harbor import server, watchdog


@pytest.mark.skipif(
    sys.platform != "win32" or os.getenv("HARBOR_TEST_EXE") != "1",
    reason="Requires a Windows release build and HARBOR_TEST_EXE=1",
)
@pytest.mark.parametrize("freeze", [False, True], ids=["crash", "freeze"])
def test_packaged_recovery(tmp_path, monkeypatch, freeze):
    exe = Path(os.getenv("HARBOR_EXE", "dist/Harbor.exe")).resolve(strict=True)
    for key in list(os.environ):
        if key.startswith("HARBOR_"):
            monkeypatch.delenv(key)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    login = False
    if freeze:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", 8787))
                port = 8787
                login = True
            except OSError:
                pass
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        tmp_path = tmp_path / "Harbor" / "Data"
        tmp_path.mkdir(parents=True)
    app = server.create_app(tmp_path)
    client = app.test_client()
    response = client.post(
        "/api/v1/setup",
        json=dict(
            name="Drill", password=secrets.token_hex(20), code=app.config["SETUP_CODE"]
        ),
        headers={"X-Harbor": "1"},
    )
    assert response.status_code == 200
    headers = {
        "Cookie": response.headers["Set-Cookie"].split(";")[0],
        "X-Harbor": "1",
        "Content-Type": "application/json",
    }
    app.extensions["compute"].db.close()
    source = tmp_path / "Library" / "check.txt"
    source.write_bytes(b"preserve me")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    launcher = subprocess.Popen(
        [str(exe), "--login"] if login else [str(exe), "--server", "--no-browser"],
        env=dict(
            os.environ, HARBOR_HOME=str(tmp_path), PORT=str(port), HARBOR_DOCKER="0"
        ),
        startupinfo=startup,
    )
    root = psutil.Process(launcher.pid)

    def api(body=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request(
                "POST" if body else "GET",
                "/api/v1/compute",
                json.dumps(body) if body else None,
                headers,
            )
            res = conn.getresponse()
            assert res.status == 200
            return json.loads(res.read())
        finally:
            conn.close()

    def ready(attempt):
        until = time.monotonic() + (240 if freeze and attempt else 120)
        seen = set()
        while time.monotonic() < until:
            assert launcher.poll() is None
            for child in root.children(recursive=True):
                try:
                    args = child.cmdline()
                    seen.add(
                        (
                            child.pid,
                            "--desktop-child" in args,
                            Path(child.exe()) == exe,
                            Path(args[-1]).name if args else "",
                        )
                    )
                    if (
                        "--desktop-child" in args
                        and Path(child.exe()) == exe
                        and Path(args[-1]).name == str(attempt)
                        and Path(args[-1]).is_file()
                        and watchdog.healthy(port)
                    ):
                        return child
                except psutil.NoSuchProcess:
                    continue
            time.sleep(0.5)
        pytest.fail(
            f"Launch {attempt} timed out. Processes {seen}, HTTP {watchdog.healthy(port)}, data {[f.name for f in tmp_path.iterdir()]}"
        )

    try:
        first = ready(0)
        assert api()["care"]["watchdog"]
        if freeze:
            first.suspend()
        else:
            first.kill()
        recovered = ready(1)
        assert recovered.pid != first.pid
        assert any("dashboard verified" in e["text"] for e in api()["events"])
        if freeze:
            assert any("unresponsive" in e["text"] for e in api()["events"])
        assert source.read_bytes() == b"preserve me"
        assert api(dict(op="care", enabled=False))["ok"]
        recovered.kill()
        assert launcher.wait(timeout=45) != 0
        assert not watchdog.healthy(port)
    finally:
        if launcher.poll() is None:
            children = root.children(recursive=True)
            for process in children + [root]:
                try:
                    if Path(process.exe()) == exe:
                        process.kill()
                except psutil.NoSuchProcess:
                    pass
            launcher.wait(timeout=10)
