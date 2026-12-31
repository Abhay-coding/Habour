"""One bad file, request or program must not take the rest of Harbor down."""

import http.client
import io
import os
import shutil
import threading
from pathlib import Path

import pytest

from harbor import protect, server, storage, worker
from harbor.server import create_app
from tests.test_admin import manage
from tests.test_compute import HOST
from tests.test_server import client as client
from tests.test_server import password

LARGE = b'{"password":"' + b"x" * (2 * 1024**2) + b'"}'


@pytest.fixture
def anonymous(client):
    guest = client.application.test_client()
    guest.environ_base["HTTP_X_HARBOR"] = "1"
    return guest


@pytest.mark.parametrize(
    "path", ["login", "setup", "recover", "pair", "receive", "worker/pair", "worker/poll", "manage"]
)
def test_large_anonymous_request_is_refused(anonymous, path):
    result = anonymous.post("/api/v1/" + path, data=LARGE, content_type="application/json")
    assert result.status_code == 413


def test_upload_body_is_not_read_before_sign_in(client, anonymous):
    sent = io.BytesIO(LARGE)
    result = anonymous.post(
        "/api/v1/file", input_stream=sent, content_length=len(LARGE), content_type="application/json"
    )
    assert result.status_code == 401 and sent.tell() == 0
    content = b"x" * (3 * 1024**2)
    assert client.upload(content, len(content)).status_code == 200


def test_damaged_app_does_not_hide_the_others(client, tmp_path):
    for name, pointer in (("music", '"harbor-gone"'), ("notes", "{"), ("photos", "5")):
        folder = tmp_path / "projects" / name
        folder.mkdir()
        (folder / "current.json").write_text(pointer)
    good = tmp_path / "projects" / "good" / "harbor-1"
    good.mkdir(parents=True)
    (good / "compose.json").write_text('{"services": {"a": {"ports": ["127.0.0.1:81:80"]}}, "volumes": {}}')
    (good.parent / "current.json").write_text('"harbor-1"')
    (tmp_path / "projects" / "Not an app").mkdir()
    found = {p["name"]: p for p in client.get("/api/v1/manage").json["projects"]}
    assert set(found) == {"good", "music", "notes", "photos"}
    assert found["good"]["ports"] == [81]
    assert all(found[n]["status"] == "Needs attention" for n in ("music", "notes", "photos"))
    client.application.extensions["monitor"]()
    incidents = client.get("/api/v1/manage").json["incidents"]
    assert incidents["app-music"]["text"] == "music needs attention"


def test_damaged_catalog_file_is_skipped_and_kept(client, tmp_path):
    folder = tmp_path / "catalog"
    folder.mkdir()
    (folder / "bad.yaml").write_text("services: [")
    (folder / "Wrong Name.yaml").write_text("x")
    (folder / "binary.yaml").write_bytes(b"\xff\xfe\x00")
    result = client.get("/api/v1/manage")
    assert result.status_code == 200 and set(result.json["catalog"]) == {"navidrome", "database"}
    raw = "services:\n  app:\n    image: alpine:3.22"
    assert manage(client, "source", compose=raw, name="bad").status_code == 400
    assert (folder / "bad.yaml").read_text() == "services: ["


def damage_header(path):
    path.write_bytes(b"garbage" * 2000)


def damage_page(path):
    raw = bytearray(path.read_bytes())
    raw[4096 : 4096 * 12] = os.urandom(4096 * 11)
    path.write_bytes(raw)


@pytest.mark.parametrize("damage", [damage_header, damage_page])
def test_damaged_search_database_does_not_stop_harbor(client, tmp_path, damage):
    q = client.application.extensions["compute"]
    with q.db:
        q.db.executemany("INSERT INTO files VALUES (?,1,1,'x')", [(f"f{i}",) for i in range(3000)])
    q.state["indexed"] = 5
    q.save()
    q.db.close()
    path = tmp_path / "index.sqlite"
    damage(path)
    broken = path.read_bytes()
    # A leftover journal must never be replayed into the new file.
    (tmp_path / "index.sqlite-journal").write_bytes(b"old journal")
    app = create_app(tmp_path)
    again = app.extensions["compute"]
    try:
        assert not again.search("f1") and again.state["indexed"] == 0
        assert "damaged" in again.state["events"][0]["text"]
        kept = list(tmp_path.glob("index.damaged-*.sqlite"))
        assert len(kept) == 1 and kept[0].read_bytes() == broken
        c = app.test_client()
        c.environ_base["HTTP_X_HARBOR"] = "1"
        assert c.post("/api/v1/login", json=dict(password=password)).status_code == 200
        assert c.get("/api/v1/manage").status_code == 200
    finally:
        again.db.close()


