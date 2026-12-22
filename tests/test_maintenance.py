import json
import os
import time

import pytest

from harbor import backup, maintenance, playback
from harbor.scheduler import DAY, forecast
from tests.test_compute import sample
from tests.test_server import client as client


def ready(q, age=8):
    source = q.library.root / "movie.mp4"
    source.write_bytes(b"original")
    job = q.enqueue("transcode", path=source.name, stamp=playback.signature(source))
    job["state"] = "Ready"
    output = q.output(job)
    output.write_bytes(b"adapted")
    stamp = time.time() - age * DAY
    os.utime(output, (stamp, stamp))
    return source, job, output


def test_clean_old_copies_only(client):
    q = client.application.extensions["compute"]
    source, job, output = ready(q)
    extra = q.cache / "other.mp4"
    extra.write_bytes(b"private")
    q.playing = time.time() + 10
    maintenance.clean(q, time.time())
    assert output.exists()
    q.playing = 0
    maintenance.clean(q, time.time())
    assert not output.exists() and job not in q.jobs
    assert source.read_bytes() == b"original" and extra.read_bytes() == b"private"
    assert q.state["lastCleanup"]["bytes"] == 7


@pytest.mark.parametrize(
    "case", ["changed", "missing", "recent", "disabled", "running", "linked"]
)
def test_protected_cache(client, case):
    q = client.application.extensions["compute"]
    source, job, output = ready(q)
    if case == "changed":
        source.write_bytes(b"different original")
    elif case == "missing":
        source.unlink()
    elif case == "recent":
        job["played"] = time.time()
    elif case == "disabled":
        client.post_json("compute", op="storage", enabled=False)
    elif case == "linked":
        os.link(output, q.cache / "second.mp4")
    else:
        job["state"] = "Running"
    maintenance.clean(q, time.time())
    assert output.exists()


def test_storage_forecast():
    result = forecast([sample(i, taken=(10 + i) * 1024**3, cpu=10) for i in range(43)])
    assert result["days"] == 2
    assert forecast([sample(0)])["days"] is None


def test_smart_states():
    now = time.time()
    report = dict(at=now, disks={"sda": dict(passed=True), "sdb": dict(passed=None)})
    assert maintenance.disk_state(report, now) == "Incomplete"
    report["disks"]["sda"]["passed"] = False
    assert maintenance.disk_state(report, now) == "Needs attention"
    assert maintenance.disk_state(report, now + 2 * DAY) == "Stale"
    assert maintenance.disk_state({}, now) == "Unavailable"


def test_verify_existing_snapshot(tmp_path, monkeypatch):
    stamp = int(time.time()) - 2 * DAY
    report = dict(status="Verified", verified=stamp, snapshot="a" * 64)
    (tmp_path / "backup.json").write_text(json.dumps(report))
    (tmp_path / "last-inventory.json").write_text('{"Library/file":"ok"}')
    monkeypatch.setattr(
        backup, "restore", lambda snap, path: dict(files={"Library/file": "ok"})
    )
    monkeypatch.setattr(backup, "rehearse", lambda directory: None)
    calls = []
    monkeypatch.setattr(backup, "restic", lambda *args: calls.append(args))
    backup.verify_latest(tmp_path)
    assert calls == [("check",)]
    assert backup.status(tmp_path)["status"] == "Backup overdue"
    assert backup.status(tmp_path)["recheck"] == "Passed"
    monkeypatch.setattr(backup, "restore", lambda snap, path: dict(files={}))
    with pytest.raises(ValueError):
        backup.verify_latest(tmp_path)
    assert backup.status(tmp_path)["recheck"] == "Failed"
    assert json.loads((tmp_path / "backup.json").read_text()) == report


def test_pressure_and_time_boundary(client, monkeypatch):
    q = client.application.extensions["compute"]
    source, job, output = ready(q, age=2)
    now = time.time()
    from types import SimpleNamespace

    disk = SimpleNamespace(total=100, free=11)
    monkeypatch.setattr(maintenance.shutil, "disk_usage", lambda _: disk)
    maintenance.clean(q, now)
    assert output.exists()
    disk.free = 10
    maintenance.clean(q, now)
    assert source.exists() and not output.exists()


def test_incidents_and_resolution(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    q.last = now
    q.disk_report = dict(at=now, disks={"Disk 0": dict(passed=False)})
    for i in range(43):
        t = now - (42 - i) * 3600
        q.db.execute(
            "INSERT INTO samples VALUES (?,?)",
            (t, json.dumps(sample(i, at=t, taken=(10 + i) * 1024**3))),
        )
    assert set(maintenance.alerts(q, now)) == {"capacity", "disk-health"}
    q.disk_report["disks"]["Disk 0"]["passed"] = True
    assert not maintenance.alerts(q, now + 601)
    assert client.post_json("compute", op="storage", enabled=1).status_code == 400
    assert "storage" not in q.view(False)
