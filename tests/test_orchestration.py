import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.test_compute import HOST
from tests.test_server import client as client

from harbor import orchestration as plan, prevention, recovery


@pytest.fixture
def server():
    rules = {k: dict(name=k.upper(), due=1, attempts=0) for k in ("web", "db", "cache")}
    state = dict(rules=rules, prefs=dict(cpu=80, ram=90))
    apps = [dict(id=k, name=k, state="running", status="unhealthy") for k in rules]
    return SimpleNamespace(
        state=state, metrics=dict(cpu=20, ram=50), care=SimpleNamespace(issues=[]),
        inventory=dict(online=True, projects=[dict(name="home", containers=apps)]),
    )


def observe(q, now):
    q.metrics["at"] = now
    ranks = plan.priority(q.state, {"db": {"web"}}, now)
    plan.begin(q.state, q.inventory, ranks, now)
    plan.check(q, now)


def healthy(q):
    for c in q.inventory["projects"][0]["containers"]:
        c["status"] = "Up"
        q.state["rules"][c["id"]]["status"] = "Healthy"


def test_impact_first_then_verified_outcome(server, monkeypatch):
    state = server.state
    rules = state["rules"]
    rules["cache"]["history"] = [
        dict(started=10, resolved=350, verifiedRestart=True, attempts=1, diagnosis="old")
    ]
    groups = {"db": {"web", "worker"}, "cache": {"web"}}
    ranks = plan.priority(state, groups, 500)
    assert sorted(rules, key=ranks.get) == ["db", "cache", "web"]
    groups["db"] = {"worker"}
    for key in ("learningPaused", "learning"):
        state[key] = True if key == "learningPaused" else {"reset": 15}
        assert sorted(rules, key=plan.priority(state, groups, 500).get)[0] == "db"
        del state[key]
    assert sorted(rules, key=plan.priority(state, groups, 700000).get)[0] == "db"
    monkeypatch.setattr(recovery, "classification", lambda _: ("failure", [], "unhealthy"))
    monkeypatch.setattr(recovery, "check_dependencies", lambda *_: "")
    monkeypatch.setattr(recovery, "needed", lambda *_: [])
    restart = Mock()
    monkeypatch.setattr(recovery, "docker", restart)
    recovery.recover(None, None, rules, server.inventory, Mock(), 500, roots=groups,
                     ranks=plan.priority(state, groups, 500))
    restart.assert_called_once_with("restart", "cache", timeout=45)


def test_recovery_survives_reload_and_requires_two_calm_checks(server):
    observe(server, 100)
    assert plan.summary(server.state, 100)["order"] == ["DB", "WEB", "CACHE"]
    server.state = json.loads(json.dumps(server.state))
    healthy(server)
    db = server.state["rules"]["db"]
    db["report"] = {"started": 100}
    observe(server, 400)
    db["report"]["resolved"] = 460
    observe(server, 460)
    assert plan.holding(server.state, 460)
    server.metrics["cpu"] = 80
    observe(server, 520)
    server.metrics["cpu"] = 20
    observe(server, 580)
    observe(server, 780)
    assert plan.holding(server.state, 780)
    observe(server, 840)
    assert plan.summary(server.state, 840)["status"] == "Stability verified"
    assert not plan.holding(server.state, 840)


@pytest.mark.parametrize("condition", ["stale", "paused", "alert", "heat", "offline"])
def test_interruption_invalidates_first_calm_check(server, condition):
    observe(server, 100)
    healthy(server)
    observe(server, 400)
    if condition == "paused":
        server.state["paused"] = True
    elif condition == "heat":
        server.care.issues.append("heat")
    elif condition == "alert":
        server.state["rules"]["db"]["alert"] = "Needs review"
    elif condition == "offline":
        server.metrics["offline"] = True
    if condition != "stale":
        server.metrics["at"] = 460
    plan.check(server, 460)
    assert "clear" not in server.state["recoveryWindow"]
    assert plan.holding(server.state, 460)


def test_restart_during_inspection_invalidates_healthy_snapshot(server):
    healthy(server)
    server.state["rules"]["db"]["report"] = {"lastAttempt": 125}
    assert plan.busy(server.state, server.inventory, 100, 130)
    assert not plan.busy(server.state, server.inventory, 160, 170)


def test_single_failure_and_expired_window_do_not_hold_jobs(server):
    apps = server.inventory["projects"][0]["containers"]
    apps[1]["status"] = apps[2]["status"] = "Up"
    observe(server, 100)
    assert not plan.holding(server.state, 100)
    apps[1]["status"] = "unhealthy"
    observe(server, 160)
    observe(server, 1060)
    observe(server, 1120)
    assert not plan.holding(server.state, 1120)
    assert "unconfirmed" in plan.summary(server.state, 1120)["status"]
    server.state["rules"].clear()
    observe(server, 1180)
    assert plan.summary(server.state, 1180) is None


def test_background_index_waits_but_manual_resume_still_works(client):
    q = client.application.extensions["compute"]
    q.state["prefs"]["autoIndex"] = True
    q.state["recoveryWindow"] = {"start": 100}
    q.metrics = dict(HOST, at=100)
    job = q.enqueue("index")
    q.tick(100)
    assert job["reason"] == "Waiting for apps to recover"
    q.control(job["id"], "resume")
    q.tick(101)
    assert job["state"] == "Ready"


def test_refresh_waits_but_verification_still_runs(client, monkeypatch):
    app = client.application
    q, pilot = app.extensions["compute"], app.extensions["autonomy"]
    q.state["rules"]["a"] = dict(name="a")
    run = Mock()
    monkeypatch.setattr(prevention, "run", run)
    row = dict(id="a", name="a", state="running", status="unhealthy")
    inventory = dict(online=True, projects=[dict(containers=[row])])
    monkeypatch.setattr("harbor.autonomy.sample_services", Mock())
    pilot.after(inventory, 500, True)
    assert run.call_args.args[4] is False
    row["status"] = "Up"
    pilot.after(inventory, 560, True)
    assert run.call_args.args[4] is True