def test_healthy_search_database_is_left_alone(client, tmp_path):
    q = client.application.extensions["compute"]
    with q.db:
        q.db.execute("INSERT INTO files VALUES ('kept.txt',1,1,'x')")
    q.db.close()
    again = create_app(tmp_path).extensions["compute"]
    assert again.search("kept") and not list(tmp_path.glob("index.damaged-*"))
    again.db.close()


def test_download_and_unknown_pages(client, tmp_path):
    (tmp_path / "Library" / "a.txt").write_text("content")
    with client.get("/api/v1/download?path=a.txt") as result:
        assert result.data == b"content"
    assert client.get("/api/v1/download?path=b.txt").status_code == 404
    assert client.get("/api/v1/download").status_code == 400
    assert client.get("/api/v1/nothing").status_code == 404


def test_archive_accepts_very_old_files(client, tmp_path):
    folder = tmp_path / "Library" / "old"
    folder.mkdir()
    (folder / "a.txt").write_text("hello")
    os.utime(folder / "a.txt", (100000, 100000))
    assert client.file("archive", "old").status_code == 200
    assert (tmp_path / "Library" / "old.zip").is_file()


def test_failed_version_copy_is_never_offered(client, tmp_path, monkeypatch):
    assert client.upload(b"original", 8).status_code == 200

    def full(source, target, **options):
        Path(target).write_bytes(b"ori")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(shutil, "copy2", full)
    assert client.upload(b"new", 3).status_code == 503
    assert (tmp_path / "Library" / "f").read_bytes() == b"original"
    assert not client.get("/api/v1/files?view=versions").json
    assert not list((tmp_path / ".harbor-history").iterdir())


@pytest.fixture
def locked(client, tmp_path, monkeypatch):
    """A library with one folder that Harbor may not open."""
    root = tmp_path / "Library"
    (root / "ok.txt").write_text("fine")
    (root / "private").mkdir()
    (root / "private" / "ok too.txt").write_text("hidden")
    state = {"on": True}
    iterdir = Path.iterdir

    def deny(path):
        if state["on"] and path.name == "private":
            raise PermissionError(13, "Access denied")
        return iterdir(path)

    monkeypatch.setattr(Path, "iterdir", deny)
    return state


def test_unreadable_folder_does_not_break_search(client, locked):
    assert [f["name"] for f in client.get("/api/v1/files?q=ok").json] == ["ok.txt"]
    # Opening the folder itself, or archiving it, still says what is wrong.
    assert client.get("/api/v1/files?path=private").status_code == 403
    assert client.file("archive", "private").status_code == 403


def test_vanished_file_does_not_break_the_folder(client, tmp_path, monkeypatch):
    for name in ("a.txt", "b.txt"):
        (tmp_path / "Library" / name).write_text("x")
    info = storage.Library.info

    def vanish(library, path):
        if path.name == "a.txt":
            raise FileNotFoundError(path)
        return info(library, path)

    monkeypatch.setattr(storage.Library, "info", vanish)
    assert [f["name"] for f in client.get("/api/v1/files").json] == ["b.txt"]
    assert [f["name"] for f in client.get("/api/v1/home").json["recent"]] == ["b.txt"]


def scan(q, now):
    q.sample(HOST, now)
    q.cooldown = 0
    job = q.enqueue("index")
    q.control(job["id"], "resume")
    for _ in range(20):
        q.tick(now)
        if job["state"] in ("Ready", "Failed"):
            break
    return job["state"]


