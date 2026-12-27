"""Finding photos again, albums, the shared family folder and playing media in parts."""

import json
import time

import pytest

from harbor import gallery
from harbor.storage import Library
from tests.test_admin import phone as phone
from tests.test_companion import own as own, upload
from tests.test_server import client as client


def at(year, month=12, day=20, hour=12):
    return int(time.mktime((year, month, day, hour, 0, 0, 0, 0, -1)))


def pair(client, monkeypatch, role, name):
    """One more phone, with the access the owner picked."""
    from harbor import server

    seen, make = [], server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda raw: seen.append(raw) or make(raw))
    known = {p["id"] for p in client.get("/api/v1/home").json["phones"]}
    client.post_json("qr")
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"
    token = guest.post("/api/v1/pair", json=dict(json.loads(seen[-1]), name="Phone")).json["token"]
    guest.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    guest.device = next(
        p["id"] for p in client.get("/api/v1/home").json["phones"] if p["id"] not in known
    )
    assert client.post_json("permissions", id=guest.device, role=role, name=name).status_code == 200
    return guest


def names(phone, query=""):
    return [p["name"][33:] for p in phone.get("/api/v1/photos" + query).json["photos"]]


def change(phone, op, **data):
    return phone.post("/api/v1/albums", json=dict(op=op, **data))


@pytest.fixture
def filled(phone):
    for i, (name, taken) in enumerate([
        ("beach.jpg", at(2023)), ("walk.mp4", at(2023, 12, 21)),
        ("cake.jpg", at(2025, 5, 3)), ("IMG_2025.jpg", at(2021, 1, 9)),
    ]):
        assert upload(phone, "camera", b"photo%d" % i, name, taken=taken).json["complete"]
    phone.names = {p["name"][33:]: p["name"] for p in phone.get("/api/v1/photos").json["photos"]}
    return phone


@pytest.mark.parametrize("text, found", [
    ("december", {"beach.jpg", "walk.mp4"}), ("dec 2023 video", {"walk.mp4"}),
    ("20 December", {"beach.jpg"}), ("2025", {"cake.jpg", "IMG_2025.jpg"}),
    ("CAKE", {"cake.jpg"}), ("saturday", {"cake.jpg", "IMG_2025.jpg"}),
    ("holidays", {"beach.jpg"}), ("holidays 2025", set()), ("nothing", set()),
])
def test_search_uses_dates_names_and_albums(filled, text, found):
    change(filled, "create", name="Holidays", photos=[filled.names["beach.jpg"]])
    # 3 May 2025 and 9 January 2021 were both a Saturday.
    assert set(names(filled, "?q=" + text)) == found


def test_favourites_and_albums_only_remember_names(client, filled, tmp_path):
    one, two = filled.names["beach.jpg"], filled.names["cake.jpg"]
    assert change(filled, "favourite", photos=[one, two], on=True).status_code == 200
    assert change(filled, "favourite", photos=[two], on=False).status_code == 200
    assert names(filled, "?fav=1") == ["beach.jpg"]
    assert [p.get("fav") for p in filled.get("/api/v1/photos").json["photos"]] == [None, None, True, None]
    made = change(filled, "create", name="  Our   trip ", photos=[one, "0" * 32 + "-gone.jpg"]).json
    key = made["id"]
    assert made["albums"][0]["name"] == "Our trip" and made["albums"][0]["total"] == 1
    assert made["albums"][0]["cover"]["name"] == one
    change(filled, "add", id=key, photos=[two, one])
    assert names(filled, "?album=" + key) == ["cake.jpg", "beach.jpg"]
    change(filled, "remove", id=key, photos=[one])
    assert names(filled, "?album=" + key) == ["cake.jpg"]
    assert change(filled, "create", name="our TRIP").status_code == 409
    assert change(filled, "rename", id=key, name="Birthday").json["albums"][0]["name"] == "Birthday"
    # A restart keeps them, and deleting an album leaves every photo where it is.
    assert gallery.Notes(tmp_path).data["phones"][filled.device]["albums"][key]["name"] == "Birthday"
    assert change(filled, "delete", id=key).json["albums"] == []
    assert filled.get("/api/v1/photos").json["total"] == 4
    assert filled.get("/api/v1/photos?album=" + key).status_code == 404


def test_bad_album_requests_change_nothing(filled, monkeypatch):
    for data in (
        dict(op="create", name=""), dict(op="create", name="x" * 49), dict(op="create", name=5),
        dict(op="create", name="a", photos=["../state.json"]), dict(op="create", name="a", photos="x"),
        dict(op="favourite", photos=[5], on=True), dict(op="wipe"), dict(),
    ):
        assert filled.post("/api/v1/albums", json=data).status_code == 400, data
    for op in ("rename", "delete", "add", "remove"):
        assert change(filled, op, id="nope", name="a").status_code == 404
        assert change(filled, op, id=["x"], name="a").status_code == 404
    monkeypatch.setattr(gallery, "ENTRIES", 1)
    assert change(filled, "favourite", photos=list(filled.names.values()), on=True).status_code == 409
    monkeypatch.setattr(gallery, "ALBUMS", 0)
    assert change(filled, "create", name="a").status_code == 409
    assert filled.get("/api/v1/albums").json["albums"] == []


