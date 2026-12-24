import base64
import json
import time

from harbor import cloud, server
from tests.test_admin import phone as phone
from tests.test_server import client as client


def test_backup_coverage_is_owner_only(client, phone, tmp_path):
    (tmp_path / "backup.json").write_text(json.dumps(dict(
        status="Verified", verified=time.time(), coverage=dict(files=1, apps={"private": "snap-123-abc"}))))
    assert client.get("/api/v1/protection").json["apps"][0]["name"] == "private"
    assert phone.get("/api/v1/protection").status_code == 401
    assert "coverage" not in phone.get("/api/v1/metrics").json["backup"]


def test_phone_transfer(client, phone, tmp_path, monkeypatch):
    pairing = {}
    make = server.segno.make

    def capture(data):
        pairing.update(json.loads(data))
        return make(data)

    monkeypatch.setattr(server.segno, "make", capture)

    client.post_json("qr")
    other = client.application.test_client()
    other.environ_base["HTTP_X_HARBOR"] = "1"
    result = other.post("/api/v1/pair", json=dict(**pairing, name="Tablet"))
    other.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + result.json["token"]
    device = next(d["id"] for d in client.get("/api/v1/home").json["phones"] if d["name"] == "Tablet")
    route = "/api/v1/transfers"
    assert other.post(route, json={"receive": True}).status_code == 403
    client.post_json("permissions", id=device, role="trusted")
    payload = dict(device=device, name="trip.txt", file=base64.b64encode(b"content").decode())
    assert phone.post(route, json=payload).status_code == 409
    assert other.post(route, json={"receive": True}).status_code == 200
    assert phone.get(route).json == [dict(id=device, name="Tablet")]
    assert phone.post(route, json=payload).status_code == 200
    url = "/api/v1/inbox/" + other.get("/api/v1/links").json[0]["id"]
    assert phone.get(url).status_code == 404
    assert other.get(url).data == b"content"
    assert phone.post(route, json=dict(device=device, text="temporary")).status_code == 200
    assert "temporary" not in (tmp_path / "state.json").read_text()
    assert other.post("/api/v1/clipboard", json={}).json["text"] == "temporary"
    assert other.post("/api/v1/clipboard", json={}).json["text"] == ""
    with monkeypatch.context() as clock:
        now = time.time()
        clock.setattr(cloud.time, "time", lambda: now + 601)
        assert other.get(url).status_code == 404
        assert phone.get(route).json == []
    other.post(route, json={"receive": True})
    assert phone.post(route, json=payload).status_code == 200
    client.post_json("revoke", id=phone.device)
    assert other.get("/api/v1/links").json == []


def test_sync_preview(tmp_path, monkeypatch):
    peer = tmp_path / "peer"
    peer.mkdir()
    home = tmp_path / "home"
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    monkeypatch.setenv("HARBOR_SYNC_PEERS", json.dumps({"Office": str(peer)}))
    app = server.create_app(home)
    try:
        c = app.test_client()
        c.environ_base["HTTP_X_HARBOR"] = "1"
        url = "/api/v1/sync"
        assert c.get(url).status_code == 403
        c.post("/api/v1/setup", json=dict(name="Owner", password="test-owner-password", code=app.config["SETUP_CODE"]))
        assert c.get(url).json == ["Office"]
        folder = home / "Library" / "Docs"
        folder.mkdir()
        (folder / "report").write_text("one")
        params = dict(peer="Office", folder="Docs")

        def preview():
            data = c.post(url, json=params).json
            assert data["actions"] == [["Send", "report"]]
            return data["ticket"]

        def apply(ticket):
            return c.post(url, json=dict(**params, ticket=ticket)).status_code

        assert c.post(url, json=dict(folder="Docs", peer=str(peer))).status_code == 400
        assert apply(preview()) == 409
        (home / "backup.json").write_text(json.dumps(dict(status="Verified", verified=time.time())))
        ticket = preview()
        with monkeypatch.context() as clock:
            now = time.time()
            clock.setattr(cloud.time, "time", lambda: now + 121)
            assert apply(ticket) == 409
        ticket = preview()
        (folder / "report").write_text("two")
        assert apply(ticket) == 409
        assert not (peer / "report").exists()
        ticket = preview()
        assert apply(ticket) == 200 and apply(ticket) == 409
        assert (peer / "report").read_text() == "two"
        peer.rename(tmp_path / "disconnected")
        peer.mkdir()
        assert c.post(url, json=params).status_code == 409
        assert not list(peer.iterdir())
    finally:
        app.extensions["compute"].db.close()
