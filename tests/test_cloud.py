import base64
import hashlib

from harbor import cloud
from tests.test_admin import phone as phone
from tests.test_server import client as client


def test_link_scope(client, monkeypatch):
    client.upload(b"first", 5)
    payload = dict(path="f", hours=1, password="private test password")

    def link():
        url = client.post_json("links", **payload).json["url"]
        key, secret = url.split("/")[-2:]
        return dict(id=key, secret=secret, password=payload["password"])

    def receive(data):
        visitor = client.application.test_client()
        return visitor.post("/api/v1/receive", json=data, headers={"X-Harbor": "1"})

    data = link()
    assert receive(dict(data, password="bad")).status_code == 403
    with receive(data) as response:
        assert response.data == b"first"
    assert client.post_json("links", revoke=data["id"]).status_code == 200
    assert receive(data).status_code == 410
    changed = link()
    client.upload(b"other", 5)
    assert receive(changed).status_code == 410
    expired = link()
    now = cloud.time.time()
    monkeypatch.setattr(cloud.time, "time", lambda: now + 3601)
    assert receive(expired).status_code == 410


def test_device_delivery_and_resume(client, phone, tmp_path):
    client.upload(b"first", 5)
    assert (
        client.post_json("links", path="f", device=phone.device, hours=1).status_code
        == 200
    )
    item = phone.get("/api/v1/links").json[0]
    url = "/api/v1/inbox/" + item["id"]
    with phone.get(url) as download:
        assert download.data == b"first"
    info = dict(name="clip.mp4", size=6, md5=hashlib.md5(b"123456").hexdigest())

    def send(**d):
        return phone.post("/api/v1/camera", json={**info, **d})

    chunk = base64.b64encode(b"123").decode()
    assert send(offset=0, chunk=chunk).json["offset"] == 3
    assert send(offset=0, chunk=chunk).status_code == 409
    assert send().json["offset"] == 3
    assert send(offset=3, chunk=base64.b64encode(b"456").decode()).json["complete"]
    assert send().json["complete"]
    files = list((tmp_path / "Library").rglob("*.mp4"))
    assert len(files) == 1 and files[0].read_bytes() == b"123456"
    assert send(name="../clip.mp4").status_code == 400
    client.post_json("permissions", id=phone.device, role="operator")
    assert send().status_code == 403
    client.post_json("revoke", id=phone.device)
    assert phone.get(url).status_code == 401
    assert send().status_code == 401


def test_clipboard(client, phone, tmp_path, monkeypatch):
    def put():
        assert (
            client.post_json(
                "clipboard", device=phone.device, text="not in state"
            ).status_code
            == 200
        )

    def get():
        return phone.post("/api/v1/clipboard", json={}).json["text"]

    put()
    assert "not in state" not in (tmp_path / "state.json").read_text()
    assert get() == "not in state" and get() == ""
    put()
    now = cloud.time.time()
    monkeypatch.setattr(cloud.time, "time", lambda: now + 121)
    assert get() == ""