def test_damaged_album_file_is_kept_and_does_not_stop_harbor(tmp_path):
    for bad in ("{", "[]", '{"phones": 1, "family": {}}', '{"phones": {"a": {}}, "family": {}}'):
        (tmp_path / "albums.json").write_text(bad)
        assert gallery.Notes(tmp_path).data == dict(phones={}, family={})
        assert (tmp_path / "albums.damaged").read_text() == bad


def test_memories_come_from_the_latest_earlier_year(filled, monkeypatch):
    now = time.localtime(at(2026))
    row = lambda when, video=False: dict(at=when, video=video, name=str(when))
    rows = [row(at(2026)), row(at(2024), True), row(at(2024, hour=9)), row(at(2020)), row(at(2024, 12, 21))]
    found = gallery.memory(rows, now)
    assert (found["years"], found["total"], found["day"]) == (2, 2, "2024-12-20")
    assert found["cover"] is rows[2]
    assert gallery.memory(rows[:1], now) is None
    assert names(filled, "?day=2023-12-20") == ["beach.jpg"]
    assert names(filled, "?day=junk") == []


def test_albums_are_private_to_each_phone(client, filled, monkeypatch):
    key = change(filled, "create", name="Secret").json["id"]
    other = pair(client, monkeypatch, "trusted", "Other")
    assert other.get("/api/v1/albums").json["albums"] == []
    assert other.get("/api/v1/photos?album=" + key).status_code == 404
    assert change(other, "delete", id=key).status_code == 404
    for role in ("viewer", "operator", "family"):
        client.post_json("permissions", id=other.device, role=role)
        assert other.get("/api/v1/albums").status_code == 403
        assert change(other, "create", name="a").status_code == 403


def test_family_phone_sees_one_album_and_nothing_else(client, own, monkeypatch, tmp_path):
    upload(own, "camera", b"private", "private.jpg", taken=at(2024))
    upload(own, "camera", b"party", "party.jpg", taken=at(2024, 6))
    photo = {p["name"][33:]: p["name"] for p in own.get("/api/v1/photos").json["photos"]}
    client.post_json("permissions", id=own.device, role="own", name="Dad")
    assert own.post("/api/v1/family", json=dict(op="add", name=photo["party.jpg"])).status_code == 200
    assert own.post("/api/v1/family", json=dict(op="add", name=photo["party.jpg"])).status_code == 200
    mum = pair(client, monkeypatch, "family", "Mum")
    seen = mum.get("/api/v1/metrics").json
    assert seen["family"] and seen["role"] == "viewer" and not seen["own"] and not seen["control"]
    assert {p["role"] for p in client.get("/api/v1/home").json["phones"]} == {"own", "family"}
    rows = mum.get("/api/v1/family").json["photos"]
    assert [(r["name"][33:], r["by"], r["mine"]) for r in rows] == [("party.jpg", "Dad", False)]
    assert rows[0]["at"] == at(2024, 6)
    with mum.get("/api/v1/family/photo/" + rows[0]["name"]) as reply:
        assert reply.data == b"party"
    assert mum.get("/api/v1/family/photo/" + photo["private.jpg"]).status_code == 404
    for route in ("photos", "albums", "library", "photo/" + photo["private.jpg"], "library/file?path=x"):
        assert mum.get("/api/v1/" + route).status_code == 403, route
    assert mum.post("/api/v1/family", json=dict(op="add", name=photo["private.jpg"])).status_code == 403
    # Mum adds one, and may only take back her own.
    assert upload(mum, "family/send", b"hers", "my cat.JPG").json["complete"]
    assert upload(mum, "family/send", b"hers", "again.jpg").json["complete"]
    rows = mum.get("/api/v1/family").json["photos"]
    hers = next(r for r in rows if r["by"] == "Mum")
    assert hers["name"].endswith("-my_cat.JPG") and hers["mine"] and len(rows) == 2
    drop = lambda who, name: who.post("/api/v1/family", json=dict(op="remove", name=name)).status_code
    assert drop(mum, photo["party.jpg"]) == 403 and drop(mum, hers["name"]) == 200
    assert drop(own, photo["party.jpg"]) == 200 and drop(own, photo["party.jpg"]) == 404
    # Nothing is gone for good. The phone's own copy stays where it was.
    assert len(client.get("/api/v1/files?view=trash").json) == 2
    assert own.get("/api/v1/photos").json["total"] == 2
    client.post_json("permissions", id=mum.device, role="viewer")
    assert mum.get("/api/v1/family").status_code == 403
    assert not mum.get("/api/v1/metrics").json["family"]


