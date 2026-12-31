"""Automation seen from the server monitor, the launcher and trusted phones."""

import json
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harbor import admin, points, prevention, quiet, trends, updates, watchdog
from harbor.scheduler import DAY
from tests.test_admin import manage
from tests.test_admin import phone as phone
from tests.test_compute import HOST
from tests.test_server import client as client

MB = 1024**2


@pytest.fixture
def pushes(client, phone, monkeypatch):
    sent = []
    monkeypatch.setattr(admin, "push", lambda device, key: sent.append(key) or True)
    manage(phone, "alerts", profile="server123", push="ExpoPushToken[example]")
    return sent


def disk(monkeypatch, percent):
    monkeypatch.setattr(
        admin.psutil, "disk_usage", lambda _: SimpleNamespace(percent=percent)
    )


def at_local(year, month, day, hour):
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


def test_flickering_problem_notifies_once(client, pushes, monkeypatch):
    monitor = client.application.extensions["monitor"]
    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    for percent in (95, 50, 95, 50, 95):
        disk(monkeypatch, percent)
        monitor()
        clock[0] += 60
    assert pushes == ["disk"]
    disk(monkeypatch, 50)
    monitor()
    clock[0] += 3700
    monitor()
    disk(monkeypatch, 95)
    monitor()
    assert pushes == ["disk", "disk"]


def test_weekly_summary_replaces_monday_digest(client, phone, pushes, monkeypatch):
    disk(monkeypatch, 50)
    monitor = client.application.extensions["monitor"]
    clock = [at_local(2030, 1, 3, 12)]  # Thursday
    monkeypatch.setattr(time, "time", lambda: clock[0])
    phone_state = dict(weekly=True, weeklyWeek=quiet.week(clock[0]))
    assert not quiet.weekly_due(phone_state, clock[0])
    assert not quiet.weekly_due(phone_state, at_local(2030, 1, 7, 7))
    assert quiet.weekly_due(phone_state, at_local(2030, 1, 7, 8))
    assert not quiet.weekly_due({}, at_local(2030, 1, 7, 8))
    monitor()
    assert pushes == []


def test_weekly_and_critical_choices(client, phone):
    assert manage(phone, "weekly", enabled="yes").status_code == 400
    assert manage(phone, "weekly", enabled=True).status_code == 200
    assert manage(phone, "critical", enabled=True).status_code == 200
    view = phone.get("/api/v1/manage").json
    assert view["weeklyEnabled"] and view["criticalEnabled"]
    assert view["weekly"]["days"] == 7


def test_critical_alert_can_pass_quiet_hours(client, phone, pushes, monkeypatch):
    disk(monkeypatch, 95)
    monitor = client.application.extensions["monitor"]
    monkeypatch.setattr(quiet, "muted", lambda phone, now: True)
    monitor()
    assert pushes == []
    manage(phone, "critical", enabled=True)
    monitor()
    assert pushes == ["disk"]


def test_phone_pauses_automation_and_monitor_only_watches(client, phone):
    q = client.application.extensions["compute"]
    assert manage(phone, "autonomy", action="pause", enabled=True).status_code == 200
    q.state["rules"]["a" * 64] = dict(name="web", status="Watching")
    client.application.extensions["monitor"]()
    assert q.state["rules"]["a" * 64]["status"] == "Automation is paused"
    assert phone.get("/api/v1/manage").json["autonomy"]["paused"]


def test_phone_sees_and_approves_pending_work(client, phone):
    q = client.application.extensions["compute"]
    q.state["guard"] = dict(at=1, changed=40, missing=2, total=90, sampled=False)
    seen = phone.get("/api/v1/metrics").json["attention"]
    assert seen["pending"] == 1 and seen["paused"] is False
    view = phone.get("/api/v1/manage").json
    assert view["autonomy"]["pending"][0]["kind"] == "guard"
    assert [row["days"] for row in view["summaries"]] == [1, 7, 30]
    assert manage(phone, "autonomy", action="reviewed").status_code == 200
    assert phone.get("/api/v1/metrics").json["attention"]["pending"] == 0


