import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harbor import care, compute, playback, scheduler
from tests.test_compute import HOST
from tests.test_server import client as client


def test_storage_returns(client, monkeypatch):
    q = client.application.extensions["compute"]
    q.state["prefs"]["autoIndex"] = True
    job = q.enqueue("index")
    with monkeypatch.context() as patch:
        patch.setattr(q.library, "check", Mock(side_effect=OSError))
        compute.sample_host(q, q.library, lambda _: HOST, 100)
        q.tick(100)
    assert job["state"] == "Waiting" and "Library" in job["reason"]
    for now in range(105, 166, 5):
        q.observe(dict(HOST, at=now), now)
        q.tick(now)
        if now < 165:
            assert job["state"] == "Waiting"
    assert job["state"] == "Ready"


def test_care_settings(client, tmp_path):
    q = client.application.extensions["compute"]
    assert client.get("/api/v1/compute").json["care"]["enabled"]
    assert client.post_json("compute", op="care", enabled=1).status_code == 400
    assert client.post_json("compute", op="care", enabled=False).status_code == 200
    restored = scheduler.Scheduler(tmp_path, q.library)
    assert not restored.state["care"]
    restored.db.close()
    assert "care" not in q.view(False)
    q.observe(dict(HOST, at=100, temp=96), 100)
    assert q.care.reason
    q.observe(dict(HOST, temp=55, at=105), 105)
    assert not q.care.reason


def test_power_and_heat(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    now = int(time.time())
    battery = SimpleNamespace(power_plugged=False, percent=14)
    monkeypatch.setattr(care.psutil, "sensors_battery", lambda: battery)
    q.sample(dict(HOST, temp=95), now)
    app.extensions["monitor"]()
    issues = client.get("/api/v1/manage").json["incidents"]
    assert "care-low" in issues and "care-heat" in issues
    state = q.view()["care"]
    assert state["charge"] == 14 and state["temperature"] == 95
    battery.power_plugged = True
    q.sample(dict(HOST, temp=65), now + 5)
    q.sample(HOST, now + 90)
    assert q.care.reason == "Checking stability"
    app.extensions["monitor"]()
    assert "care-low" not in client.get("/api/v1/manage").json["incidents"]


@pytest.mark.parametrize("retried", [True, False])
def test_stalled_conversion(client, tmp_path, retried, monkeypatch):
    q = client.application.extensions["compute"]
    path = tmp_path / "Library" / "original.mp4"
    path.write_bytes(b"source")
    job = q.enqueue(
        "transcode", path=path.name, stamp=playback.signature(path), retried=retried
    )
    job.update(approved=True, state="Running")
    now = int(time.time())
    q.metrics = dict(HOST, at=now)
    child = Mock()
    child.poll.return_value = None
    q.child, q.process = child, job["id"]
    q.started = q.progress_at = now - 610
    q.progress_size = 0
    monkeypatch.setattr(
        scheduler.shutil, "disk_usage", lambda _: SimpleNamespace(free=10**10)
    )
    q.tick(now)
    child.kill.assert_called_once()
    assert job["state"] == ("Failed" if retried else "Waiting")
    assert job["retried"]
    assert path.read_bytes() == b"source"
    q.tick(now + 1)
    assert q.child is None
