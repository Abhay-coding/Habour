import io
import threading
import zipfile
from types import SimpleNamespace

import pytest

from harbor import server
from harbor.server import create_app

password = "long testing password"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    monkeypatch.setenv("HARBOR_URL", "https://harbor.example")
    app = create_app(tmp_path)
    app.testing = True
    c = app.test_client()
    c.environ_base["HTTP_X_HARBOR"] = "1"
    c.post_json = lambda route, **data: c.post("/api/v1/" + route, json=data)
    c.file = lambda op, path="", **data: c.post_json("file", op=op, path=path, **data)
    c.upload = lambda content, size: c.post(
        "/api/v1/file",
        data=dict(
            op="upload",
            file=(io.BytesIO(content), "f"),
            path="f",
            size=size,
            replace="yes",
        ),
    )
    r = c.post_json(
        "setup", name="Owner", password=password, code=app.config["SETUP_CODE"]
    )
    assert r.status_code == 200
    c.recovery = r.json["recovery"]
    yield c
    app.extensions["compute"].db.close()


def test_auth_and_recovery(client):
    anon = client.application.test_client()
    for k in ["home", "files", "drives", "metrics", "download?path=f"]:
        assert anon.get("/api/v1/" + k).status_code == 401
    assert anon.post("/api/v1/logout").status_code == 403
    assert (
        client.post_json(
            "setup", code=client.application.config["SETUP_CODE"], password=password
        ).status_code
        == 401
    )
    assert client.post_json("logout").status_code == 200
    assert client.post_json("login", password=password).status_code == 200
    assert (
        client.post_json("recover", password=password, code=client.recovery).status_code
        == 200
    )
    assert (
        client.post_json("recover", password=password, code=client.recovery).status_code
        == 401
    )


def test_pair(client, monkeypatch):
    qr = server.segno.make
    payload = {}

    def capture(raw):
        payload.update(server.json.loads(raw))
        return qr(raw)

    monkeypatch.setattr(server.segno, "make", capture)
    assert client.post_json("qr").status_code == 200
    phone = client.application.test_client()
    phone.environ_base["HTTP_X_HARBOR"] = "1"
    res = phone.post("/api/v1/pair", json=payload)
    assert phone.post("/api/v1/pair", json=payload).status_code == 401
    phone.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + res.json["token"]
    assert phone.get("/api/v1/metrics").status_code == 200
    assert phone.get("/api/v1/home").status_code == 401
    assert phone.get("/api/v1/files").status_code == 401
    client.post_json("revoke", id=client.get("/api/v1/home").json["phones"][0]["id"])
    assert phone.get("/api/v1/metrics").status_code == 401


@pytest.mark.parametrize(
    "bad", ["../private", "a/../test", "/absolute", "a:b", "a\\b", ".harbor-history"]
)
def test_bounds(client, bad):
    assert client.file("mkdir", bad).status_code == 400


def test_file_lifecycle(client):
    assert client.upload(b"first", 5).status_code == 200
    assert client.upload(b"incomplete", 50).status_code == 400
    assert client.get("/api/v1/download?path=f").data == b"first"
    assert client.upload(b"second", 6).status_code == 200
    version = client.get("/api/v1/files?view=versions").json[0]
    assert client.file("restore", id=version["id"], to="original").status_code == 200
    assert client.get("/api/v1/download?path=original").data == b"first"
    assert client.file("mkdir", "Folder").status_code == 200
    assert client.file("move", "f", to="Folder/file").status_code == 200
    assert client.get("/api/v1/files?q=file").json[0]["path"] == "Folder/file"
    assert client.file("archive", "Folder").status_code == 200
    data = client.get("/api/v1/download?path=Folder.zip").data
    assert zipfile.ZipFile(io.BytesIO(data)).read("Folder/file") == b"second"
    assert client.file("trash", "Folder").status_code == 200
    item = client.get("/api/v1/files?view=trash").json[0]
    assert client.file("restore", id=item["id"]).status_code == 200
    assert client.file("share", "Folder").status_code == 200
    assert client.file("trash", "Folder").status_code == 409


