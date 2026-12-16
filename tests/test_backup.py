import json
import os
import shutil
import subprocess
import time

import pytest

from harbor.backup import backup, restore, snapshots, status, suspicious


def test_change_guard(tmp_path):
    old = {f"Library/{i}": "original" for i in range(80)}
    assert suspicious(old, {})
    assert not suspicious(old, dict(list(old.items())[:61]))
    (tmp_path / "backup.json").write_text(
        json.dumps(dict(status="Verified", verified=time.time() - 37 * 3600))
    )
    assert status(tmp_path)["status"] == "Backup overdue"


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
    library.mkdir(parents=True)
    (home / "state.json").write_text('{"name":"owner","auth":{}}')
    for i in range(20):
        (library / str(i)).write_text("before")
    assert backup(home)
    original = status(home)["snapshot"]
    assert snapshots()[0]["id"] == original
    for i in range(20):
        (library / str(i)).write_text("after")
    assert not backup(home)
    assert status(home)["status"] == "Paused for bulk changes"
    assert backup(home, approve=True, keep=2)
    restore(original, tmp_path / "check")
    assert (tmp_path / "check/kit/data/Library/0").read_text() == "before"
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
