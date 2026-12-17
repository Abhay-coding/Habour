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
    assert client.post_json("qr", browser=True).status_code == 200
    assert raw[0].startswith("https://harbor.example/#pair/")
    code = raw[0].split("/")[-1]
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"
    payload = dict(code=code, browser=True, name="Test phone")
    response = guest.post("/api/v1/pair", json=payload)
    assert response.json == {"ok": True} and "Secure" in response.headers["Set-Cookie"]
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
