"""Choosing a new owner password at the PC itself."""

import json
import sys
import time

import pytest

from harbor import points, server
from harbor.wifi import PHONE
from tests.test_one_app import hidden_root
from tests.test_server import client as client
from tests.test_server import password

FRESH = "another long password"


def reset(client, value=FRESH):
    return client.application.extensions["reset_password"](value)


def sign_in(client, action="login", **data):
    guest = client.application.test_client()
    return guest.post("/api/v1/" + action, json=data, headers={"X-Harbor": "1"})


def test_new_password_and_key_replace_the_old(client):
    old = client.recovery
    key = reset(client)
    assert client.get("/api/v1/home").status_code == 401
    assert sign_in(client, password=password).status_code == 401
    assert sign_in(client, password=FRESH).status_code == 200
    assert sign_in(client, "recover", code=old, password=FRESH).status_code == 401
    assert sign_in(client, "recover", code=key, password=FRESH).status_code == 200


def test_household_stays_but_every_session_ends(client):
    client.post_json("member", name="Sam", role="viewer", password="sams long password")
    sam = client.application.test_client()
    sam.environ_base["HTTP_X_HARBOR"] = "1"
    login = dict(member="sam", password="sams long password")
    assert sam.post("/api/v1/login", json=login).status_code == 200
    reset(client)
    assert sam.get("/api/v1/home").status_code == 401
    assert sam.post("/api/v1/login", json=login).status_code == 200


def test_lockout_does_not_block_the_new_password(client):
    codes = [sign_in(client, password="wrong").status_code for _ in range(13)]
    assert codes[-1] == 429
    reset(client)
    assert sign_in(client, password=FRESH).status_code == 200


@pytest.mark.parametrize("value", ["", "short", "x" * 513, None, 5])
def test_unusable_passwords_change_nothing(client, value):
    with pytest.raises(ValueError):
        reset(client, value)
    assert client.get("/api/v1/home").status_code == 200


@pytest.mark.parametrize("step", ["write", "capture"])
def test_failed_save_keeps_the_old_password(client, monkeypatch, step):
    def full(*_, **__):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        if step == "write":
            patch.setattr(server, "write", full)
        else:
            patch.setattr(server.points, "capture", full)
        with pytest.raises(OSError):
            reset(client)
    assert client.get("/api/v1/home").status_code == 200
    assert sign_in(client, password=password).status_code == 200


def test_key_is_returned_when_later_steps_fail(client, monkeypatch):
    def full(*_):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(client.application.extensions["compute"], "save", full)
        key = reset(client)
    assert sign_in(client, "recover", code=key, password=FRESH).status_code == 200


def test_survives_a_restart_and_a_damaged_file(tmp_path):
    app = server.create_app(tmp_path)
    guest = app.test_client()
    guest.post(
        "/api/v1/setup",
        json=dict(name="Test", password=password, code=app.config["SETUP_CODE"]),
        headers={"X-Harbor": "1"},
    )
    app.extensions["reset_password"](FRESH)
    app.extensions["compute"].db.close()
    saved = json.loads((tmp_path / "state.json").read_text("utf8"))
    assert "reset on this PC" in saved["events"][0]["text"]
    assert FRESH not in json.dumps(saved)
    assert len(points.points(tmp_path)) == 2
    # The newest saved copy must not bring the forgotten password back.
    (tmp_path / "state.json").write_text("{", "utf8")
    app = server.create_app(tmp_path)
    try:
        reply = app.test_client().post(
            "/api/v1/login", json=dict(password=FRESH), headers={"X-Harbor": "1"}
        )
        assert reply.status_code == 200
    finally:
        app.extensions["compute"].db.close()


def test_nothing_on_the_network_can_ask(client):
    for name in ("reset_password", "reset-password", "forgot", "forgot-password"):
        assert not PHONE.fullmatch("/api/v1/" + name)
        assert client.post_json(name, password=FRESH).status_code in (400, 404)
    assert not any("reset" in str(r) or "forgot" in str(r) for r in client.application.url_map.iter_rules())
    assert sign_in(client, password=password).status_code == 200


