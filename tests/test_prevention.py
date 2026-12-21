import json
import time
from types import SimpleNamespace

import pytest

from harbor import backup, health, maintenance
from harbor.backup import scheduled
from harbor.engine import write
from tests.test_compute import HOST
from tests.test_predictive import history, hour_start, store
from tests.test_server import client as client


def test_preventive_limits_expire_and_respect_settings(client):
    q = client.application.extensions["compute"]
    now = hour_start() + 2400
    store(q, history(hour_start() + 3600, cpu=96))
    q.last = now
    m = dict(HOST, at=now, cores=8, temp=45)
    q.observe(m, now)
    window = {}
    maintenance.alerts(q, now, window)
    assert not window["ready"]
    q.observe(m, now)
    assert "busy hour" in q.care.limit
    q.state["predictive"] = False
    q.observe(m, now)
    assert not q.care.limit
    q.state["predictive"] = True
    q.observe(m, now + 5000)
    assert not q.care.limit


def test_verification_window_requires_live_idle_host(client):
    q = client.application.extensions["compute"]
    now = time.time()
    q.observe(dict(HOST, at=now), now)
    window = {}
    maintenance.alerts(q, now, window)
    assert window["ready"]
    q.playing = now + 15
    maintenance.alerts(q, now, window)
    assert not window["ready"]
    maintenance.alerts(q, now + 100, window)
    assert not window["ready"]
    q.state["predictive"] = False
    maintenance.alerts(q, now, window)
    assert not window["ready"]


def test_scheduled_check_guards_and_retry(tmp_path, monkeypatch):
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    now = int(time.time())
    report = {
        "status": "Verified",
        "snapshot": "b" * 64,
        "verified": now,
        "restoreBytes": 100,
    }
    write(tmp_path / "backup.json", report)
    write(tmp_path / "last-inventory.json", {})
    write(tmp_path / "backup-window.json", {"ready": True, "at": now - 100})
    assert scheduled(tmp_path) == "Waiting for an idle server"
    write(tmp_path / "backup-window.json", {"ready": True, "at": now})
    disk = SimpleNamespace(free=500)
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: disk)
    assert scheduled(tmp_path) == "Insufficient temporary space"
    disk.free = 2 * 1024**3
    monkeypatch.setattr(backup, "restore", lambda snap, path: {"files": {"bad": 1}})
    with pytest.raises(ValueError):
        scheduled(tmp_path)
    assert backup.status(tmp_path)["recheck"] == "Failed"
    assert scheduled(tmp_path) == "Retry scheduled"
    assert json.loads((tmp_path / "backup.json").read_text()) == report


def test_score_groups_risks_and_reports_unknowns():
    now = int(time.time())
    view = {
        "storage": {
            "health": "Healthy",
            "backup": {"status": "Verified"},
            "schedule": {"status": "Passed"},
        },
        "network": {},
        "forecast": {"days": None},
        "predictive": {},
    }
    m = dict(HOST, at=now, temp=35)
    assert health.assess(view, m, {}, set(), now)["score"] == 100
    view["storage"]["health"] = "Needs attention"
    view["forecast"]["days"] = 2
    view["storage"]["backup"]["recheck"] = "Failed"
    result = health.assess(view, m, {"heat": "hot"}, {"docker", "app-music"}, now)
    assert result["score"] == 10
    assert len(result["findings"]) == 4
    assert result["status"] == "Needs attention"
    assert health.assess(view, m, {}, set(), now + 30)["score"] is None


def test_owner_overview_hides_snapshot_identifiers(client):
    q = client.application.extensions["compute"]
    now = time.time()
    q.observe(dict(HOST, at=now), now)
    result = client.get("/api/v1/compute").json
    assert result["health"]["score"] == 85
    assert result["health"]["unknown"]
    assert "snapshot" not in result["storage"]["backup"]
    assert "health" not in q.view(False)
