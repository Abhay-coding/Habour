import json
import os
import time

import pytest

from harbor import backup, points, protect, sync
from tests.test_compute import HOST
from tests.test_server import client as client

DAY = 86400


def fill(folder, count=60):
    folder.mkdir(exist_ok=True)
    for i in range(count):
        (folder / f"f{i}.txt").write_text(str(i))


def scan(q):
    q.state["prefs"]["autoIndex"] = True
    job = q.enqueue("index")
    now = int(time.time())
    for i in range(20):
        q.observe(dict(HOST, at=now + i), now + i)
        q.tick(now + i)
        if job["state"] == "Ready":
            break
    assert job["state"] == "Ready"
    q.jobs.clear()


def test_bulk_deletion_pauses_sync_and_cleanup(client, tmp_path):
    app = client.application
    q = app.extensions["compute"]
    folder = tmp_path / "Library" / "docs"
    fill(folder)
    scan(q)
    assert not q.state.get("guard")
    for i in range(30):
        (folder / f"f{i}.txt").unlink()
    scan(q)
    guard = q.state["guard"]
    assert (guard["missing"], guard["changed"], guard["total"]) == (30, 0, 60)
    assert protect.active(tmp_path)
    peer = tmp_path.parent / (tmp_path.name + "-peer")
    peer.mkdir()
    with pytest.raises(ValueError, match="paused sync"):
        sync.sync(tmp_path, "docs", peer, True)
    # Deleted files stay in the recycle bin while the review is open.
    called = []
    q.library.expire_trash = lambda: called.append(1) or 0
    app.extensions["cleanup"]()
    assert not called
    post = client.post("/api/v1/autonomy", json=dict(action="reviewed"))
    assert post.status_code == 200 and not protect.active(tmp_path)
    app.extensions["cleanup"]()
    assert called


def test_moving_a_folder_is_not_a_loss(client, tmp_path):
    q = client.application.extensions["compute"]
    folder = tmp_path / "Library" / "docs"
    fill(folder)
    scan(q)
    folder.rename(folder.with_name("papers"))
    scan(q)
    assert not q.state.get("guard")


def test_small_edits_do_not_raise_an_alarm(client, tmp_path):
    q = client.application.extensions["compute"]
    folder = tmp_path / "Library" / "docs"
    fill(folder)
    scan(q)
    for i in range(10):
        (folder / f"f{i}.txt").write_text("changed text")
    scan(q)
    assert not q.state.get("guard")


def test_watcher_samples_between_scans(client, tmp_path):
    q = client.application.extensions["compute"]
    folder = tmp_path / "Library" / "docs"
    fill(folder)
    scan(q)
    now = time.time()
    watcher = protect.Watcher()
    watcher.step(q, now)
    assert not q.state.get("guard")
    for file in folder.iterdir():
        file.write_text("encrypted")
    watcher.step(q, now + 60)
    assert not q.state.get("guard")  # Checks only every half hour.
    watcher.step(q, now + protect.EVERY)
    assert q.state["guard"]["sampled"]


def test_a_missing_drive_is_not_a_deletion(client, tmp_path, monkeypatch):
    q = client.application.extensions["compute"]
    fill(tmp_path / "Library" / "docs")
    scan(q)

    def gone():
        raise OSError("drive missing")

    monkeypatch.setattr(q.library, "check", gone)
    protect.Watcher().step(q, time.time())
    assert not q.state.get("guard")


def test_restore_checks_count_once(client):
    q = client.application.extensions["compute"]
    report = dict(checked=1000, recheck="Passed")
    for _ in range(3):
        protect.note_check(q, report, 2000)
    protect.note_check(q, dict(checked=1500, recheck="Failed"), 2000)
    assert q.state["checks"] == [dict(at=1000, ok=True), dict(at=1500, ok=False)]


def test_selected_files(client, tmp_path):
    fill(tmp_path / "Library" / "docs", 3)

    def post(paths):
        return client.post(
            "/api/v1/autonomy", json=dict(action="paths", paths=paths)
        ).status_code

    assert post(["docs", "docs/f1.txt"]) == 200
    assert post(["missing"]) == 404
    assert post(["../state.json"]) in (400, 403, 404)
    assert post(["docs"] * 6) == 400 and post("docs") == 400
    names = {"Library/docs/f1.txt": "a", "Library/docs/f2.txt": "b", "state.json": "c"}
    assert backup.selected(names, tmp_path) == {"docs": 2, "docs/f1.txt": 1}


def test_readiness_reports_facts(client, tmp_path):
    app = client.application
    q, engine = app.extensions["compute"], app.extensions["engine"]
    now = time.time()
    empty = protect.readiness(q, tmp_path, engine, dict(status="Not configured"), now)
    assert empty["ready"] == 0 and empty["total"] == 4
    points.capture(tmp_path, "test", now)
    q.state["drillPaths"] = ["docs"]
    report = dict(
        status="Verified", verified=now, checked=now, recheck="Passed", selected={}
    )
    rows = protect.readiness(q, tmp_path, engine, report, now)["rows"]
    assert [r["ok"] for r in rows] == [True, True, True, False, False]
    assert "not in the last checked backup" in rows[-1]["text"]


def test_copy_growth_is_only_reported(tmp_path):
    def rows(*sizes):
        return [dict(stats=dict(copies=s)) for s in sizes]

    assert protect.growth([], 100)["bytes"] is None
    assert not protect.growth(rows(10), 100)["warning"]
    assert protect.growth(rows(30), 100)["warning"]
    gb = 1024**3
    assert protect.growth(rows(*[4 * gb] * 30, 12 * gb), 1000 * gb)["warning"]
    (tmp_path / "recovery-points").mkdir()
    file = tmp_path / "recovery-points" / "a.json"
    file.write_text("x" * 100)
    assert protect.footprint(tmp_path) == 100 and file.exists()


def test_settings_are_saved_before_an_app_change(client, tmp_path):
    protect.before(tmp_path, "Before update", time.time())
    assert points.points(tmp_path)[0]["reason"] == "Before update"
    q = client.application.extensions["compute"]
    q.state["checks"] = "broken"
    os.utime(tmp_path)
    assert json.loads((tmp_path / "state.json").read_text("utf8"))["name"]