def test_missing_mount(client, tmp_path):
    (tmp_path / "Library").rename(tmp_path / "removed")
    assert client.file("mkdir", "No").status_code == 503
    assert not (tmp_path / "Library").exists()


def test_persistent_settings(client, tmp_path):
    assert client.post_json("prefs", wide="cpu", light=True).status_code == 200
    restarted = create_app(tmp_path).test_client()
    restarted.environ_base["HTTP_X_HARBOR"] = "1"
    assert (
        restarted.post("/api/v1/login", json={"password": password}).status_code == 200
    )
    assert restarted.get("/api/v1/home").json["prefs"] == dict(wide="cpu", light=True)


def test_mount_required(client, monkeypatch, tmp_path):
    unmounted = tmp_path / "empty-mount"
    unmounted.mkdir()
    monkeypatch.setenv("HARBOR_MOUNT", str(unmounted))
    from werkzeug.exceptions import ServiceUnavailable

    with pytest.raises(ServiceUnavailable):
        create_app(tmp_path)
    assert not list(unmounted.iterdir())


def test_symbolic_link(client, tmp_path):
    try:
        (tmp_path / "Library" / "link").symlink_to(tmp_path / "state.json")
    except OSError:
        pytest.skip("Symlink creation unavailable")
    assert client.get("/api/v1/download?path=link").status_code == 403
    assert not client.get("/api/v1/files").json


def test_host_inventory(client):
    assert client.get("/api/v1/drives").status_code == 200
    assert client.get("/api/v1/metrics").json["capacity"] > 0


def test_gpu_optional(monkeypatch):
    monkeypatch.setattr(server.shutil, "which", lambda name: None)
    assert server.gpu_usage() is None
    monkeypatch.setattr(server.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        server.subprocess,
        "run",
        lambda *args, **kw: server.subprocess.CompletedProcess([], 0, "5\n51\n"),
    )
    assert server.gpu_usage() == 51


@pytest.mark.parametrize("hardware", ["available", "missing_tool", "no_device"])
def test_dashboard_shares_a_gpu_probe_without_waiting(client, monkeypatch, hardware):
    available = hardware == "available"
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls = []
    which = server.shutil.which

    def find(name):
        if name != "nvidia-smi":
            return which(name)
        calls.append(name)
        started.set()
        assert release.wait(5)
        return None if hardware == "missing_tool" else name

    refresh = server.DashboardGPU.refresh

    def mark_finished(cache):
        try:
            refresh(cache)
        finally:
            finished.set()

    monkeypatch.setattr(server.shutil, "which", find)
    monkeypatch.setattr(server.DashboardGPU, "refresh", mark_finished)
    run = server.subprocess.run

    def gpu_result(args, **options):
        if args[0] != "nvidia-smi":
            return run(args, **options)
        assert hardware != "missing_tool"
        if not available:
            raise server.subprocess.CalledProcessError(1, args, stderr="No devices were found")
        return server.subprocess.CompletedProcess(args, 0, "51\n")

    monkeypatch.setattr(server.subprocess, "run", gpu_result)

    try:
        first = client.get("/api/v1/metrics")
        assert first.status_code == 200
        assert first.json["gpu_status"] == "checking"
        assert first.json["gpu"] is None
        assert first.json["capacity"] > 0
        assert started.wait(5)
        assert not finished.is_set()
        other = client.get("/api/v1/readiness")
        assert other.status_code == 200
        assert other.json["gpu"] is None
        assert calls == ["nvidia-smi"]
    finally:
        release.set()
        assert finished.wait(5)

    for page in ("metrics", "readiness"):
        result = client.get("/api/v1/" + page).json
        assert result["gpu"] == (51 if available else None)
        assert result["gpu_status"] == ("current" if available else "unavailable")
        assert (result["gpu_sampled_at"] is not None) == available
    assert calls == ["nvidia-smi"]


