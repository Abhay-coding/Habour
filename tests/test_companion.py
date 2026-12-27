"""What a paired phone can do with photos, files, text and laptop tools."""

import base64
import hashlib
import struct
import threading
import time

import pytest

from harbor import companion
from harbor.storage import Library
from tests.test_admin import phone as phone
from tests.test_server import client as client

OWN = (
    ("get", "library", None),
    ("get", "library/file?path=f", None),
    ("post", "send", dict(name="a.txt", size=1, md5="0" * 32)),
    ("post", "note", dict(text="hello")),
    ("post", "laptop", dict(op="ring")),
    ("get", "laptop", None),
)


def upload(phone, route, content, name, **extra):
    info = dict(name=name, size=len(content), md5=hashlib.md5(content).hexdigest(), **extra)
    return phone.post(
        "/api/v1/" + route, json=dict(info, offset=0, chunk=base64.b64encode(content).decode())
    )


@pytest.fixture
def own(client, phone):
    assert client.post_json("permissions", id=phone.device, role="own").status_code == 200
    return phone


def call(phone, method, route, body):
    return getattr(phone, method)("/api/v1/" + route, **({"json": body} if body else {}))


def test_a_trusted_phone_gains_nothing_until_the_owner_says_so(client, phone):
    client.upload(b"first", 5)
    assert not phone.get("/api/v1/metrics").json["own"]
    for item in OWN:
        assert call(phone, *item).status_code == 403, item
    client.post_json("permissions", id=phone.device, role="own")
    seen = phone.get("/api/v1/metrics").json
    assert seen["own"] and seen["role"] == "trusted" and seen["control"]
    assert client.get("/api/v1/home").json["phones"][0]["role"] == "own"
    assert phone.get("/api/v1/library").json["rows"][0]["name"] == "f"
    # Taking it back works at once.
    client.post_json("permissions", id=phone.device, role="trusted")
    for item in OWN:
        assert call(phone, *item).status_code == 403, item
    for method, route, body in OWN:
        guest = client.application.test_client()
        guest.environ_base["HTTP_X_HARBOR"] = "1"
        assert call(guest, method, route, body).status_code == 401


def test_photos_are_listed_newest_first_and_only_to_their_phone(client, phone, tmp_path):
    assert phone.get("/api/v1/photos").json == dict(total=0, bytes=0, photos=[])
    assert upload(phone, "camera", b"old", "old.jpg", taken=1_600_000_000).json["complete"]
    assert upload(phone, "camera", b"newer", "new.mp4", taken=1_700_000_000).json["complete"]
    assert upload(phone, "camera", b"odd", "odd.jpg", taken=10**12).json["complete"]
    seen = phone.get("/api/v1/photos").json
    assert seen["total"] == 3 and seen["bytes"] == 11
    assert [p["name"][33:] for p in seen["photos"]] == ["odd.jpg", "new.mp4", "old.jpg"]
    assert [p["video"] for p in seen["photos"]] == [False, True, False]
    assert seen["photos"][2]["at"] == 1_600_000_000
    assert phone.get("/api/v1/photos?from=2").json["photos"] == seen["photos"][2:]
    url = "/api/v1/photo/" + seen["photos"][2]["name"]
    for wanted in (url, url + "?small=1"):
        with phone.get(wanted) as reply:
            assert reply.data == b"old"
    for bad in ("state.json", "..%2Fstate.json", "0" * 32 + "-none.jpg", "0" * 32 + "-..%5Cx.jpg"):
        assert phone.get("/api/v1/photo/" + bad).status_code in (400, 404)
    client.post_json("permissions", id=phone.device, role="viewer")
    assert phone.get(url).status_code == phone.get("/api/v1/photos").status_code == 403


def jpeg(turn, order="<"):
    small = b"\xff\xd8small\xff\xd9"
    mark = b"II*\0" if order == "<" else b"MM\0*"
    tiff = mark + struct.pack(order + "I", 8)
    tiff += struct.pack(order + "HHHIHHI", 1, 0x112, 3, 1, turn, 0, 26)
    tiff += struct.pack(order + "HHHIIHHIII", 2, 0x201, 4, 1, 56, 0x202, 4, 1, len(small), 0)
    body = b"Exif\0\0" + tiff + small
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(body) + 2) + body + b"\xff\xd9", small


@pytest.mark.parametrize("order", "<>")
def test_small_pictures_come_from_the_photo_and_keep_their_turn(tmp_path, order):
    path = tmp_path / "a.jpg"
    whole, small = jpeg(6, order)
    path.write_bytes(whole)
    made = companion.preview(path)
    assert made.startswith(b"\xff\xd8\xff\xe1") and made.endswith(small[2:])
    assert struct.unpack(">H", made[30:32])[0] == 6
    # Damaged photos have no preview. They must never raise.
    for cut in range(len(whole)):
        path.write_bytes(whole[:cut])
        companion.preview(path)
    for at in range(12, 70):
        path.write_bytes(whole[:at] + b"\xff\xff\xff\xff" + whole[at + 4 :])
        companion.preview(path)