def test_phone_cannot_change_the_rules_behind_automation(client, phone):
    for action in ("background", "observe", "paths", "reset-learning", "energy"):
        assert manage(phone, "autonomy", action=action).status_code == 403
    assert manage(phone, "autonomy", action="allow", id="missing").status_code == 404
    assert manage(phone, "autonomy", action="learning", enabled=False).status_code == 200
    assert phone.get("/api/v1/manage").json["autonomy"]["learningPaused"]


def test_live_monitor_saves_a_point_and_rehearses_recovery(client, monkeypatch):
    app = client.application
    q, pilot = app.extensions["compute"], app.extensions["autonomy"]
    monkeypatch.setitem(app.config, "MONITOR", True)
    q.metrics = dict(HOST, at=time.time())
    q.session -= 600
    app.extensions["monitor"]()
    assert points.points(pilot.base)
    before = json.loads((pilot.base / "state.json").read_text())
    # The first idle check starts the drill without the dashboard being open.
    assert pilot.thread or pilot.start_drill(time.time())
    pilot.thread.join(60)
    report = points.last_drill(pilot.base)
    assert report["result"] == "Passed", report
    assert json.loads((pilot.base / "state.json").read_text()) == before
    assert not pilot.drill_ready(time.time(), True)


def test_failing_automation_never_hides_alerts(client, pushes, monkeypatch):
    disk(monkeypatch, 95)
    app = client.application
    monkeypatch.setitem(app.config, "MONITOR", True)
    monkeypatch.setattr(app.extensions["autonomy"], "before", Mock(side_effect=OSError))
    monkeypatch.setattr(app.extensions["autonomy"], "after", Mock(side_effect=OSError))
    app.extensions["monitor"]()
    assert "disk" in pushes


def test_ninety_days_of_history_stay_bounded(client):
    """Accelerated run: one reading an hour, one crash a month, daily work."""
    q = client.application.extensions["compute"]
    start = int(at_local(2030, 1, 1, 0))
    for day in range(120):
        now = start + day * DAY
        window = [
            dict(HOST, at=now + n * 300, session=1, rss=80 * MB) for n in range(288)
        ]
        quiet.bump(q.state, now, auto=3, crashes=int(day % 30 == 0))
        trends.roll(q, window, now + DAY - 1)
    end = start + 120 * DAY - 1
    rows = trends.daily(q)
    assert len(rows) <= trends.KEEP + 1
    quarter = trends.report(rows, end, 90)
    assert quarter["recorded"] == 90 and quarter["online"] == 100
    assert quarter["auto"] == 270 and quarter["crashes"] == 3
    assert len(q.state["careDays"]) <= 7


def service(q, target, name, now, values):
    count = len(values)
    with q.db:
        q.db.executemany(
            "INSERT INTO services VALUES (?,?,?,?,?)",
            [
                (int(now - (count - 1 - n) * 1800), target, name, int(v), 1.0)
                for n, v in enumerate(values)
            ],
        )


def test_steady_growth_is_a_leak_but_normal_use_is_not(client):
    q = client.application.extensions["compute"]
    now = time.time()
    service(q, "leaky", "leaky", now, [(200 + 5 * n) * MB for n in range(96)])
    service(q, "steady", "steady", now, [(200 + 20 * (n % 5)) * MB for n in range(96)])
    assert set(trends.service_leaks(q, now)) == {"leaky"}


def test_only_approved_apps_are_refreshed_and_failed_fixes_stop(client, monkeypatch):
    q = client.application.extensions["compute"]
    calls = []
    monkeypatch.setattr(prevention, "docker", lambda *a, **k: calls.append(a) or "")
    first_start = int(time.time()) - 3 * DAY
    monkeypatch.setattr(prevention, "started_at", lambda _: first_start + len(calls))
    engine = Mock()
    engine.lock.acquire.return_value = True
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")
    now = time.time()
    leaks = {"app": dict(name="app", start=100 * MB, end=900 * MB)}
    prevention.refresh_service(q, engine, leaks, now, True)
    assert not calls  # No owner-approved recovery rule.
    q.state["rules"]["app"] = dict(name="app")
    inventory = {
        "online": True,
        "projects": [{"containers": [{"id": "app", "state": "running"}]}],
    }
    for attempt in range(2):
        prevention.refresh_service(q, engine, leaks, now, True)
        prevention.refresh_service(q, engine, leaks, now, True)
        now = int(now + DAY)
        with q.db:
            q.db.executemany(
                "INSERT INTO services VALUES (?,?,?,?,?)",
                [(now - ago, "app", "app", 900 * MB, 1.0) for ago in (600, 300, 0)],
            )
        prevention.settle_refresh(q, now, inventory)
        assert q.state["fixes"]["leak:app"]["strikes"] == attempt + 1
        now += 7 * DAY
    assert len(calls) == 2
    prevention.refresh_service(q, engine, leaks, now + DAY, True)
    assert len(calls) == 2


