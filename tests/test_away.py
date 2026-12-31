"""Access away from home, with a stand-in for the Tailscale program."""

import hashlib
import http.client
import json
import subprocess
import sys
import time

import pytest

from harbor import away, wifi
from tests.test_server import client as client
from tests.test_server import password


def wait(check, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if result := check():
            return result
        time.sleep(0.02)
    raise AssertionError("Timed out")

SIGN = "https://login.tailscale.com/a/abc123"
AGREE = "https://login.tailscale.com/f/funnel?node=n1"


class Fake:
    """Acts like Tailscale at each step the test sets up."""

    def __init__(self, backend="Running", installed=True):
        self.backend, self.installed = backend, installed
        self.commands, self.running, self.routes = [], [], {}
        self.funnel = "print('Available on the internet:')"
        self.fail_up = 0

    def path(self):
        return "tailscale.exe" if self.installed else None

    def query(self, *args):
        if args[0] == "serve":
            return self.routes
        return dict(BackendState=self.backend, Self=dict(DNSName="harbor.tail1.ts.net."))

    def start(self, *args):
        self.commands.append(args)
        script = f"print('To authenticate, visit:'); print('{SIGN}')"
        if args[0] == "funnel":
            script = self.funnel
        elif self.fail_up:
            self.fail_up -= 1
            script = "raise SystemExit(1)"
        process = subprocess.Popen(
            [sys.executable, "-u", "-c", script + "\nimport time; time.sleep(60)"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.running.append(process)
        return process

    def install(self, folder, progress, stop):
        progress(50, 100)
        self.installed, self.backend = True, "NeedsLogin"


@pytest.fixture
def outside(client, monkeypatch):
    access = client.application.extensions["away"]
    access.tool, access.opened = Fake(), []
    access.show = access.opened.append
    access.pause, access.offered = 0.02, True
    access.reachable = True
    access.probe = lambda origin: access.reachable
    monkeypatch.setattr(away, "WAITS", (0.05,))
    yield access
    access.close()
    for process in access.tool.running:
        process.wait(5)


def step(client, name):
    return wait(lambda: (s := client.post_json("away").json)["step"] == name and s)


def test_new_laptop_goes_from_install_to_connected(client, outside):
    tool = outside.tool = Fake(installed=False)
    outside.reachable = False
    client.post_json("away", op="on")
    step(client, "install")
    assert not tool.commands and not outside.opened
    client.post_json("away", op="on", install=True)
    assert wait(lambda: outside.opened) == [SIGN]
    assert step(client, "signin")["link"] == SIGN
    assert tool.commands == [("up", "--unattended", "--hostname=harbor")]
    tool.funnel = f"print('To enable, visit:'); print('{AGREE}')"
    tool.backend = "Running"
    wait(lambda: outside.opened == [SIGN, AGREE])
    assert step(client, "approve")["link"] == AGREE
    assert outside.address() == ""
    outside.reachable = True
    status = step(client, "on")
    assert status["url"] == "https://harbor.tail1.ts.net:8443" == outside.address()
    command = tool.commands[-1]
    assert command[:2] == ("funnel", "--https=8443")
    assert command[2].startswith("http://127.0.0.1:") and not command[2].endswith(":8787")
    client.post_json("away", op="off")
    assert outside.address() == "" and outside.status()["step"] == "off"
    assert all(p.poll() is not None for p in tool.running)
    events = [e["text"] for e in client.get("/api/v1/home").json["events"]]
    assert "Access away from home turned off" in events


def test_restart_reconnects_without_opening_pages(client, outside):
    outside.state["away"] = dict(on=True, url="https://harbor.tail1.ts.net:8443")
    outside.begin(False, False)
    step(client, "on")
    outside.close()
    outside.tool.backend = "NeedsLogin"
    before = len(outside.tool.commands)
    outside.begin(False, False)
    assert "Sign in to Tailscale again" in step(client, "failed")["text"]
    assert len(outside.tool.commands) == before and not outside.opened


def test_existing_tailscale_settings_are_kept(client, outside):
    outside.tool.backend, outside.tool.fail_up = "NeedsLogin", 1
    client.post_json("away", op="on")
    wait(lambda: len(outside.tool.commands) == 2)
    assert outside.tool.commands[1] == ("up",)
    outside.tool.backend = "Running"
    step(client, "on")


def test_a_used_port_is_left_alone(client, outside):
    for routes in (dict(TCP={"8443": {}}), dict(Foreground=dict(a=dict(TCP={"8443": {}})))):
        outside.tool.routes = routes
        client.post_json("away", op="on")
        assert "left unchanged" in step(client, "retry")["text"]
    assert not any(c[0] == "funnel" for c in outside.tool.commands)


def test_lost_connection_is_retried_and_does_not_reopen_pages(client, outside):
    client.post_json("away", op="on")
    step(client, "on")
    outside.tool.backend = "NeedsLogin"
    outside.tool.running[-1].kill()
    step(client, "failed")
    assert not outside.opened and outside.address()


def test_unready_address_is_explained(client, outside):
    outside.reachable, outside.settle = False, 0.1
    client.post_json("away", op="on")
    assert "not ready" in step(client, "retry")["text"]
    assert outside.address() == ""


def test_public_route_answers_only_paired_phones(client, outside):
    """Through the real local listener that Tailscale would pass visitors to."""
    client.post_json("away", op="on")
    step(client, "on")
    port = int(outside.tool.commands[-1][2].split(":")[-1])

    def ask(method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        headers |= {"X-Harbor": "1", "Content-Type": "application/json", "Host": "harbor.tail1.ts.net"}
        conn.request(method, path, json.dumps(body) if body else None, headers)
        reply = conn.getresponse()
        raw = reply.read()
        conn.close()
        return reply, json.loads(raw)

    probe = client.application.config["PROBE"]
    reply, _ = ask("GET", "/api/v1/status", X_Harbor_Probe=probe)
    assert reply.status == 200
    assert reply.getheader("X-Harbor-Instance") == client.application.config["INSTANCE"]
    cookie = "harbor=" + client.get_cookie("harbor").value
    tries = [
        ask("GET", "/", Cookie=cookie),
        ask("GET", "/api/v1/home", Cookie=cookie),
        ask("GET", "/api/v1/metrics", X_Harbor_Probe=probe),
        ask("POST", "/api/v1/login", dict(password=password)),
        ask("POST", "/api/v1/pair", dict(code="x" * 32)),
        ask("GET", "/api/v1/status"),
    ]
    assert {r.status for r, _ in tries} == {401}
    assert not any(r.getheader("X-Harbor-Instance") for r, _ in tries)
    for _ in range(12):
        ask("GET", "/api/v1/status", Authorization="Bearer wrong")
    assert ask("GET", "/api/v1/status", Authorization="Bearer wrong")[0].status == 429
    # Strangers cannot shut out a paired phone or the owner.
    client.post_json("qr")
    app = client.application
    app.extensions["wifi"].listener = None
    key = "k" * 43
    with app.extensions["guard"]:
        outside.state["auth"][hashlib.sha256(key.encode()).hexdigest()] = dict(
            kind="phone", role="viewer", until=time.time() + 60, name="Pixel", id="1" * 16
        )
    reply, body = ask("GET", "/api/v1/metrics", Authorization="Bearer " + key)
    assert reply.status == 200 and body["away"] == outside.address()
    assert ask("GET", "/api/v1/home", Authorization="Bearer " + key)[0].status == 403
    fresh = app.test_client()
    answer = fresh.post("/api/v1/login", json=dict(password=password), headers={"X-Harbor": "1"})
    assert answer.status_code == 200


def test_only_genuine_installers_run(tmp_path, monkeypatch):
    path = tmp_path / "setup.msi"
    path.write_bytes(b"installer")
    good = hashlib.sha256(b"installer").hexdigest()
    signed = dict(status="Valid", name="Tailscale Inc.")
    monkeypatch.setattr(wifi, "powershell", lambda script, **env: signed)
    assert away.genuine(path, good)
    assert not away.genuine(path, "0" * 64)
    signed["name"] = "Somebody Else"
    assert not away.genuine(path, good)
    signed.update(status="HashMismatch", name="Tailscale Inc.")
    assert not away.genuine(path, good)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_checks(tmp_path, monkeypatch):
    # Windows PowerShell must find its system modules even when the parent omits them.
    monkeypatch.setenv("PSModulePath", str(tmp_path))
    assert wifi.powershell(away.SIGNED, HARBOR_FILE=sys.executable)["name"] != "Tailscale Inc."
    path = tmp_path / "setup.msi"
    path.write_bytes(b"x")
    with away.Reading(path):
        assert path.read_bytes() == b"x"
        for change in (path.unlink, lambda: path.write_bytes(b"y")):
            with pytest.raises(PermissionError):
                change()
    path.unlink()
    script = (
        "import subprocess,sys,os; from harbor.away import tie\n"
        "p=tie(subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']))\n"
        "print(p.pid, flush=True); os._exit(1)"
    )
    import psutil

    pid = int(subprocess.run([sys.executable, "-c", script], capture_output=True, text=True).stdout)
    wait(lambda: not psutil.pid_exists(pid))


def test_remote_owner_and_missing_support(client, outside):
    outside.offered = False
    assert client.post_json("away", op="on").status_code == 409
    outside.state["away"] = dict(on="yes", url=5)
    assert outside.settings() == dict(on=False, url="")
