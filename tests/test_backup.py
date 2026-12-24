import json
import os
import secrets
import shutil
import subprocess
import time

import pytest

from harbor.backup import (
    backup,
    rehearse,
    restore,
    scheduled,
    snapshots,
    status,
    suspicious,
    verify_latest,
)
from harbor.restore import wizard
from harbor.server import create_app


def test_coverage_reports_external_storage_and_stale_apps(tmp_path, monkeypatch):
    from harbor.backup import coverage
    from harbor.storage import Library

    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    library = Library(tmp_path)
    library.mount = "external"
    for name in ("media", "new"):
        folder = tmp_path / "projects" / name
        folder.mkdir(parents=True)
        (folder / "current.json").write_text('"active"')
    (tmp_path / "backup.json").write_text(json.dumps(dict(
        status="Verified", verified=time.time(), snapshot="old",
        coverage=dict(files=2, apps={"media": "snap-1000-abcdef"}))))
    (tmp_path / "backup-check.json").write_text(json.dumps(dict(
        snapshot="old", result="Failed", at=1001)))
    result = coverage(library)
    assert result["external"] and result["check"] == "Failed"
    assert [app["at"] for app in result["apps"]] == [1000, None]
    assert all(app["stale"] for app in result["apps"])


def test_change_guard(tmp_path):
    old = {f"Library/{i}": "original" for i in range(80)}
    assert suspicious(old, {})
    assert not suspicious(old, dict(list(old.items())[:61]))
    (tmp_path / "backup.json").write_text(
        json.dumps(dict(status="Verified", verified=time.time() - 37 * 3600))
    )
    assert status(tmp_path)["status"] == "Backup overdue"


def test_rehearsal_rejects_incomplete_owner_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    (tmp_path / "Library").mkdir()
    (tmp_path / "state.json").write_text(
        '{"name":"owner","auth":{},"password":"test-only"}'
    )
    with pytest.raises(ValueError, match="Settings are lost"):
        rehearse(tmp_path)