def supervised(tmp_path, exits, updater):
    names, delays = [], []

    def launch(attempt, marker):
        names.append(marker.name)
        code, ready = exits[len(names) - 1]
        if ready:
            marker.touch()
        return code

    code = watchdog.supervise(tmp_path, launch, delays.append, updater)
    return code, names, delays


def test_launcher_swaps_and_restores_versions(tmp_path):
    updater = Mock()
    exits = [(updates.RESTART, True), (watchdog.UNHEALTHY, False), (0, True)]
    assert supervised(tmp_path, exits, updater) == (0, ["0", "update-1", "update-2"], [])
    updater.begin.assert_called_once()
    updater.rollback.assert_called_once()


def test_failed_rollback_stops_for_review(tmp_path):
    updater = Mock()
    updater.rollback.return_value = False
    code, names, _ = supervised(tmp_path, [(watchdog.UNHEALTHY, False)], updater)
    assert code == watchdog.UNHEALTHY and names == ["0"]
    assert "review" in watchdog.history(tmp_path)[0]["text"]


def test_repeated_crashes_undo_a_recent_update(tmp_path):
    updater = Mock()
    updater.undo_recent.side_effect = [True, False]
    exits = [(1, True)] * 4 + [(0, True)]
    code, names, _ = supervised(tmp_path, exits, updater)
    assert code == 0 and names[-1] == "update-1"


def test_new_version_must_stay_healthy(tmp_path, monkeypatch):
    marker = tmp_path / "update-1"
    marker.write_text("8787")
    clock = iter(range(0, 100000, 2))
    monkeypatch.setattr(watchdog.time, "monotonic", lambda: next(clock))
    child = Mock()
    ticks = iter(range(1000))
    monkeypatch.setattr(watchdog.probe, "read_status", lambda port: ("new", False, next(ticks)))
    child.wait.side_effect = watchdog.subprocess.TimeoutExpired("child", 2)
    assert watchdog.settle(child, marker) is None
    child.wait.side_effect = [3]
    assert watchdog.settle(child, marker) == watchdog.UNHEALTHY
    child.wait.side_effect = [0]
    assert watchdog.settle(child, marker) == 0
    monkeypatch.setattr(watchdog.probe, "read_status", Mock(side_effect=OSError))
    child.wait.side_effect = lambda timeout=None: (
        0
        if timeout is None
        else (_ for _ in ()).throw(watchdog.subprocess.TimeoutExpired("child", 2))
    )
    assert watchdog.settle(child, marker) == watchdog.UNHEALTHY
    child.kill.assert_called_once()


def test_stalled_monitor_rolls_back_a_responding_windows_update(tmp_path, monkeypatch):
    updater = Mock()
    attempts = []
    child = Mock()
    child.wait.side_effect = lambda timeout=None: (
        0 if timeout is None else (_ for _ in ()).throw(watchdog.subprocess.TimeoutExpired("child", timeout))
    )
    read_status = Mock(return_value=("new", False, 5))
    monkeypatch.setattr(watchdog.probe, "read_status", read_status)
    clock = iter(range(0, 30, 2))
    monkeypatch.setattr(watchdog.time, "monotonic", lambda: next(clock))

    def launch(attempt, marker):
        attempts.append(marker.name)
        if marker.name == "0":
            return updates.RESTART
        if marker.name == "update-1":
            marker.write_text("8787")
            return watchdog.settle(child, marker, limit=6, steady=4)
        return 0

    assert watchdog.supervise(tmp_path, launch, updater=updater) == 0
    assert attempts == ["0", "update-1", "update-2"]
    assert read_status.call_count > 2
    child.kill.assert_called_once()
    updater.rollback.assert_called_once()


