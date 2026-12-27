"""One Harbor window, no stray terminals, and private access that sets itself up."""

import ast
import sys
import time
from pathlib import Path

import pytest

from harbor import away, network, server
from tests.test_away import AGREE, SIGN, Fake, wait
from tests.test_server import client as client

HARBOR = Path(server.__file__).parent
# These run on Linux only, or open something the owner asked to see.
VISIBLE = {
    ("admin.py", "systemctl"),
    ("backup.py", "btrfs"),
    ("storage.py", "lsblk"),
    ("updates.py", "systemctl"),
    ("away.py", "msiexec.exe"),
    ("window.py", "--app="),
    ("watchdog.py", "--desktop-child"),
}


def test_no_helper_program_opens_a_terminal():
    """On Windows every console program shows a window unless told not to."""
    loud = []
    for path in HARBOR.glob("*.py"):
        text = path.read_text("utf8")
        for node in ast.walk(ast.parse(text)):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and getattr(node.func.value, "id", "") == "subprocess"
                and node.func.attr in ("run", "Popen", "check_output", "call", "check_call")
            ):
                continue
            source = ast.get_source_segment(text, node)
            if any(path.name == f and mark in source for f, mark in VISIBLE):
                continue
            if not any(m in source for m in ("**HIDDEN", "creationflags", "**flags")):
                loud.append(f"{path.name}:{node.lineno}")
    assert not loud


class Controls:
    def __init__(self):
        self.jobs, self.on, self.problem = [], False, None

    def ask(self, job):
        self.jobs.append(job)

    def folder(self):
        self.jobs.append("folder")

    def status(self):
        return dict(folder="here", startup=self.on, note="")

    def startup(self, wanted):
        if self.problem:
            raise self.problem
        self.on = wanted


@pytest.fixture
def controls(client):
    found = client.application.extensions["desktop"] = Controls()
    return found


def test_dashboard_controls_the_app(client, controls):
    post = client.post_json
    assert client.get("/api/v1/status").json["desktop"] is True
    assert post("desktop", op="startup", enabled=True).json["startup"] is True
    assert post("desktop", op="startup", enabled="yes").status_code == 400
    assert post("desktop", op="folder").status_code == 200
    assert post("desktop", op="stop").status_code == 200
    assert post("desktop", op="format").status_code == 400
    assert controls.jobs == ["folder", "stop"]
    controls.problem = ValueError("Move Harbor.exe")
    assert post("desktop", op="startup", enabled=False).json["error"] == "Move Harbor.exe"


def test_strangers_may_only_ask_for_the_windows_question(client, controls):
    guest = client.application.test_client()
    send = lambda **data: guest.post(  # noqa: E731
        "/api/v1/desktop", json=data, headers={"X-Harbor": "1"}
    ).status_code
    assert [send(op=op) for op in ("status", "stop", "folder", "startup")] == [401] * 4
    assert send(op="forgot") == 200
    assert controls.jobs == ["forgot"]


@pytest.mark.parametrize(
    "extra",
    [
        dict(base_url="https://harbor.example"),
        dict(headers={"X-Forwarded-For": "100.64.0.2"}),
        dict(headers={"Tailscale-User-Login": "someone"}),
        dict(environ_base={"REMOTE_ADDR": "192.168.1.9"}),
        dict(environ_base={"harbor.route": "wifi"}),
    ],
)
def test_other_devices_never_reach_the_app_controls(client, controls, extra):
    from harbor import wifi

    if "harbor.route" in extra.get("environ_base", {}):
        extra = dict(environ_base={wifi.ROUTE: "wifi"})
    headers = {"X-Harbor": "1", **extra.pop("headers", {})}
    for op in ("forgot", "stop", "status"):
        reply = client.post("/api/v1/desktop", json=dict(op=op), headers=headers, **extra)
        assert reply.status_code in (401, 403)
    assert not controls.jobs
    seen = client.get("/api/v1/status", headers=headers, **extra)
    assert "desktop" not in (seen.json or {})


def test_no_app_controls_without_the_windows_app(client):
    assert "desktop" not in client.get("/api/v1/status").json
    assert client.post_json("desktop", op="forgot").status_code == 409


@pytest.fixture
def private(client, monkeypatch):
    app = client.application
    app.config.update(PRIVATE_URL="", EXTERNAL_URL="", LOCAL_PORT=1)
    access = app.extensions["private"]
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
    return wait(lambda: (s := client.post_json("private").json)["step"] == name and s)


def test_private_access_needs_no_typing(client, private):
    tool = private.tool = Fake(installed=False)
    tool.funnel, private.reachable = f"print('{AGREE}')", False
    start = tool.start
    tool.start = lambda *args: start("funnel" if args[0] == "serve" else args[0], *args[1:])
    client.post_json("private", op="on")
    step(client, "install")
    client.post_json("private", op="on", install=True)
    assert step(client, "signin") and wait(lambda: private.opened == [SIGN])
    tool.backend = "Running"
    assert wait(lambda: client.post_json("private").json["step"] == "approve")
    assert private.opened == [SIGN, AGREE]
    assert not client.post_json("pair-ready").json["ready"]
    private.reachable = True
    assert step(client, "on")["url"] == "https://harbor.tail1.ts.net"
    assert client.post_json("pair-ready").json["ready"]
    assert ("--https=443", "http://127.0.0.1:1") == tool.commands[-1][1:]
    client.post_json("private", op="off")
    assert client.application.config["PRIVATE_URL"] == ""
    assert not client.application.config["NETWORK"]["outage"]


