import time

import pytest

from harbor import autonomy, incidents, learning, points, trends
from tests.test_server import client as client  # noqa: PLC0414


@pytest.fixture
def case(client):
    q = client.application.extensions["compute"]
    now = learning.hour_start(time.time()) + 600
    q.state.update(prevent=True, rules={"one": {"name": "music"}})
    q.jobs.append(
        {"state": "Queued", "background": True, "approved": True, "priority": 1}
    )
    q.metrics = {"at": now, "ram": q.state["prefs"]["ram"] - 8, "cpu": 0}
    q.state["failures"] = [
        {
            "at": now + 400 - day * 86400,
            "target": "one",
            "name": "music",
            "conditions": ["memory"],
        }
        for day in range(1, 4)
    ]
    app = {"id": "one", "name": "music", "state": "running", "status": "healthy"}
    inventory = {"online": True, "projects": [{"containers": [app]}]}
    return q, inventory, now


def test_prediction_is_bounded_and_private(case):
    q, inventory, now = case
    assert incidents.plan(q, inventory, now)
    report = incidents.summary(q, now)
    assert "3 days" in report["detail"] and "target" not in report
    assert incidents.active(q, now + 1199)
    assert not incidents.active(q, now + 1200)
    assert not incidents.active(q, now - 1)
    q.state["rules"].clear()
    assert not incidents.active(q, now)


@pytest.mark.parametrize(
    "change",
    [
        "duplicate",
        "removed",
        "old",
        "paused",
        "focus",
        "stale",
        "low",
        "urgent",
        "manual",
        "offline",
        "reset",
        "skip",
        "predictive",
        "prevent",
        "wrong_time",
    ],
)
def test_no_forecast_without_evidence_and_permission(case, change):
    q, inventory, now = case
    f = q.state["failures"]
    if change == "duplicate":
        f[0]["at"] = f[1]["at"]
    elif change == "removed":
        f[0]["target"] = "old"
    elif change == "old":
        f[0].pop("target")
    elif change == "paused":
        learning.pause(q.state, True, now)
    elif change == "focus":
        q.state["prefs"]["focus"] = True
    elif change == "stale":
        q.metrics["at"] -= 21
    elif change == "low":
        q.metrics["ram"] = 1
    elif change == "urgent":
        q.jobs[-1]["priority"] = 3
    elif change == "manual":
        q.jobs[-1]["background"] = False
    elif change == "offline":
        inventory["online"] = False
    elif change == "reset":
        q.state["learning"] = {"reset": now}
    elif change == "skip":
        q.state["learning"] = {"skip": [[f[0]["at"], now]]}
    elif change == "wrong_time":
        f[0]["at"] -= 900
    else:
        q.state[change] = False
    assert not incidents.plan(q, inventory, now)


@pytest.mark.parametrize("applied", [False, True])
def test_observed_outcome(case, applied):
    q, inv, now = case
    assert incidents.plan(q, inv, now)
    if applied:
        assert incidents.defer(q, now + 2)
    for step in range(1, 21):
        incidents.observe(q, inv, now + step * 60)
    report = incidents.summary(q, now + 1200)
    assert report["samples"] == 21
    assert report["status"] == ("Stayed running" if applied else "No work delayed")
    assert report["applied"] is applied
    incidents.observe(q, None, now + 1300)
    assert report == incidents.summary(q, now + 1300)


@pytest.mark.parametrize(
    "problem, outcome",
    [
        ("lost", "Unknown"),
        ("gap", "Unknown"),
        ("relaunch", "Unknown"),
        ("replacement", "Unknown"),
        ("unhealthy", "Failure observed"),
        ("pause", "Interrupted"),
        ("removed", "Interrupted"),
    ],
)
def test_incomplete_windows_release_jobs(case, problem, outcome):
    q, inv, now = case
    assert incidents.plan(q, inv, now)
    assert incidents.defer(q, now)
    item = inv["projects"][0]["containers"][0]
    if problem == "lost":
        inv["online"] = False
    elif problem == "gap":
        now += 121
    elif problem == "relaunch":
        q.session += 1
    elif problem == "replacement":
        item["id"] = "another"
    elif problem == "unhealthy":
        item["status"] = "unhealthy"
    elif problem == "pause":
        q.state["paused"] = now
    else:
        q.state["rules"].clear()
    incidents.observe(q, inv, now + 60)
    assert incidents.summary(q, now + 60)["status"] == outcome
    assert not incidents.defer(q, now + 70)