@pytest.fixture
def pilot(client, monkeypatch):
    app = client.application
    q, item = app.extensions["compute"], app.extensions["autonomy"].updater
    monkeypatch.setitem(app.config, "RESTART", Mock())
    q.metrics = dict(HOST, at=time.time(), battery=False)
    item.state.update(
        policy="automatic",
        retry=time.time() + DAY,
        info=dict(version="v9.0.0", sha256="a" * 64, size=1000),
    )
    monkeypatch.setattr(item, "test", lambda file: None)
    monkeypatch.setattr(updates, "download", lambda info, folder: folder / "x")
    return SimpleNamespace(q=q, updater=item, app=app)


def finish(item):
    if item.worker:
        item.worker.join(20)


def test_automatic_update_waits_for_safety_then_hands_over(pilot):
    now, item = time.time(), pilot.updater
    pilot.q.playing = now + 60
    item.step(now, True)
    finish(item)
    assert "playback" in item.state["waiting"]
    pilot.app.config["RESTART"].assert_not_called()
    pilot.q.playing = 0
    item.step(now, False)
    finish(item)
    assert item.state["waiting"] == "Waiting for an idle window"
    item.step(now, True)
    finish(item)
    pilot.app.config["RESTART"].assert_called_once()
    assert points.points(item.base)[0]["reason"] == "Before v9.0.0"
    request = json.loads((item.base / "update-request.json").read_text())
    assert request["version"] == "v9.0.0"


def test_scheduled_update_needs_approval_and_pause_wins(pilot):
    now, item = time.time(), pilot.updater
    item.state["policy"] = "scheduled"
    item.step(now, True)
    finish(item)
    pilot.app.config["RESTART"].assert_not_called()
    item.approve("a" * 64)
    pilot.q.state["paused"] = int(now)
    item.step(now, True)
    finish(item)
    pilot.app.config["RESTART"].assert_not_called()


def test_network_loss_backs_off_and_bad_build_is_not_retried(pilot, monkeypatch):
    now, item = time.time(), pilot.updater
    monkeypatch.setattr(updates, "download", Mock(side_effect=OSError(10051, "offline")))
    item.step(now, True)
    finish(item)
    assert item.state["pauseUntil"] > now and not item.blocked(item.state["info"])
    # A redirect or damaged copy can differ next time, so it does not block.
    monkeypatch.setattr(
        updates, "download", Mock(side_effect=updates.Rejected("Bad address"))
    )
    item.start(item.install, now)
    finish(item)
    assert not item.blocked(item.state["info"])
    # A verified package that fails its own startup check always will.
    monkeypatch.setattr(updates, "download", lambda info, folder: folder / "x")
    monkeypatch.setattr(updates.os, "name", "nt")
    monkeypatch.setattr(item, "test", Mock(side_effect=updates.Rejected("Bad")))
    item.start(item.install, now)
    finish(item)
    assert "failed here before" in item.blocked(item.state["info"])


def test_low_storage_keeps_the_current_version(pilot, monkeypatch):
    item = pilot.updater
    monkeypatch.setattr(
        updates.shutil, "disk_usage", lambda _: SimpleNamespace(free=1024)
    )
    item.step(time.time(), True)
    finish(item)
    pilot.app.config["RESTART"].assert_not_called()
    assert "space" in item.view()["error"]


def test_offline_release_check_is_quiet(pilot, monkeypatch):
    monkeypatch.setattr(updates, "fetch", Mock(side_effect=OSError("offline")))
    assert not pilot.updater.check(time.time())
    assert pilot.updater.problem() == ""
    assert "try again" in pilot.updater.view()["error"]


@pytest.mark.skipif(os.name != "posix", reason="Linux installer")
def test_linux_helper_trusts_only_the_release(tmp_path, monkeypatch):
    home, root = tmp_path / "home", tmp_path / "root"
    home.mkdir()
    request = dict(version="v9.0.0", sha256="a" * 64, at=int(time.time()))
    (home / "update-request.json").write_text(json.dumps(request))
    monkeypatch.setattr(
        updates, "latest", lambda name: dict(version="v9.0.0", sha256="b" * 64)
    )
    run = Mock()
    updates.apply_linux(home, root, run)
    run.assert_not_called()
