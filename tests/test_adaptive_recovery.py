"""Only verified outcomes from the approved app may tighten its repair plan."""

import json
import sqlite3
import time

import pytest

from harbor import recovery, repairs
from tests.test_recurring import inventory, repaired, transient
from tests.test_recurring import service as service  # noqa: PLC0414
from tests.test_server import client as client  # noqa: PLC0414

DAY = 86400


def test_spaced_returns_cap_then_stop_across_reload(service):
    repaired(service, 100)
    repaired(service, 2 * DAY, 900)
    repaired(service, 4 * DAY, 3600)
    assert service.rule["report"]["limit"] == 1
    assert recovery.strategy_status(service.rule) is None
    service.rule = json.loads(json.dumps(service.rule))
    service.healthy = False
    for at in (6 * DAY, 6 * DAY + 60, 9 * DAY):
        assert "recovery-one" in service.check(at)
        assert service.rule["status"] == recovery.REPEATED
    assert len(service.calls) == 3
    plan = recovery.strategy_status(service.rule)
    assert plan["returns"] == 3 and plan["status"] == "Review needed"
    assert plan["seconds"] == 2 * DAY - 960
    assert "three verified" in service.rule["alert"]


def test_one_attempt_limit_survives_expiry_and_pausing(service):
    repaired(service, 100)
    repaired(service, 2 * DAY, 900)
    service.healthy = False
    service.check(4 * DAY)
    assert recovery.strategy_status(service.rule)["status"] == "One restart at most"
    service.check(4 * DAY + 60)
    service.healthy = False
    service.rule = json.loads(json.dumps(service.rule))
    for at in (4 * DAY + 120, 10 * DAY):
        recovery.recover(
            None,
            None,
            {"one": service.rule},
            inventory(),
            lambda _: None,
            at,
            adaptive=False,
        )
    assert service.rule["status"] == recovery.EXHAUSTED
    assert len(service.calls) == 3


@pytest.mark.parametrize(
    "case", ["owner", "gap", "reset", "paused", "other", "old", "blocked"]
)
def test_no_adaptation_on_weak_evidence(service, case):
    repaired(service, 100)
    repaired(service, 2 * DAY, 900)
    if case in {"owner", "gap", "blocked"}:
        # Verify how a contaminated observation is recorded on completion.
        report = service.rule["report"]
        report.pop("resolved")
        report[{"owner": "owner", "gap": "interrupted", "blocked": "blocker"}[case]] = (
            True
        )
        service.rule["history"].pop()
        recovery.stable(service.rule, report, 2 * DAY + 1000, lambda _: None, "music")
        assert not service.rule["history"][-1].get("verifiedRestart")
    if case == "other":
        service.reason = "Unexpected exit (code 1)"
    service.healthy = False
    recovery.recover(
        None,
        None,
        {"one": service.rule},
        inventory(),
        lambda _: None,
        (10 if case == "old" else 4) * DAY,
        adaptive=case != "paused",
        learned_since=DAY if case == "reset" else 0,
    )
    assert recovery.strategy_status(service.rule) is None
    assert not service.rule["report"].get("limit")


def test_recent_self_recoveries_favor_waiting_after_a_restart(service):
    repaired(service, 100)
    transient(service, DAY + 1000)
    transient(service, DAY + 3000)
    now = 2 * DAY
    service.healthy = False
    service.check(now)
    assert service.rule["due"] == now + 120
    assert recovery.pending_wait(service.rule, now)["typical"] == 60
    service.check(now + 60)
    assert len(service.calls) == 1
    service.healthy = True
    for at in (now + 120, now + 270, now + 420):
        service.check(at)
    assert service.rule["report"]["resolved"] == now + 420
    assert len(service.calls) == 1


def test_upgrade_preserves_old_records_without_granting_identity():
    with sqlite3.connect(":memory:") as db:
        db.execute(
            "CREATE TABLE repairs(id INTEGER PRIMARY KEY, at INTEGER, name TEXT, "
            "problem TEXT, conditions TEXT, action TEXT, attempts INTEGER, "
            "outcome TEXT, ended INTEGER, returned INTEGER)"
        )
        db.execute("INSERT INTO repairs(name, outcome) VALUES('music','Verified')")
        repairs.tables(db)
        repairs.tables(db)
        assert db.execute("SELECT name,outcome,target FROM repairs").fetchone() == (
            "music",
            "Verified",
            None,
        )


def test_old_or_replaced_container_cannot_teach_new_app(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    rules = {"old": {"name": "music"}}
    for day in (24, 16, 8):
        at = now - day * DAY
        key = repairs.begin(
            q, at, "music", "Failed health check", "Restarted the app", target="old"
        )
        repairs.finish(q, key, at + 600, "Failed")
    known = repairs.lessons(q, now, rules)
    assert (
        repairs.advice(q, "music", "Docker health check failed", now, known)["limit"]
        == 1
    )
    assert not repairs.lessons(q, now, {"new": {"name": "music"}})
    assert not repairs.lessons(q, now, {**rules, "new": {"name": "music"}})
    assert "target" not in repairs.rows(q, now)[0]
    q.state["learning"] = {"reset": now}
    assert not repairs.lessons(q, now, rules)


def test_pause_excludes_the_return_even_when_the_repair_predates_it(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    rules = {"one": {"name": "music"}}
    key = repairs.begin(
        q, now - DAY, "music", "Failed health check", "Restarted the app", target="one"
    )
    repairs.finish(q, key, now - DAY + 600, "Verified")
    assert len(repairs.lessons(q, now, rules)) == 1
    q.state["learningPaused"] = now - 30
    repairs.begin(q, now, "music", "Failed health check", "Watched only", target="one")
    q.state["learningPaused"] = None
    assert not repairs.lessons(q, now, rules)
    assert repairs.lessons(q, now)[0]["temporary"] == 1


def test_reset_does_not_bypass_the_daily_safety_stop(service):
    repaired(service, 100)
    repaired(service, 5000, 900)
    service.healthy = False
    recovery.recover(
        None,
        None,
        {"one": service.rule},
        inventory(),
        lambda _: None,
        10000,
        learned_since=9999,
    )
    assert service.rule["status"] == recovery.REPEATED
    assert len(service.calls) == 2


def test_seven_day_measure_is_separate_from_recent_verification(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    for day, target in [(9, "old"), (2, "new")]:
        at = now - day * DAY
        key = repairs.begin(
            q, at, "music", "Failed health check", "Restarted the app", target=target
        )
        repairs.finish(q, key, at + 60, "Verified")
    row = repairs.lessons(q, now)[0]
    assert row["temporary"] == 0 and row["lasted"] == 2 and row["mature"] == 1