def test_gpu_cache_retains_the_last_success_after_a_failed_refresh(monkeypatch):
    readings = iter([0, None, 51])
    clock = SimpleNamespace(now=100)
    monkeypatch.setattr(server, "time", SimpleNamespace(
        monotonic=lambda: clock.now, time=lambda: clock.now + 1000,
    ))
    monkeypatch.setattr(server, "gpu_usage", lambda: next(readings))
    gpu = server.DashboardGPU(server.Flask(__name__).logger)
    gpu.refresh()
    assert gpu.read() == dict(gpu=0, gpu_sampled_at=1100, gpu_status="current")
    clock.now += 5
    gpu.refresh()
    assert gpu.read() == dict(gpu=0, gpu_sampled_at=1100, gpu_status="stale")
    clock.now += 30
    gpu.refresh()
    assert gpu.read() == dict(gpu=51, gpu_sampled_at=1135, gpu_status="current")


def test_home_widget_order_and_widths_survive_restart(client, tmp_path):
    widgets = [
        dict(key="disk", size="full"),
        dict(key="cpu", size="wide"),
        dict(key="ram", size="hidden"),
    ]
    assert client.post_json("prefs", widgets=widgets, motion=True).status_code == 200
    for invalid in (None, "cpu", widgets[:2], [widgets[0]] * 3,
                    [*widgets[:2], dict(key="ram", size="bad")]):
        assert client.post_json("prefs", widgets=invalid).status_code == 400
    app = create_app(tmp_path)
    try:
        restarted = app.test_client()
        restarted.environ_base["HTTP_X_HARBOR"] = "1"
        assert restarted.post("/api/v1/login", json={"password": password}).status_code == 200
        assert restarted.get("/api/v1/home").json["prefs"] == dict(widgets=widgets, motion=True)
    finally:
        app.extensions["compute"].db.close()


def test_upload_space_and_interruption(client, tmp_path, monkeypatch):
    from types import SimpleNamespace

    assert client.upload(b"first", 5).status_code == 200
    monkeypatch.setattr(server.psutil, "disk_usage", lambda path: SimpleNamespace(free=6))
    result = client.upload(b"second", 6)
    assert result.status_code == 409 and "free space" in result.json["error"]
    assert client.upload(b"x", "wrong").status_code == 400
    assert client.upload(b"", 1).status_code == 400
    assert (tmp_path / "Library" / "f").read_bytes() == b"first"
    assert not list((tmp_path / "Library").glob(".harbor-*"))
    assert not client.get("/api/v1/files?view=versions").json


def test_missing_mount_before_upload_commit(client, tmp_path, monkeypatch):
    from flask import abort
    from werkzeug.datastructures import FileStorage
    from harbor.storage import Library

    assert client.upload(b"first", 5).status_code == 200
    save = FileStorage.save

    def disconnected(library):
        abort(503, "Storage mount missing.")

    def interrupt(file, destination):
        save(file, destination)
        monkeypatch.setattr(Library, "check", disconnected)

    monkeypatch.setattr(FileStorage, "save", interrupt)
    assert client.upload(b"replacement", 11).status_code == 503
    assert (tmp_path / "Library" / "f").read_bytes() == b"first"
    assert not list((tmp_path / "Library").glob(".harbor-*"))
    assert not list((tmp_path / ".harbor-history").iterdir())


def test_failed_share_keeps_previous_config(client, tmp_path, monkeypatch):
    from pathlib import Path

    assert client.file("mkdir", "Docs").status_code == 200
    assert client.file("share", "Docs").status_code == 200
    previous = (tmp_path / "samba.conf").read_bytes()
    replace = Path.replace

    def deny_config(path, target):
        if path.name == "samba.tmp":
            raise PermissionError()
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", deny_config)
    result = client.file("share", "Docs")
    assert result.status_code == 403
    assert client.get("/api/v1/home").json["shares"] == ["Docs"]
    assert (tmp_path / "samba.conf").read_bytes() == previous
    assert client.file("trash", "Docs").status_code == 409