def test_private_access_returns_after_a_drop_and_a_restart(client, private, monkeypatch):
    private.turn_on()
    step(client, "on")
    private.tool.running[-1].kill()
    wait(lambda: len(private.tool.running) == 2)
    step(client, "on")
    assert private.settings()["on"]
    private.close()
    assert client.application.config["PRIVATE_URL"] == ""
    monkeypatch.setattr(away.sys, "platform", "win32")
    private.start()
    step(client, "on")
    assert not private.opened


def test_lost_private_access_is_reported(client, private):
    client.post_json("compute", op="care", enabled=False)
    private.turn_on()
    step(client, "on")
    private.tool.running[-1].kill()
    assert "Automatic recovery is off" in step(client, "failed")["text"]
    assert len(private.tool.running) == 1
    client.application.extensions["monitor"]()
    assert "network" in client.get("/api/v1/manage").json["incidents"]


def test_own_https_address_is_never_replaced(client, private, monkeypatch):
    monkeypatch.setattr(away.sys, "platform", "win32")
    client.application.config["EXTERNAL_URL"] = "https://mine.example"
    private.offered = False
    private.start()
    assert client.post_json("private", op="on").status_code == 409


def hidden_root(tk):
    """Windows now and then fails to read Tk's own files on the first try."""
    for left in (2, 1, 0):
        try:
            root = tk.Tk()
            root.withdraw()
            return root
        except tk.TclError:
            if not left:
                pytest.skip("No display")
            time.sleep(0.3)


windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@windows
def test_icon_by_the_clock_comes_and_goes():
    from harbor.tray import NOTICE, Tray

    chosen = []
    icon = Tray("Harbor test", None, [("open", "Open")], chosen.append)
    if not icon.start():
        pytest.skip("No taskbar here")
    icon.user.PostMessageW(icon.window, NOTICE, 0, 0x202)
    until = time.time() + 5
    while not chosen and time.time() < until:
        time.sleep(0.02)
    icon.close()
    assert chosen == ["open"] and not icon.thread.is_alive()


@windows
@pytest.mark.parametrize("found, shown, told", [("one", 1, 0), ("old", 0, 1), (None, 0, 1)])
def test_opening_harbor_twice_shows_the_first(client, monkeypatch, tmp_path, found, shown, told):
    tk = pytest.importorskip("tkinter")
    from harbor import desktop

    monkeypatch.setenv("HARBOR_HOME", str(tmp_path))
    opened, errors = [], []
    monkeypatch.setattr(desktop, "running", lambda port: found)
    monkeypatch.setattr(desktop.window, "show", opened.append)
    monkeypatch.setattr(desktop.messagebox, "showerror", lambda *a: errors.append(a))
    import msvcrt

    held = (tmp_path / "desktop.lock").open("a+b")
    msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
    root = hidden_root(tk)
    root.withdraw()
    try:
        with pytest.raises(SystemExit) as end:
            desktop.Desktop(root).start()
        assert end.value.code == 0
        assert (len(opened), len(errors)) == (shown, told)
    finally:
        root.destroy()
        held.close()


@windows
def test_running_server_has_no_second_window(monkeypatch, tmp_path):
    tk = pytest.importorskip("tkinter")
    from harbor import desktop

    monkeypatch.setenv("HARBOR_HOME", str(tmp_path))
    monkeypatch.setenv("PORT", "0")
    monkeypatch.setenv("HARBOR_DOCKER", "0")
    opened = []
    monkeypatch.setattr(desktop.window, "show", opened.append)
    monkeypatch.setattr(desktop.tray.Tray, "start", lambda self: True)
    monkeypatch.setattr(desktop.tray.Tray, "close", lambda self: None)
    for kind in ("Wifi",):
        monkeypatch.setattr(getattr(server.wifi, kind), "start", lambda self: None)
    monkeypatch.setattr(away.Away, "start", lambda self: None)
    root = hidden_root(tk)
    page = desktop.Desktop(root)
    page.start()
    root.update()
    assert root.state() == "withdrawn"
    assert len(opened) == 1 and "#setup/" in opened[0]
    assert desktop.running(page.port) == "one"
    page.controls.ask("open")
    page.controls.ask("stop")
    until = time.time() + 8
    try:
        while time.time() < until:
            root.update()
            time.sleep(0.02)
    except tk.TclError:
        pass
    assert len(opened) == 2
    assert desktop.running(page.port) is None
    page.app.extensions["compute"].db.close()
    page.guard.close()