def test_files_the_owner_drops_in_show_up_for_everyone(client, own, monkeypatch, tmp_path):
    folder = tmp_path / "Library" / gallery.FAMILY
    assert own.get("/api/v1/family").json["photos"] == []
    folder.mkdir()
    (folder / "Old wedding.jpg").write_bytes(b"old")
    (folder / "tax.pdf").write_bytes(b"no")
    (folder / ".harbor-x.jpg").write_bytes(b"no")
    (folder / "Sub.jpg").mkdir()
    mum = pair(client, monkeypatch, "family", "Mum")
    row, = mum.get("/api/v1/family").json["photos"]
    assert (row["name"], row["by"], row["mine"]) == ("Old wedding.jpg", "Laptop", False)
    with mum.get("/api/v1/family/photo/Old wedding.jpg") as reply:
        assert reply.data == b"old"
    for bad in ("tax.pdf", ".harbor-x.jpg", "Sub.jpg", "..%2F..%2Fstate.json", "..%5Cx.jpg", "CON.jpg"):
        assert mum.get("/api/v1/family/photo/" + bad).status_code in (400, 404), bad


def test_family_folder_never_fills_the_drive(client, own, monkeypatch, tmp_path):
    upload(own, "camera", b"party", "party.jpg")
    name = own.get("/api/v1/photos").json["photos"][0]["name"]
    monkeypatch.setattr(Library, "free", lambda self: gallery.SPARE)
    assert own.post("/api/v1/family", json=dict(op="add", name=name)).status_code == 409
    assert upload(own, "family/send", b"x", "a.jpg").status_code == 409
    for bad in ("a.exe", "", ".jpg/../x", "a"):
        assert upload(own, "family/send", b"x", bad).status_code in (400, 409)
    assert not (tmp_path / "Library" / gallery.FAMILY).exists()


def test_a_phone_keeps_its_name_unless_the_new_one_is_good(client, phone):
    assert client.post_json("permissions", id=phone.device, role="family", name="").status_code == 200
    for bad in ("x" * 49, " ", 5, "a\nb\0"):
        assert client.post_json("permissions", id=phone.device, role="family", name=bad).status_code == 400
    assert client.get("/api/v1/home").json["phones"][0]["name"] == "Phone"


@pytest.mark.parametrize("route", ["photo", "library", "family"])
def test_players_get_only_the_part_they_ask_for(client, own, route):
    movie = bytes(range(256)) * 40
    if route == "library":
        client.upload(movie, len(movie))
        url = "/api/v1/library/file?path=f"
    else:
        upload(own, "camera", movie, "film.mp4")
        name = own.get("/api/v1/photos").json["photos"][0]["name"]
        own.post("/api/v1/family", json=dict(op="add", name=name))
        url = "/api/v1/" + ("photo/" if route == "photo" else "family/photo/") + name
    part = lambda value: own.get(url, headers={"Range": value})
    with part("bytes=100-199") as reply:
        assert reply.status_code == 206 and reply.data == movie[100:200]
        assert reply.headers["Content-Range"] == f"bytes 100-199/{len(movie)}"
    with part(f"bytes={len(movie) - 6}-{len(movie) + 500}") as reply:
        assert reply.data == movie[-6:]
    with part("bytes=999999-") as reply:
        assert reply.status_code == 416
    with own.get(url) as reply:
        assert reply.status_code == 200 and reply.data == movie


def test_browsers_cannot_become_family_phones(client, monkeypatch):
    from harbor import server

    seen, make = [], server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda raw: seen.append(raw) or make(raw))
    client.post_json("qr", browser=True)
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"
    code = seen[-1].split("#pair/")[1]
    assert guest.post("/api/v1/pair", json=dict(code=code, browser=True)).status_code == 200
    browser, = client.get("/api/v1/home").json["phones"]
    assert client.post_json("permissions", id=browser["id"], role="family").status_code == 400
    assert client.get("/api/v1/home").json["phones"][0]["role"] == "viewer"


def test_todays_memory_is_offered_on_the_first_page_only(phone):
    now = time.localtime()
    year = now.tm_year - 4  # Also exists when today is 29 February.
    assert "memory" not in phone.get("/api/v1/photos").json
    upload(phone, "camera", b"then", "then.jpg", taken=at(year, now.tm_mon, now.tm_mday))
    found = phone.get("/api/v1/photos").json["memory"]
    assert (found["years"], found["total"]) == (4, 1)
    assert names(phone, "?day=" + found["day"]) == ["then.jpg"]
    assert "memory" not in phone.get("/api/v1/photos?from=1").json
