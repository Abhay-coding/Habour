import time

import pytest

from harbor import backup, coordination
from harbor.engine import write
from harbor.scheduler import DEFAULTS, Scheduler
from tests.test_compute import HOST
from tests.test_predictive import history, hour_start
from tests.test_server import client as client


def test_duration_history_and_margin():
    data = {}
    for seconds in [500, 10, 20, 30, 40, 1000]:
        coordination.remember(data, "transcode", seconds, 10)
    assert len(data["transcode"]) == 5
    assert coordination.estimate(data, "transcode", 100) == 300
    assert coordination.fits(100, 520, 300)
    assert not coordination.fits(100, 519, 300)
    assert not coordination.fits(100, 1299, 1000)
    assert (
        coordination.deadline(
            dict(enabled=True, risk={"at": 5100}, routine={"at": 3900}), DEFAULTS, 100
        )
        == 2100
    )


def scan(q):
    for i in range(90):
        (q.library.root / f"item{i}").write_text("a")
    q.state["prefs"]["autoIndex"] = True
    now = int(time.time())
    q.metrics = dict(HOST, at=now)
    return q.enqueue("index"), now


@pytest.mark.parametrize("changed", [False, True])
def test_reopen_scan(client, tmp_path, changed):
    q = client.application.extensions["compute"]
    job, now = scan(q)
    q.tick(now)
    assert job["count"] == 64 and not q.search("item")
    name = q.db.execute("SELECT path FROM staging ORDER BY rowid LIMIT 1").fetchone()[0]
    q.db.close()
    q.slot.release()
    if changed:
        (q.library.root / name).write_text("changed")
    new = Scheduler(tmp_path, q.library)
    new.metrics = q.metrics
    new.tick(now + 1)
    job = new.jobs[0]
    assert not new.search("item")
    if changed:
        assert job["count"] == 0
        new.tick(now + 2)
    else:
        assert job["reason"] == "Resumed verified index"
    new.tick(now + 3)
    assert job["state"] == "Ready"
    assert new.db.execute("SELECT count(*) FROM files").fetchone()[0] == 90
    assert new.db.execute("SELECT size FROM files WHERE path=?", (name,)).fetchone()[
        0
    ] == (7 if changed else 1)
    assert new.state["durations"]["index"]
    new.db.close()


def test_interrupt_and_exclusion(client, tmp_path):
    q = client.application.extensions["compute"]
    job, now = scan(q)
    other = coordination.Slot(tmp_path)
    assert other.acquire()
    q.tick(now)
    assert "Backup" in job["reason"]
    other.release()
    q.tick(now + 1)
    assert backup.scheduled(tmp_path) == "Waiting for local work"
    q.playing = now + 3
    q.tick(now + 2)
    assert "playback" in job["reason"] and other.acquire()
    other.release()
    q.metrics["battery"] = True
    q.tick(now + 3)
    assert q.scanner is None and "AC power" in job["reason"]
    q.metrics = dict(HOST, at=now + 20)
    q.tick(now + 20)
    assert job["reason"] == "Resumed verified index"
    q.control(job["id"], "pause")
    assert other.acquire()
    other.release()
    q.tick(now + 21)
    assert job["state"] == "Paused"


def test_short_window_and_owner_priority(client):
    q = client.application.extensions["compute"]
    job, now = scan(q)
    q.plan_at = now
    q.window_end = now + 330
    q.tick(now)
    assert "longer idle" in job["reason"]
    q.control(job["id"], "prioritize")
    q.metrics["taken"] = HOST["capacity"]
    q.tick(now + 1)
    assert "storage" in job["reason"]
    q.metrics = dict(HOST, at=now + 17)
    q.tick(now + 17)
    assert job["count"] == 64
    q.control(job["id"], "cancel")


def test_backup_window(tmp_path, monkeypatch):
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    now = int(time.time())
    write(
        tmp_path / "backup.json",
        dict(status="Verified", snapshot="b" * 64, verified=now, restoreBytes=100),
    )
    write(tmp_path / "backup-window.json", dict(ready=True, at=now, end=now + 950))
    assert backup.scheduled(tmp_path) == "Waiting for a longer idle window"
    assert backup.schedule_status(tmp_path, now + 1)["estimate"] == 900


def test_idle_window_limits_automatic_video(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = hour_start() + 3300
    q.metrics = dict(HOST, at=now)
    monkeypatch.setattr(q, "history", lambda: history(now - 3300))
    q.state["prefs"]["autoMedia"] = True
    job = q.enqueue("transcode", duration=120)
    calls = []
    monkeypatch.setattr(q, "media", calls.append)
    q.tick(now)
    assert q.window_end == now + 300
    assert not calls and "longer idle" in job["reason"]
    q.state["durations"] = {"transcode": [0.5]}
    q.tick(now + 1)
    assert calls == [job]
    q.playing = now + 15
    q.tick(now + 2)
    assert "playback" in job["reason"]
    q.control(job["id"], "cancel")
