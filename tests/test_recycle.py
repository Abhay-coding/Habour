import json
import os
from types import SimpleNamespace

import pytest
from werkzeug.exceptions import ServiceUnavailable

from harbor import storage
from harbor.storage import Library
from tests.test_server import client as client

MONTH = 30 * 86400


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=2000000000)
    monkeypatch.setattr(storage, "time", SimpleNamespace(time=lambda: clock.now))
    return clock


def test_retention_from_deletion_not_modification(client, tmp_path, clock):
    client.upload(b"first", 5)
    client.upload(b"second", 6)
    source = tmp_path / "Library" / "f"
    os.utime(source, (1000000000, 1000000000))
    assert client.file("trash", "f").status_code == 200
    item = client.get("/api/v1/files?view=trash").json[0]
    assert item["deletedAt"] == clock.now and item["expiresAt"] == clock.now + MONTH
    purge = client.application.extensions["cleanup"]
    clock.now += MONTH - 1
    assert purge() == 0
    assert client.file("restore", id=item["id"]).status_code == 200
    assert source.read_bytes() == b"second"
    assert client.file("trash", "f").status_code == 200
    clock.now += 1
    assert purge() == 0
    clock.now += MONTH - 1
    key = next(
        d.name
        for d in (tmp_path / ".harbor-history").iterdir()
        if json.loads((d / "meta").read_text())["view"] == "trash"
    )
    assert client.file("restore", id=key).status_code == 410
    assert purge() == 1 and purge() == 0
    assert not (tmp_path / ".harbor-history" / key).exists()
    assert client.get("/api/v1/files?view=trash").json == []
    version = client.get("/api/v1/files?view=versions").json[0]
    assert client.file("restore", id=version["id"]).status_code == 200
    assert source.read_bytes() == b"first"


def test_upgrade_grace_and_restart(client, tmp_path, clock):
    lib = Library(tmp_path)
    folder = lib.root / "family"
    folder.mkdir()
    (folder / "photo.jpg").write_bytes(b"photo")
    client.file("trash", "family")
    record = next(lib.bin.iterdir())
    row = json.loads((record / "meta").read_text())
    row.pop("deletedAt")
    row["at"] = 1
    (record / "meta").write_text(json.dumps(row))
    clock.now += MONTH
    assert lib.expire_trash() == 0
    assert json.loads((record / "meta").read_text())["deletedAt"] == clock.now
    clock.now += MONTH - 1
    assert Library(tmp_path).expire_trash() == 0
    clock.now += 1
    assert Library(tmp_path).expire_trash() == 1
    assert not record.exists()


def test_storage_safety(client, tmp_path, clock, monkeypatch):
    lib = Library(tmp_path)
    client.file("mkdir", "Folder")
    client.file("trash", "Folder")
    record = next(lib.bin.iterdir())
    corrupt = lib.bin / ("a" * 24)
    corrupt.mkdir()
    (corrupt / "meta").write_text("bad json")
    (corrupt / "item").write_text("keep")
    clock.now += MONTH
    original = storage.os.path.ismount
    monkeypatch.setattr(
        storage.os.path, "ismount", lambda p: p == record / "item" or original(p)
    )
    assert lib.expire_trash() == 0
    assert (record / "item").is_dir()
    monkeypatch.setattr(storage.os.path, "ismount", original)
    lib.root.rename(tmp_path / "unmounted")
    with pytest.raises(ServiceUnavailable):
        lib.expire_trash()
    (tmp_path / "unmounted").rename(lib.root)
    (record / "item").rename(record / "expired")
    assert lib.expire_trash() == 1
    assert not record.exists()
    assert (corrupt / "item").read_text() == "keep"
