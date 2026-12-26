import json

import pytest

from harbor import heartbeat
from harbor.server import create_app
from harbor.transfer import transfer
from tests.test_server import client as client

PASSWORD = "unique member password"


def test_household_access(client):
    person = dict(name="Jamie", role="viewer")
    assert client.post_json("member", **person, password=PASSWORD).status_code == 200
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"

    def post(action, **data):
        return guest.post("/api/v1/" + action, json=data)

    def sign_in():
        assert post("login", member="JAMIE", password=PASSWORD).status_code == 200

    sign_in()
    assert guest.get("/api/v1/metrics").json["control"] is False
    assert guest.get("/api/v1/manage").status_code == 403
    for action in ("workers", "files", "readiness", "drives", "compute"):
        assert guest.get("/api/v1/" + action).status_code == 401
    assert post("member", **person).status_code == 401
    assert client.post_json("member", name="Jamie", role="operator").status_code == 200
    assert guest.get("/api/v1/metrics").status_code == 401
    sign_in()
    assert guest.get("/api/v1/home").json == dict(
        name="Jamie", role="operator", browser=False, prefs={}, apps=[]
    )
    status = guest.get("/api/v1/manage").json
    assert not status["power"] and "catalog" not in status
    for op in ("logs", "install", "terminal", "reboot", "poweroff", "export", "alerts"):
        assert post("manage", op=op, host=status["host"]).status_code == 403
    assert (
        post("manage", op="ack", host=status["host"], incident="test").status_code
        == 200
    )
    assert client.post_json("member", name="Jamie", role="remove").status_code == 200
    assert guest.get("/api/v1/manage").status_code == 401


def test_checks_keep_recovery_visible_when_storage_is_missing(client, tmp_path):
    data = client.get("/api/v1/readiness").json
    assert data["free"] >= 0 and data["disk"] is not None
    assert data["update"]["version"]
    assert data["protection"]["status"] == "Not configured"
    assert not data["network"]["checked"]
    (tmp_path / "Library").rename(tmp_path / "lost")
    result = client.get("/api/v1/readiness")
    assert result.status_code == 200
    assert result.json["disk"] is None and result.json["free"] is None
    assert not (tmp_path / "Library").exists()


def test_clean_restore(client, tmp_path):
    home = tmp_path
    kit = tmp_path.with_name(tmp_path.name + "-kit")
    clean = tmp_path.with_name(tmp_path.name + "-clean")
    assert (
        client.post_json(
            "member", name="Rae", role="operator", password=PASSWORD
        ).status_code
        == 200
    )
    assert client.upload(b"important", 9).status_code == 200
    assert client.get("/api/v1/readiness").json["origin"] == "https://harbor.example"
    old = client.get("/api/v1/metrics").json["server_id"]
    transfer("backup", home, kit)
    assert transfer("verify", home, kit)["apps"] == {}
    transfer("restore", clean, kit)
    with pytest.raises(FileExistsError):
        transfer("restore", clean, kit)
    assert not json.loads((clean / "state.json").read_text())["auth"]
    restored = create_app(clean)
    try:
        c = restored.test_client()
        c.environ_base["HTTP_X_HARBOR"] = "1"
        assert (
            c.post(
                "/api/v1/login", json=dict(member="Rae", password=PASSWORD)
            ).status_code
            == 200
        )
        assert c.get("/api/v1/metrics").json["server_id"] != old
        assert c.get("/api/v1/home").json["role"] == "operator"
        assert c.get("/api/v1/files").status_code == 401
        assert (
            c.post(
                "/api/v1/login", json=dict(password="long testing password")
            ).status_code
            == 200
        )
        with c.get("/api/v1/download?path=f") as res:
            assert res.data == b"important"
    finally:
        restored.extensions["compute"].db.close()
    (kit / "data" / "Library" / "f").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="verification"):
        transfer("restore", home / "second", kit)
    assert not (home / "second").exists()


def test_invalid_origin(tmp_path, monkeypatch):
    for address in ("http://example.org", "https://a@b", "https://", "https://a?x=y"):
        monkeypatch.setenv("HARBOR_URL", address)
        with pytest.raises(ValueError):
            create_app(tmp_path)


def test_independent_heartbeat(monkeypatch):
    states = iter([True, False, False, True, False, False, False, False, True, True])
    alerts = []
    monkeypatch.setattr(heartbeat, "check", lambda url: next(states))
    monkeypatch.setattr(
        heartbeat, "notify", lambda hook, url, status: alerts.append(status) or True
    )
    monitor = heartbeat.monitor("https://private.example", "https://hook.example")
    for _ in range(10):
        next(monitor)
    assert alerts == ["unreachable", "recovered"]
    with pytest.raises(ValueError):
        heartbeat.endpoint("http://plain.example")
