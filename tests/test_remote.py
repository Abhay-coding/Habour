"""The laptop remote. Nothing here presses a key, changes the sound or turns this computer off."""

import subprocess
import sys
import threading
import time

import pytest

from harbor import companion, remote
from tests.test_admin import phone as phone
from tests.test_companion import own as own
from tests.test_server import client as client

ALL = ["ring", "lock", "media", "slides", "clipboard", "off", "sleep"]


@pytest.fixture
def laptop(client, own, monkeypatch):
    """A phone the owner called their own, and a laptop that only writes down what it was asked."""
    done, state = [], dict(volume=40, muted=True)

    def sound(level=None, muted=None):
        if level is not None:
            state["volume"] = level
        if muted is not None:
            state["muted"] = muted
        return dict(state)

    client.application.extensions["laptop"].update(
        ring=lambda: None, lock=lambda: None, sound=sound,
        key=lambda k: done.append(k), copy=lambda t: done.append(("copy", t)), copied=lambda: "gate 4821",
        sleep=lambda: done.append("sleep"), off=lambda: done.append("off"), warn=lambda *_: False,
    )
    monkeypatch.setattr(companion, "tools", lambda: ALL)
    own.use = lambda op, **d: own.post("/api/v1/laptop", json=dict(op=op, **d))
    own.done, own.power = done, client.application.extensions["power"]
    yield own
    own.power.cancel()



def test_only_the_listed_keys_can_be_pressed(laptop):
    for key in remote.KEYS:
        assert laptop.use("key", key=key).status_code == 200
    assert laptop.done == list(remote.KEYS)
    for bad in ("a", "", None, 65, ["play"], {"play": 1}, "PLAY"):
        assert laptop.use("key", key=bad).status_code == 400, bad
    for bad in ("type", ["key"], None, 5):
        assert laptop.use(bad, text="x").status_code == 400
    assert laptop.done == list(remote.KEYS)
    # No letters, no Windows key, no Alt or Ctrl. B is only for a slideshow.
    assert set(remote.KEYS.values()) == {0xB3, 0xB0, 0xB1, 0x22, 0x21, 0x42}


def test_volume_is_read_back_and_bounded(laptop):
    assert laptop.get("/api/v1/laptop").json["sound"] == dict(volume=40, muted=True)
    # Turning it up is pointless while it is muted, so that ends as well.
    assert laptop.use("volume", value=55).json["sound"] == dict(volume=55, muted=False)
    assert laptop.use("mute", value=True).json["sound"]["muted"]
    for bad in (-1, 101, 5.5, "50", None, True):
        assert laptop.use("volume", value=bad).status_code == 400, bad
    assert laptop.use("mute", value=1).status_code == 400


def test_a_laptop_without_speakers_says_so(client, laptop):
    client.application.extensions["laptop"]["sound"] = lambda **_: None
    assert laptop.get("/api/v1/laptop").json["sound"] is None

    def broken(**_):
        raise OSError

    client.application.extensions["laptop"]["sound"] = broken
    assert laptop.get("/api/v1/laptop").json["sound"] is None
    assert laptop.use("volume", value=5).status_code == 503


def test_clipboard_text_is_never_kept_or_recorded(client, laptop, tmp_path):
    assert laptop.use("copy", text="secret door").status_code == 200
    assert laptop.use("paste").json["text"] == "gate 4821"
    for bad in ("", "x" * 20001, None, 5, "a\0b"):
        assert laptop.use("copy", text=bad).status_code == 400
    kept = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert b"secret door" not in kept and b"gate 4821" not in kept
    assert b"read the clipboard" in kept and b"put text on the clipboard" in kept
    # Pausing file sharing covers the clipboard, but not the volume.
    ticket = client.get("/api/v1/manage").json
    client.post("/api/v1/manage", json=dict(
        op="hold", scope="sharing", enabled=True, host=ticket["host"], ticket=ticket["ticket"]))
    assert laptop.use("paste").status_code == laptop.use("copy", text="x").status_code == 409
    assert laptop.use("volume", value=5).status_code == 200


def test_a_reason_reaches_the_phone(client, laptop):
    def locked(_):
        raise remote.Refused("The laptop is locked. Unlock it first.")

    client.application.extensions["laptop"]["key"] = locked
    reply = laptop.use("key", key="forward")
    assert reply.status_code == 409 and "Unlock it first" in reply.json["error"]


def test_pressing_many_keys_is_one_line_of_history(laptop, tmp_path):
    for _ in range(5):
        laptop.use("key", key="forward")
    assert (tmp_path / "state.json").read_text().count("used the laptop remote") == 1


def test_an_older_or_linux_laptop_refuses(laptop, monkeypatch):
    monkeypatch.setattr(companion, "tools", lambda: ["ring", "lock"])
    for op, more in (
        ("key", dict(key="play")), ("key", dict(key="forward")), ("volume", dict(value=1)),
        ("copy", dict(text="x")), ("paste", {}), ("sleep", {}), ("off", {}),
    ):
        assert laptop.use(op, **more).status_code == 409, op
    seen = laptop.get("/api/v1/laptop").json
    assert seen["sound"] is None and seen["wake"] == [] and laptop.done == []