def test_two_matching_failures_pause_only_one_forecast(case):
    q, inv, now = case
    q.state["failures"].append({**q.state["failures"][-1], "at": now + 400 - 4 * 86400})
    for day in (2, 1):
        at = now - day * 86400
        q.state["failures"].append(
            {
                "at": at + 400 - 3 * 86400,
                "name": "music",
                "target": "one",
                "conditions": ["memory"],
            }
        )
        q.metrics["at"] = at
        assert incidents.plan(q, inv, at)
        assert incidents.defer(q, at)
        incidents.observe(q, inv, at + 180)
        app = inv["projects"][0]["containers"][0]
        app["status"] = "unhealthy"
        incidents.observe(q, inv, at + 360)
        app["status"] = "healthy"
    model = q.state["learning"]
    assert points.valid_incidents(model)
    q.metrics["at"] = now
    assert not incidents.plan(q, inv, now)
    report = incidents.resting(q, now)
    assert len(report) == 1 and "target" not in report[0]
    until = report[0]["until"]
    assert until == now + 360 + 6 * 86400
    assert not incidents.resting(q, until)
    assert not incidents.cooldowns(model, now - 2 * 86400)
    q.metrics["cpu"] = q.state["prefs"]["cpu"]
    for event in q.state["failures"]:
        event["conditions"].append("cpu")
    assert incidents.plan(q, inv, now)
    assert model["incident"]["condition"] == "cpu"
    autonomy.forget(q)
    assert not incidents.resting(q, now)
    assert not incidents.active(q, now)


def test_learning_uses_only_applied_and_observed_windows():
    model = {}
    now = 1800000000
    row = {
        "target": "app",
        "name": "music",
        "condition": "cpu",
        "end": now + 900,
        "applied": True,
        "outcome": "Failure observed",
    }
    incidents.learn(model, row, now - 1)
    assert not model
    incidents.learn(model, row, now)
    incidents.learn(model, row, now)
    assert not incidents.cooldowns(model, now)
    for result in ("Interrupted", "Unknown", "No work delayed"):
        incidents.learn(model, {**row, "outcome": result}, now)
    incidents.learn(model, {**row, "applied": False}, now)
    assert len(model["incidentHistory"]) == 1
    incidents.learn(model, {**row, "outcome": "Stayed running"}, now + 900)
    assert not model["incidentHistory"]


def test_scheduler_defers_only_eligible_work(case):
    q, inv, now = case
    q.jobs.clear()
    q.state["prefs"].update(autoIndex=True, quietStart=0, quietEnd=0)
    job = q.enqueue("index")
    q.metrics.update(capacity=10**10, taken=0, ram=70)
    q.state["prefs"]["ram"] = 78
    assert incidents.plan(q, inv, now)
    q.plan_at = now
    q.idle_at = q.window_end = None
    q.playing = now + 5
    q.tick(now)
    assert not incidents.summary(q, now)["applied"]
    q.tick(now + 10)
    assert "predicted" in job["reason"]
    assert incidents.summary(q, now)["applied"]
    incidents.cancel(q, now + 11, "other")
    assert incidents.active(q, now + 11)
    incidents.cancel(q, now + 12, "one")
    assert not incidents.active(q, now + 12)


def test_bad_saved_forecasts_are_rejected():
    assert not points.valid_incidents({"incident": {"end": 0}})
    assert not points.valid_incidents({"incidentHistory": [None]})
    assert not points.valid_incidents({"incidentHistory": "not a list"})


def test_running_conversion_cannot_trigger_a_delay(case):
    q, inv, now = case
    q.jobs[-1].update(kind="video", state="Running")
    assert not incidents.plan(q, inv, now)


def test_other_apps_and_time_slots_are_independent(case):
    q, inv, now = case
    slot = incidents.quarter(now + 300)
    base = {
        "name": "music",
        "day": "2026-01-01",
        "target": "one",
        "condition": "memory",
        "at": now - 600,
        "until": now + 86400,
        "slot": slot,
    }
    q.state["learning"] = {
        "incidentHistory": [
            {**base, "target": "other"},
            {**base, "slot": (slot + 1) % 96},
        ]
    }
    assert incidents.plan(q, inv, now)


def test_failure_carries_identity(case):
    q, inventory, now = case
    trends.observe_services(q, inventory, now)
    inventory["projects"][0]["containers"][0]["status"] = "unhealthy"
    assert trends.observe_services(q, inventory, now + 1) == ["music"]
    assert q.state["failures"][-1]["target"] == "one"