def test_first_run_has_no_password_to_reset(tmp_path):
    app = server.create_app(tmp_path)
    try:
        with pytest.raises(ValueError):
            app.extensions["reset_password"](FRESH)
        assert app.test_client().get("/api/v1/status").json["setup"]
    finally:
        app.extensions["compute"].db.close()


windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows sign-in only")


@windows
@pytest.mark.parametrize(
    "ready, answer, expected",
    [(0, 0, True), (0, 6, False), (0, 5, None), (4, 0, None), (1, 0, "typed"), (3, 0, "typed")],
)
def test_only_a_clear_yes_from_windows_counts(monkeypatch, ready, answer, expected):
    from harbor import presence

    class Fake:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def available(self):
            return ready

        def ask(self, *_):
            return answer

    monkeypatch.setattr(presence, "Hello", Fake)
    monkeypatch.setattr(presence, "ask_password", lambda *_: "typed")
    if expected is None:
        with pytest.raises(presence.Refused):
            presence.confirm(0, "Test")
    else:
        assert presence.confirm(0, "Test") == expected


@windows
def test_blank_windows_password_is_refused():
    import ctypes

    from harbor import presence

    assert not presence.signs_in("anyone", "", ctypes.create_unicode_buffer(8))


@pytest.fixture
def page(client):
    tk = pytest.importorskip("tkinter")
    from harbor import desktop

    root = hidden_root(tk)
    found = desktop.Desktop(root)
    found.app, found.port = client.application, 1
    yield found
    root.destroy()


def of(box, kind):
    return [w for w in box.winfo_children() if w.winfo_class() == kind]


def texts(box):
    return " ".join(w["text"] for w in of(box, "Label"))


@windows
@pytest.mark.parametrize("answer", [True, False, "refused", "crash"])
def test_form_opens_only_after_windows_agrees(client, page, monkeypatch, answer):
    from harbor import desktop

    def confirm(*_):
        if answer == "refused":
            raise desktop.presence.Refused("Add a password first")
        if answer == "crash":
            raise RuntimeError
        return answer

    monkeypatch.setattr(desktop.presence, "confirm", confirm)
    page.forgot_password()
    box = page.form
    until = time.time() + 5
    while box.winfo_exists() and "who you are first" in texts(box) and time.time() < until:
        page.root.update()
        time.sleep(0.01)
    if answer is False:
        assert not box.winfo_exists()
        return
    assert bool(of(box, "Entry")) == (answer is True)
    if answer == "refused":
        assert "Add a password first" in texts(box)
    if answer == "crash":
        assert "Nothing was changed" in texts(box)


@windows
def test_closing_the_box_early_never_opens_the_form(client, page, monkeypatch):
    from harbor import desktop

    monkeypatch.setattr(desktop.presence, "confirm", lambda *_: time.sleep(0.2) or True)
    page.forgot_password()
    page.form.destroy()
    until = time.time() + 0.6
    while time.time() < until:
        page.root.update()
        time.sleep(0.01)
    assert not page.form.winfo_exists()


@windows
def test_form_sets_the_password_and_shows_the_key(client, page):
    import tkinter as tk

    box = tk.Toplevel(page.root)
    page.new_password(box)
    first, second = of(box, "Entry")
    first.insert(0, FRESH)
    second.insert(0, "something else here")
    of(box, "Button")[0].invoke()
    assert "different" in texts(box)
    assert sign_in(client, password=password).status_code == 200
    second.delete(0, "end")
    second.insert(0, FRESH)
    of(box, "Button")[0].invoke()
    key = of(box, "Entry")[0].get()
    assert "shown only once" in " ".join(texts(box).split())
    assert sign_in(client, password=FRESH).status_code == 200
    assert sign_in(client, "recover", code=key, password=FRESH).status_code == 200
    of(box, "Button")[-1].invoke()
    assert not box.winfo_exists()
