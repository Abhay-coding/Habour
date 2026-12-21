import time

import pytest

from harbor import admin, maintenance, predictive
from harbor.scheduler import DAY, DEFAULTS
from tests.test_compute import HOST
from tests.test_predictive import history, hour_start, store
from tests.test_server import client as client
from tests.test_workers import STATS, pair, pending


def test_weekend_habit_is_not_applied_to_weekdays(monkeypatch):
    monkeypatch.setattr(time, "localtime", time.gmtime)
    saturday = 1704542400  # Saturday 12:00 UTC
    samples = [
        dict(HOST, at=saturday - i * DAY + n * 300, playing=i in (6, 7))
        for i in range(1, 10)
        for n in range(12)
    ]
    window, risk, habit = predictive.schedule(samples, DEFAULTS, saturday - 900)
    assert habit == {
        "at": saturday,
        "name": "Playback",
        "matches": 2,
        "days": 2,
        "group": "weekend",
    }
    assert window is None and risk is None
    window, _, habit = predictive.schedule(samples, DEFAULTS, saturday + 2 * DAY - 900)
    assert window == saturday + 2 * DAY and habit is None


def test_recent_habits_replace_old_patterns():
    dates = [((2026, 12, n, 1), [dict(HOST, focus=n <= 5)] * 12) for n in range(1, 11)]
    assert (
        predictive.hourly_profile(dates[:5], False, DEFAULTS)[2]["name"]
        == "Focused work"
    )
    assert predictive.hourly_profile(dates, False, DEFAULTS) == (True, [], None)


def test_background_job_load_does_not_predict_foreground_pressure():
    now = hour_start()
    rows = history(now + 3600, cpu=98, working=True)
    assert predictive.schedule(rows, DEFAULTS, now) == (None, None, None)


def test_habit_protects_current_hour_after_restart(client):
    now = hour_start() + 100
    q = client.application.extensions["compute"]
    store(q, history(now - 100, playing=True))
    q.last = now
    q.observe(dict(HOST, at=now), now)
    window = {}
    maintenance.alerts(q, now, window)
    assert q.reserve_until == now - 100 + 3600 and not window["ready"]
    assert not q.maintenance_plan(now)["ready"]


def test_daily_index_owner_consent_and_manual_pause(client):
    now = int(time.time())
    q = client.application.extensions["compute"]
    q.refresh_if_idle(now)
    assert not q.jobs
    assert (
        client.post_json("compute", op="routines", index=1, energy=True).status_code
        == 400
    )
    assert (
        client.post_json("compute", op="routines", index=True, energy=True).status_code
        == 200
    )
    q.observe(dict(HOST, at=now), now)
    q.refresh_if_idle(now)
    j = q.jobs[0]
    assert j["routine"] and j["approved"]
    q.observe({**HOST, "at": now, "cpu": 55}, now)
    q.tick(now)
    assert j["state"] == "Waiting"
    q.control(j["id"], "pause")
    q.refresh_if_idle(now + DAY + 1)
    q.tick(now + DAY + 1)
    assert j["state"] == "Paused" and len(q.jobs) == 1
    q.control(j["id"], "cancel")
    assert not q.state["dailyIndex"]


def test_once_daily_and_no_approval_of_manual_jobs(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    q.state["dailyIndex"] = True
    q.observe(dict(HOST, at=now), now)
    manual = q.enqueue("index")
    q.refresh_if_idle(now)
    assert not manual["approved"]
    q.control(manual["id"], "cancel")
    q.refresh_if_idle(now)
    q.tick(now)
    assert q.jobs[0]["state"] == "Ready"
    q.refresh_if_idle(now + 3600)
    assert len(q.jobs) == 2
    assert "routines" not in q.view(False)


def test_report_counts_observations_without_inferring_uptime():
    now = hour_start() + 600
    rows = [
        dict(HOST, at=now - 300, held=True, temp=74),
        dict(HOST, at=now, limited=True, temp=60),
    ]
    summary = predictive.daily_reports(rows, now)[0]
    assert summary["samples"] == 2 and summary["temp"] == 74
    assert summary["holds"] == summary["limits"] == 1


@pytest.mark.parametrize(
    "energy,priority,load,low_power",
    [
        (True, 2, 18, True),
        (False, 2, 18, False),
        (True, 3, 18, False),
        (True, 2, 48, False),
    ],
)
def test_worker_energy_budget(client, tmp_path, energy, priority, load, low_power):
    a, b = pair(client), pair(client)
    j = pending(client, tmp_path)
    q = client.application.extensions["compute"]
    q.state["energy"] = energy
    j.update(priority=priority, duration=180)
    q.pool.workers[a.key]["watts"] = 25
    q.pool.workers[b.key]["watts"] = 100
    a.call("poll", **dict(STATS, cpu=load))
    b.call("poll", **STATS)
    client.post_json("workers", op="auto", id=j["id"], workers=[a.key, b.key])
    assert j["assignment"]["worker"] == (a.key if low_power else b.key)


def test_monitor_schedules_without_dashboard_only_when_safe(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    monkeypatch.setitem(app.config, "MONITOR", True)
    monkeypatch.setattr(admin.network, "check_external", lambda app: None)
    now = time.time()
    q.next_disk_check = q.next_cleanup = now + DAY
    q.state["dailyIndex"] = True
    q.observe(dict(HOST, at=now), now)
    q.playing = now + 60
    monitor = app.extensions["monitor"]
    monitor()
    assert not q.jobs
    q.playing = 0
    monkeypatch.setattr(
        admin, "schedule_status", lambda base, now: {"status": "Checking"}
    )
    monitor()
    assert not q.jobs
    monkeypatch.setattr(
        admin, "schedule_status", lambda base, now: {"status": "Passed"}
    )
    monitor()
    assert len(q.jobs) == 1 and q.jobs[0]["routine"]
    client.post_json("compute", op="routines", index=False, energy=True)
    assert q.jobs[0]["state"] == "Cancelled"