def test_index_keeps_what_it_knew_about_an_unreadable_folder(client, locked, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(server.time.time())
    locked["on"] = False
    assert scan(q, now) == "Ready"
    assert len(q.search("ok")) == 2
    locked["on"] = True
    seen = []
    compare = protect.compare
    monkeypatch.setattr(protect, "compare", lambda db: seen.append(compare(db)) or seen[-1])
    assert scan(q, now) == "Ready"
    assert len(q.search("ok")) == 2
    assert seen[-1]["missing"] == 0


def test_index_is_kept_when_the_drive_disappears_during_a_scan(client, tmp_path, monkeypatch):
    q = client.application.extensions["compute"]
    (tmp_path / "Library" / "a.txt").write_text("x")
    now = int(server.time.time())
    assert scan(q, now) == "Ready"
    items = storage.Library.items

    def pulled(library, parent, *args):
        monkeypatch.setattr(storage.Library, "check", gone)
        return iter(())

    def gone(library):
        storage.abort(503, "Storage changed.")

    monkeypatch.setattr(storage.Library, "items", pulled)
    assert scan(q, now) != "Ready"
    monkeypatch.setattr(storage.Library, "items", items)
    assert q.db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


@pytest.mark.parametrize(
    "path,data",
    [
        ("recover", dict(code=5, password=password)),
        ("apps", dict(apps=[{}])),
        ("apps", dict(apps=["x"])),
        ("apps", dict(apps=[dict(name=5, url="http://a")])),
        ("apps", dict(apps=[dict(name="x", url="http://[bad")])),
        ("file", {}),
        ("file", dict(op="move", path="ok.txt")),
        ("file", dict(op="move", path="ok.txt", to=5)),
        ("file", dict(op="trash", path=5)),
        ("autonomy", dict(action="profile", value=[])),
    ],
)
def test_malformed_requests_get_a_clear_answer(client, tmp_path, path, data):
    (tmp_path / "Library" / "ok.txt").write_text("x")
    client.application.config["PROPAGATE_EXCEPTIONS"] = False
    assert client.post_json(path, **data).status_code in (400, 401)


def test_malformed_setup_and_alert(tmp_path, monkeypatch, client):
    client.application.config["PROPAGATE_EXCEPTIONS"] = False
    assert manage(client, "ack", incident=[]).status_code == 400
    nested = client.post("/api/v1/login", data="[" * 100000, content_type="application/json")
    assert nested.status_code == 400
    app = create_app(tmp_path / "second")
    c = app.test_client()
    c.environ_base["HTTP_X_HARBOR"] = "1"
    data = dict(name=None, password=password, code=app.config["SETUP_CODE"])
    assert c.post("/api/v1/setup", json=data).status_code == 400
    app.extensions["compute"].db.close()


def quick(app, path, status):
    """Ask from another thread and report whether an answer came at once."""
    answer = []
    asking = threading.Thread(
        target=lambda: answer.append(app.test_client().get(path).status_code), daemon=True
    )
    asking.start()
    asking.join(2)
    return answer == [status]


@pytest.mark.parametrize("work", ["archive", "search", "metrics", "readiness"])
def test_slow_work_does_not_hold_up_other_requests(client, tmp_path, monkeypatch, work):
    app = client.application
    (tmp_path / "Library" / "docs").mkdir()
    (tmp_path / "Library" / "docs" / "a.txt").write_text("x")
    answers = []

    def pause(original):
        def slow(*args, **options):
            if not answers:
                answers.append(None)
                # Signing in, controls and saving all need the lock this page takes.
                answers[0] = quick(app, "/api/v1/home", 401)
            return original(*args, **options)

        return slow

    if work == "archive":
        monkeypatch.setattr(storage.zipfile.ZipFile, "write", pause(storage.zipfile.ZipFile.write))
        assert client.file("archive", "docs").status_code == 200
    elif work == "search":
        monkeypatch.setattr(storage.Library, "info", pause(storage.Library.info))
        assert client.get("/api/v1/files?q=a").status_code == 200
    else:
        monkeypatch.setattr(server.psutil, "disk_usage", pause(server.psutil.disk_usage))
        assert client.get("/api/v1/" + work).status_code == 200
    assert answers == [True]


def test_health_check_answers_while_the_server_is_busy(client):
    guard = client.application.extensions["guard"]
    with guard:
        assert quick(client.application, "/api/v1/status", 200)
        assert not quick(client.application, "/api/v1/home", 401)


def test_archive_does_not_replace_a_file_made_meanwhile(client, tmp_path, monkeypatch):
    root = tmp_path / "Library"
    (root / "a.txt").write_text("x")
    write = storage.zipfile.ZipFile.write

    def race(archive, *args, **options):
        (root / "a.txt.zip").write_text("someone else's")
        return write(archive, *args, **options)

    monkeypatch.setattr(storage.zipfile.ZipFile, "write", race)
    assert client.file("archive", "a.txt").status_code == 409
    assert (root / "a.txt.zip").read_text() == "someone else's"
    assert not list(root.glob(".harbor-*"))


def test_worker_keeps_trying_after_an_interruption():
    stop, shown = threading.Event(), []
    stop.wait = lambda seconds: None

    class Client:
        results = [None, OSError(), http.client.HTTPException(), ValueError(), None, worker.Denied()]

        def once(self):
            result = self.results.pop(0)
            if result:
                raise result

    with pytest.raises(worker.Denied):
        worker.keep_working(Client(), stop, shown.append)
    assert shown == [True, False, False, False, True]


def test_unreadable_project_pointer_gives_a_clear_error(client, tmp_path, monkeypatch):
    engine = client.application.extensions["engine"]
    monkeypatch.setattr(engine, "enabled", True)
    folder = tmp_path / "projects" / "notes"
    folder.mkdir()
    (folder / "current.json").write_text("{")
    result = manage(client, "export", name="notes")
    assert result.status_code == 409 and "damaged" in result.json["error"]
