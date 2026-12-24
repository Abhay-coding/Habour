import pytest

from harbor import indexing
from tests.test_compute import HOST
from tests.test_server import client as client


@pytest.fixture
def scan(client):
    q = client.application.extensions["compute"]
    q.state["prefs"].update(autoIndex=True, quietStart=0, quietEnd=0)
    q.metrics = dict(HOST, at=100)
    q.plan_at = 100
    job = q.enqueue("index")
    job["state"] = "Running"
    assert q.pace.choose(q, job, 100) == 64
    for tick in range(6):
        q.pace.record(64, tick, 0.01)
    assert q.pace.choose(q, job, 106) == 96
    return q, job


def test_fast_scan_reverts_on_measured_slowdown(scan):
    q, job = scan
    for tick in range(6, 11):
        q.pace.record(96, tick, 0.02)
    assert q.pace.summary(q) == dict(phase="Faster", batch=96, baseline=64, rate=96)
    for tick in range(11, 16):
        q.pace.record(69, tick, 0.02)
    assert q.pace.choose(q, job, 116) == 64
    assert q.pace.summary(q)["phase"] == "Standard"


@pytest.mark.parametrize("condition", ["manual", "urgent", "learning", "disabled", "stale",
                                       "battery", "pressure", "heat", "long", "gap"])
def test_tuning_stops_when_conditions_change(scan, condition):
    q, job = scan
    if condition == "manual":
        job["background"] = False
    elif condition == "urgent":
        job["priority"] = 3
    elif condition == "learning":
        q.state["learningPaused"] = 105
    elif condition == "disabled":
        q.state["predictive"] = False
    elif condition == "stale":
        q.metrics["at"] = 50
    elif condition == "battery":
        q.metrics["battery"] = True
    elif condition == "pressure":
        q.metrics["cpu"] = 45
    elif condition == "heat":
        q.care.limit = "Approaching heat limit"
    elif condition == "long":
        q.pace.record(96, 6, 0.101)
    elif condition == "gap":
        q.pace.record(96, 15, 0.01)
    assert q.pace.choose(q, job, 107) == (16 if condition == "heat" else 64)


def test_scan_publishes_complete_catalog_after_trial(client, tmp_path, monkeypatch):
    q = client.application.extensions["compute"]
    q.state["prefs"].update(autoIndex=True, quietStart=0, quietEnd=0)
    job = q.enqueue("index")
    q.metrics = dict(HOST, at=100)
    q.plan_at = 100
    for number in range(1000):
        (tmp_path / "Library" / f"file{number}").touch()
    # A deterministic clock isolates indexing speed from antivirus and disk caches.
    clock = [100]
    monkeypatch.setattr("harbor.scheduler.time.perf_counter", lambda: clock[0])
    for step in range(11):
        clock[0] += 1
        q.tick(100 + step)
    assert q.pace.summary(q)["phase"] == "Faster"
    assert job["count"] == 6 * 64 + 5 * 96
    assert q.search("file999") == []
    q.care.limit = "Reserving CPU"
    q.tick(112)
    assert job["count"] == 880
    q.care.limit = ""
    for step in range(113, 117):
        q.tick(step)
    assert job["state"] == "Ready"
    assert q.db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1000