@pytest.mark.skipif(not shutil.which("restic"), reason="Needs restic")
def test_encrypted_roundtrip(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("RESTIC_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("RESTIC_REPOSITORY", str(tmp_path / "repo"))
    monkeypatch.setenv("RESTIC_PASSWORD", "test-only")
    monkeypatch.setenv("RESTIC_CACHE_DIR", str(tmp_path / "cache"))
    subprocess.run(["restic", "init"], check=True)
    home = tmp_path / "home"
    library = home / "Library"
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    app = create_app(home)
    try:
        response = app.test_client().post(
            "/api/v1/setup",
            json=dict(name="Owner", password=secrets.token_hex(20), code=app.config["SETUP_CODE"]),
            headers={"X-Harbor": "1"},
        )
        assert response.status_code == 200
    finally:
        app.extensions["compute"].db.close()
    for i in range(20):
        (library / str(i)).write_text("before")
    assert backup(home)
    assert status(home)["coverage"] == {"apps": {}, "files": 20}
    original = status(home)["snapshot"]
    assert scheduled(home) == "Waiting for an idle server"
    (home / "backup-window.json").write_text(
        json.dumps({"at": int(time.time()), "ready": True})
    )
    assert scheduled(home) == "Passed"
    assert scheduled(home) == "Scheduled"
    verify_latest(home)
    assert status(home)["recheck"] == "Passed"
    assert status(home)["startup"]
    assert snapshots()[0]["id"] == original
    for i in range(20):
        (library / str(i)).write_text("after")
    assert not backup(home)
    assert status(home)["status"] == "Paused for bulk changes"
    assert backup(home, approve=True, keep=2)
    restore(original, tmp_path / "check")
    assert (tmp_path / "check/kit/data/Library/0").read_text() == "before"
    target = tmp_path / "wizard-copy"
    app = wizard(target, "test-key", tmp_path)
    app.config["SERVER_NAME"] = "127.0.0.1"
    web = app.test_client()
    web.environ_base.update(HTTP_HOST="127.0.0.1", HTTP_X_RECOVERY="test-key")
    found = web.post("/recover/list", json={})
    assert found.status_code == 200
    assert original in {s["id"] for s in found.json["snapshots"]}
    verified = web.post("/recover/preview", json=dict(id=original))
    assert verified.json["count"] == 20
    assert not target.exists()
    ticket = verified.json["ticket"]
    assert (
        web.post("/recover/apply", json=dict(id=original, ticket=ticket)).status_code
        == 200
    )
    assert (target / "Library" / "0").read_text() == "before"
    assert (
        web.post("/recover/apply", json=dict(id=original, ticket=ticket)).status_code
        == 409
    )
    monkeypatch.setenv("RESTIC_PASSWORD", "wrong")
    with pytest.raises(subprocess.CalledProcessError):
        backup(home)
    assert status(home)["status"] == "Backup failed"


def test_two_way_sync(tmp_path):
    from harbor.sync import sync

    home = tmp_path / "home"
    docs = home / "Library" / "Docs"
    docs.mkdir(parents=True)
    peer = tmp_path / "other"
    peer.mkdir()
    (home / "backup.json").write_text(
        json.dumps(dict(status="Verified", verified=time.time()))
    )
    (docs / "report.txt").write_text("a")
    assert sync(home, "Docs", peer) == [("Send", "report.txt")]
    assert not (peer / "report.txt").exists()
    sync(home, "Docs", peer, True)
    (peer / "report.txt").write_text("b")
    sync(home, "Docs", peer, True)
    assert (docs / "report.txt").read_text() == "b"
    (peer / "report.txt").write_text("c")
    (docs / "report.txt").write_text("d")
    sync(home, "Docs", peer, True)
    for folder in (docs, peer):
        assert sorted(p.read_text() for p in folder.iterdir()) == ["c", "d"]


def test_wizard_denies_missing_key_and_unverified_restore(tmp_path):
    app = wizard(tmp_path / "new", "private", tmp_path)
    client = app.test_client()
    url = "http://127.0.0.1"
    assert client.post("/recover/list", base_url=url, json={}).status_code == 403
    headers = {"X-Recovery": "private"}
    assert (
        client.post(
            "/recover/list", base_url="http://other", headers=headers, json={}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/recover/apply", base_url=url, headers=headers, json={}
        ).status_code
        == 409
    )
    assert not (tmp_path / "new").exists()


def test_snapshot_cleanup_on_failure(tmp_path, monkeypatch):
    from pathlib import Path

    from harbor.backup import snapshot_source

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HARBOR_SNAPSHOT_DIR", str(tmp_path))
    orig = Path.stat
    from types import SimpleNamespace

    def stat(p, *args, **kwargs):
        result = orig(p, *args, **kwargs)
        if p == home:
            return SimpleNamespace(st_ino=256, st_mode=result.st_mode)
        return result

    monkeypatch.setattr(Path, "stat", stat)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, check: calls.append(args))
    with pytest.raises(RuntimeError):
        with snapshot_source(home) as path:
            assert path.parent == tmp_path
            raise RuntimeError
    assert calls[0][2:4] == ["snapshot", "-r"]
    assert calls[1] == ["btrfs", "subvolume", "delete", str(path)]


def test_duplicate_review(tmp_path):
    from harbor.backup import duplicate_groups
    from harbor.storage import Library

    lib = Library(tmp_path)
    assert not duplicate_groups(lib)
    for name in ("first", "second", "different"):
        (lib.root / name).write_text(name)
    (tmp_path / "last-inventory.json").write_text(
        json.dumps(
            {
                "Library/first": "a",
                "Library/second": "a",
                "Library/different": "b",
                "Library/removed": "a",
                "state.json": "a",
            }
        )
    )
    groups = duplicate_groups(lib)
    assert [[f["name"] for f in group] for group in groups] == [["first", "second"]]
    assert (lib.root / "second").read_text() == "second"