def test_files_can_be_browsed_searched_and_opened(client, own):
    client.file("mkdir", "Trips")
    client.upload(b"first", 5)
    client.file("move", "f", to="Trips/plan.txt")
    assert [r["name"] for r in own.get("/api/v1/library").json["rows"]] == ["Trips"]
    assert own.get("/api/v1/library?q=PLAN").json["rows"][0]["path"] == "Trips/plan.txt"
    with own.get("/api/v1/library/file?path=Trips/plan.txt") as reply:
        assert reply.data == b"first"
    for bad in ("../state.json", "Trips/../../state.json", "/etc", "C:/Windows/win.ini"):
        assert own.get("/api/v1/library?path=" + bad).status_code in (400, 404)
        assert own.get("/api/v1/library/file?path=" + bad).status_code in (400, 404)
    assert own.get("/api/v1/library/file?path=Trips").status_code == 404
    client.file("trash", "Trips/plan.txt")
    assert own.get("/api/v1/library?view=trash").json["rows"][0]["name"] == "Trips"


def test_sent_files_never_replace_anything(client, own, tmp_path):
    folder = tmp_path / "Library" / companion.INBOX
    assert upload(own, "send", b"one", "bill.tar.gz").json["path"] == "From phones/bill.tar.gz"
    assert upload(own, "send", b"two", "bill.tar.gz").json["path"] == "From phones/bill.tar (2).gz"
    assert upload(own, "send", b"three", "README").json["complete"]
    assert upload(own, "send", b"four", "README").json["path"] == "From phones/README (2)"
    assert (folder / "bill.tar.gz").read_bytes() == b"one"
    for bad in ("../a.txt", "a/b.txt", ".harbor-x", "", "x" * 130):
        assert upload(own, "send", b"bad", bad).status_code == 400
    wrong = dict(name="w.txt", size=3, md5="0" * 32, offset=0, chunk=base64.b64encode(b"bad").decode())
    assert own.post("/api/v1/send", json=wrong).status_code == 422
    assert not list(folder.glob(".harbor-*"))
    assert len(list(folder.iterdir())) == 4


def test_full_laptop_refuses_before_copying(client, own, monkeypatch):
    monkeypatch.setattr(Library, "free", lambda self: 2)
    assert upload(own, "send", b"three", "a.txt").status_code == 409


def test_asking_for_access(client, phone, monkeypatch):
    client.post_json("permissions", id=phone.device, role="viewer")
    ask = lambda: phone.post("/api/v1/ask", json={}).status_code
    asks = lambda: client.get("/api/v1/requests").json["asks"]
    assert asks() == [] and phone.get("/api/v1/requests").status_code == 401
    assert ask() == 200 and ask() == 200
    assert asks() == [dict(id=phone.device, name="Phone")]
    assert phone.get("/api/v1/metrics").json["asked"]
    # Asking alone changes nothing.
    assert phone.get("/api/v1/metrics").json["role"] == "viewer"
    client.post_json("requests", decline=phone.device)
    assert asks() == [] and ask() == 409
    now = time.time()
    monkeypatch.setattr(companion.time, "time", lambda: now + companion.WAIT + 5)
    assert ask() == 200 and len(asks()) == 1
    client.post_json("permissions", id=phone.device, role="own")
    assert asks() == [] and phone.get("/api/v1/metrics").json["own"]


def test_text_reaches_the_laptop_and_is_not_kept(client, own, tmp_path, monkeypatch):
    notes = lambda: client.get("/api/v1/requests").json["notes"]
    assert own.post("/api/v1/note", json=dict(text="gate 4821")).status_code == 200
    for bad in ("", "x" * 4097, 5, None):
        assert own.post("/api/v1/note", json=dict(text=bad)).status_code == 400
    note = notes()[0]
    assert (note["text"], note["name"]) == ("gate 4821", "Phone")
    assert "gate 4821" not in (tmp_path / "state.json").read_text()
    client.post_json("requests", note=note["id"])
    assert notes() == []
    own.post("/api/v1/note", json=dict(text="later"))
    client.post_json("permissions", id=own.device, role="viewer")
    assert notes() == []


def test_laptop_tools(client, own, monkeypatch):
    acts, rung, hold = client.application.extensions["laptop"], [], threading.Event()
    acts["ring"] = lambda: rung.append(1) or hold.wait(5)
    acts["lock"] = lambda: rung.append("lock")
    use = lambda op: own.post("/api/v1/laptop", json=dict(op=op)).status_code
    monkeypatch.setattr(companion, "tools", lambda: [])
    assert use("ring") == 409
    monkeypatch.setattr(companion, "tools", lambda: ["ring", "lock"])
    assert use("ring") == 200 and use("ring") == 200
    assert use("lock") == 200 and use("reboot") == 400
    assert rung == [1, "lock"]  # A second press does not start a second sound.
    hold.set()

    def refuse():
        raise OSError

    acts["lock"] = refuse
    assert use("lock") == 503
    assert companion.tone()[:4] == b"RIFF"


def test_paused_sharing_holds_files_and_photos(client, own):
    ticket = client.get("/api/v1/manage").json
    client.post("/api/v1/manage", json=dict(
        op="hold", scope="sharing", enabled=True, host=ticket["host"], ticket=ticket["ticket"]))
    for method, route, body in OWN[:4] + (("get", "photos", None),):
        assert call(own, method, route, body).status_code == 409, route


def test_pairing_tells_the_owner_which_phone_arrived(client, monkeypatch):
    import json

    from harbor import server

    seen, make = [], server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda raw: seen.append(raw) or make(raw))
    qr = client.post_json("qr").json
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"
    guest.post("/api/v1/pair", json=dict(json.loads(seen[-1]), name="Pixel"))
    reply = client.post_json("pair-status", id=qr["id"]).json
    assert reply["phone"] == client.get("/api/v1/home").json["phones"][0]["id"]
