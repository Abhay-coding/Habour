import json
import time

import pytest

from harbor import maintenance, predictive
from harbor.scheduler import DAY, DEFAULTS
from tests.test_compute import HOST
from tests.test_maintenance import ready
from tests.test_server import client as client  # noqa: PLC0414


@pytest.fixture(autouse=True)
def server_clock(monkeypatch):
    # Keep the test hours stable even when the host changes daylight saving time.
    monkeypatch.setattr(time, "localtime", time.gmtime)


def hour_start():
    now = int(time.time())
    t = time.localtime(now)
    return now - t.tm_min * 60 - t.tm_sec


def history(hour, **values):
    return [
        {**HOST, "at": hour - days * DAY + slot * 300, **values}
        for days in (2, 3)
        for slot in range(12)
    ]


def store(q, rows):
    with q.db:
        q.db.executemany(
            "INSERT INTO samples VALUES (?,?)", [(m["at"], json.dumps(m)) for m in rows]
        )


def test_outlook_requires_repeated_pressure():
    now = hour_start()
    rows = history(now + 3600, cpu=90, ram=93)
    assert predictive.outlook(rows[:12], DEFAULTS, now) == (None, None)
    assert predictive.outlook(rows[:12] + rows[12:13] * 10, DEFAULTS, now) == (
        None,
        None,
    )
    assert predictive.outlook(rows[:12] + history(now + 3600)[12:], DEFAULTS, now) == (
        None,
        None,
    )
    assert predictive.outlook(rows, DEFAULTS, now) == (
        None,
        {"at": now + 3600, "resources": "CPU, RAM"},
    )
    assert predictive.outlook(rows, DEFAULTS, now + 16 * DAY) == (None, None)


def test_exclude_quiet_hours_and_playback():
    now = hour_start()
    hour = time.localtime(now + 3600).tm_hour
    prefs = dict(DEFAULTS, quietStart=hour, quietEnd=(hour + 1) % 24)
    rows = history(now + 3600) + history(now + 7200, playing=True)
    assert predictive.outlook(rows, prefs, now) == (None, None)


def test_prediction_defers_cleanup_and_warns(client):
    q = client.application.extensions["compute"]
    now = hour_start()
    source, _, copy = ready(q)
    store(q, history(now + 7200) + history(now + 3600, gpu=98))
    q.next_disk_check = now + DAY
    q.metrics = dict(HOST, at=now)
    q.last = now
    maintenance.inspect(q, now)
    assert copy.exists() and q.cleanup_wait == now
    assert "GPU" in maintenance.alerts(q, now)["predicted-load"]
    assert "predictive" not in q.view(False)
    q.metrics = dict(HOST, at=now + 7200)
    maintenance.inspect(q, now + 7200)
    assert source.exists() and not copy.exists()
    assert q.next_cleanup == now + 10800 and q.cleanup_wait is None


@pytest.mark.parametrize(
    "metrics",
    [
        {"cpu": 45},
        {"temp": 95},
        {"battery": True},
        {"busy": True},
        {"offline": True},
        {"unreadable": True},
        {"at": 0},
    ],
)
def test_live_checks_always_win(client, metrics):
    q = client.application.extensions["compute"]
    now = hour_start()
    q.metrics = {**HOST, "at": now, **metrics}
    q.cleanup_wait = now - DAY
    assert not q.maintenance_plan(now)["ready"]


def test_fallback_and_opt_out(client):
    q = client.application.extensions["compute"]
    now = hour_start()
    q.metrics = dict(HOST, at=now)
    assert q.maintenance_plan(now)["ready"]
    store(q, history(now + 3600))
    assert not q.maintenance_plan(now)["ready"]
    q.cleanup_wait = now - DAY
    assert q.maintenance_plan(now)["ready"]
    q.playing = now + 15
    assert not q.maintenance_plan(now)["ready"]
    assert client.post_json("compute", op="predictive", enabled=1).status_code == 400
    client.post_json("compute", op="predictive", enabled=False)
    assert not json.loads(q.file.read_text())["predictive"]
    assert not q.view()["predictive"]["enabled"]
