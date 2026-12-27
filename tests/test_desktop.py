import pytest

from harbor import server
from tests.test_server import client as client


def test_browser_pairing(client, monkeypatch):
    raw = []
    qr = server.segno.make

    def record(payload):
        raw.append(payload)
        return qr(payload)

    monkeypatch.setattr(server.segno, "make", record)
    ticket = client.post_json("qr", browser=True).json["id"]
    assert raw[0].startswith("https://harbor.example/#pair/")
    code = raw[0].split("/")[-1]
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"
    payload = dict(code=code, browser=True, name="Test phone")
    response = guest.post("/api/v1/pair", json=payload)
    assert response.json == {"ok": True} and "Secure" in response.headers["Set-Cookie"]
    done = client.post_json("pair-status", id=ticket).json
    assert (done["status"], done["name"]) == ("paired", "Test phone")
    assert done["phone"] == client.get("/api/v1/home").json["phones"][0]["id"]
    assert guest.post("/api/v1/pair", json=payload).status_code == 401
    assert guest.get("/api/v1/home").json["role"] == "viewer"
    assert guest.get("/api/v1/manage").status_code == 403
    assert guest.get("/api/v1/files").status_code == 401
    device = client.get("/api/v1/home").json["phones"][0]
    assert device["browser"]
    assert (
        client.post_json("permissions", role="trusted", id=device["id"]).status_code
        == 400
    )
    assert (
        client.post_json("permissions", role="operator", id=device["id"]).status_code
        == 200
    )
    assert guest.get("/api/v1/manage").status_code == 200
    client.post_json("revoke", id=device["id"])
    assert guest.get("/api/v1/metrics").status_code == 401


def test_launch_link(tmp_path):
    pytest.importorskip("tkinter")
    from harbor.desktop import invitation, server_link

    app = server.create_app(tmp_path)
    try:
        assert (
            server_link(app, 8787)
            == "http://127.0.0.1:8787/#setup/" + app.config["SETUP_CODE"]
        )
        assert invitation("https://node.example/#worker/" + "a" * 32) == (
            "https://node.example",
            "a" * 32,
        )
        with pytest.raises(ValueError):
            invitation("http://node.example/#worker/" + "a" * 32)
    finally:
        app.extensions["compute"].db.close()


def test_pairing_lifecycle(client, monkeypatch):
    codes = []
    qr = server.segno.make

    def capture(payload):
        codes.append(payload.split("/")[-1])
        return qr(payload)

    monkeypatch.setattr(server.segno, "make", capture)
    post = client.post_json
    old = post("qr", browser=True).json["id"]
    current = post("qr", browser=True).json["id"]
    assert post("pair-status", id=old, cancel=True).json["status"] == "inactive"
    assert post("pair-status", id=current).json["status"] == "waiting"
    assert post("pair", code=codes[0], browser=True).status_code == 401
    assert post("pair-status", id=current, cancel=True).json["status"] == "inactive"
    assert post("pair", code=codes[1], browser=True).status_code == 401
    latest = post("qr", browser=True).json["id"]
    now = server.time.time()
    monkeypatch.setattr(server.time, "time", lambda: now + 121)
    assert post("pair", code=codes[2], browser=True).status_code == 401
    assert post("pair-status", id=latest).json["status"] == "inactive"


def test_readiness_probe(client):
    config = client.application.config
    config.update(PROBE_URL="https://pending.example", PRIVATE_URL="")
    assert client.get("/api/v1/status", base_url=config["PROBE_URL"]).status_code == 200
    assert client.get("/api/v1/home", base_url=config["PROBE_URL"]).status_code == 403
    assert not client.post_json("pair-ready").json["ready"]
    assert client.post_json("qr").status_code == 409
    config["PRIVATE_URL"] = config["PROBE_URL"]
    assert client.post_json("pair-ready").json["ready"]