def test_shutting_down_waits_and_can_be_called_off(laptop, monkeypatch):
    reply = laptop.use("off")
    assert reply.status_code == 200 and 55 <= reply.json["off"] <= 60
    assert 55 <= laptop.get("/api/v1/laptop").json["off"] <= 60
    assert laptop.use("off").status_code == laptop.use("sleep").status_code == 409
    assert laptop.use("keep").status_code == 200
    assert laptop.get("/api/v1/laptop").json["off"] is None
    assert laptop.use("keep").status_code == 200  # Nothing left to call off.
    monkeypatch.setattr(remote, "DELAY", 0.2)
    laptop.use("off")
    laptop.use("keep")
    time.sleep(0.5)
    assert laptop.done == []
    laptop.use("off")
    wait(lambda: laptop.done == ["off"])
    assert laptop.get("/api/v1/laptop").json["off"] is None


def wait(ready):
    end = time.monotonic() + 5
    while not ready():
        assert time.monotonic() < end
        time.sleep(0.02)


def test_whoever_sits_at_the_laptop_can_keep_it_on(client, laptop):
    asked = []
    client.application.extensions["laptop"]["warn"] = lambda *a: asked.append(a) or True
    laptop.use("off")
    wait(lambda: laptop.power.until() is None)
    assert asked == [("Phone", 60)] and laptop.done == []


def test_a_late_answer_does_not_stop_a_newer_shutdown(client, laptop):
    hold = threading.Event()
    client.application.extensions["laptop"]["warn"] = lambda *_: hold.wait(5)
    laptop.use("off")
    laptop.use("keep")
    client.application.extensions["laptop"]["warn"] = lambda *_: False
    laptop.use("off")
    hold.set()
    time.sleep(0.2)
    assert laptop.power.until()


def test_no_shutdown_in_the_middle_of_an_update(client, laptop):
    client.application.extensions["compute"].restarting = time.time() + 60
    assert laptop.use("off").status_code == laptop.use("sleep").status_code == 409


def test_a_refused_shutdown_leaves_the_laptop_usable(client, laptop, monkeypatch):
    def refuse():
        laptop.done.append("tried")
        raise subprocess.CalledProcessError(5, "shutdown")

    client.application.extensions["laptop"]["off"] = refuse
    monkeypatch.setattr(remote, "DELAY", 0.05)
    laptop.use("off")
    wait(lambda: laptop.done == ["tried"])
    client.application.extensions["laptop"]["off"] = lambda: laptop.done.append("off")
    laptop.use("off")
    wait(lambda: laptop.done == ["tried", "off"])


def test_shutdown_is_never_forced(monkeypatch):
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda args, **_: ran.append(args))
    remote.off()
    # Windows adds "force" by itself for any delay above zero.
    assert ran == [["shutdown.exe", "/s", "/t", "0"]]


def test_wake_addresses_are_home_network_cards(monkeypatch):
    from types import SimpleNamespace as Row

    link = remote.psutil.AF_LINK
    monkeypatch.setattr(remote.psutil, "net_if_addrs", lambda: {
        "Wi-Fi": [Row(family=link, address="AA-BB-CC-00-11-22"), Row(family=2, address="192.168.1.5")],
        "Tailscale": [Row(family=link, address="AA-BB-CC-00-11-23"), Row(family=2, address="100.100.1.2")],
        "Unplugged": [Row(family=link, address="AA-BB-CC-00-11-24"), Row(family=2, address="169.254.3.4")],
        "vEthernet (WSL)": [Row(family=link, address="AA-BB-CC-00-11-25"), Row(family=2, address="172.20.0.1")],
        "Loopback": [Row(family=2, address="127.0.0.1")],
    })
    assert remote.addresses() == ["aa:bb:cc:00:11:22"]


APART = """
import ctypes, sys
from harbor import remote
u = ctypes.WinDLL("user32", use_last_error=True)
u.CreateWindowStationW.restype = u.CreateDesktopW.restype = ctypes.c_void_p
u.SetProcessWindowStation.argtypes = u.SetThreadDesktop.argtypes = [ctypes.c_void_p]
room = u.CreateWindowStationW(None, 0, 0x37F, None)
# Without a clipboard of its own this must not go on.
assert room and u.SetProcessWindowStation(room)
desk = u.CreateDesktopW("apart", None, None, 0, 0x1FF, None)
assert desk and u.SetThreadDesktop(desk)
with remote.Board() as board:
    board.user.EmptyClipboard()  # Windows keeps this session between runs.
assert remote.copied() == ""
for text in ("one", "caf\\u00e9 \\u0928\\u092e\\u0938\\u094d\\u0924\\u0947 \\U0001f600\\nsecond line", "x" * remote.LONGEST):
    remote.copy(text)
    assert remote.copied() == text
def refused(act):
    try:
        act()
    except remote.Refused as e:
        return str(e)
remote.copy("x" * (remote.LONGEST + 1))
assert "too long" in refused(remote.copied)
remote.copy("hunter2")
with remote.Board() as board:
    kind = board.user.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
    handle = board.kernel.GlobalAlloc(2, 4)
    assert board.user.SetClipboardData(kind, handle)
assert "private" in refused(remote.copied)
remote.copy("open again")
assert remote.copied() == "open again"
assert "locked" in refused(lambda: remote.press("play"))
assert remote.warn("Phone", 1) is False
print("fine")
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_real_clipboard_code_in_a_session_of_its_own():
    """A private window station has its own clipboard, so the one in use is not touched."""
    done = subprocess.run([sys.executable, "-c", APART], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "fine", done.stderr
