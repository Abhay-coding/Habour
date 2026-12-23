"""Recovery ordering, quiet periods and confirmation for linked services."""

import json
from unittest.mock import Mock

import pytest

from harbor import chains, recovery
from tests.test_causes import app, stack, trace


@pytest.fixture
def outage():
    inv = stack(
        app("db", status="unhealthy"), app("api"), app("web", status="unhealthy")
    )
    needs = {"web": ["api"], "api": ["db"]}
    rules = {name: {"name": name, "report": {"started": 100}} for name in ("web", "db")}
    return inv, needs, rules


def track(inv, needs, rules, now):
    return chains.update(rules, inv, trace(inv, needs), chains.groups(inv, needs), now)


def test_group_survives_reload_and_waits_for_the_last_service(outage):
    inv, needs, rules = outage
    assert chains.groups(inv, needs) == {"db": {"web"}}
    assert track(inv, needs, rules, 100) == {"cause-app-db"}
    rules = json.loads(json.dumps(rules))
    assert track(inv, needs, rules, 399)
    assert not track(inv, needs, rules, 400)
    db, _, web = inv["projects"][0]["containers"]
    db["status"] = "Up"
    rules["db"].update(status="Healthy", healthy_since=420, report={"resolved": 720})
    track(inv, needs, rules, 720)
    assert chains.summary(rules, 720, False)[0]["stable"] == 1
    assert chains.summary(rules, 720, True)[0]["status"] == "Paused"
    web["status"] = "Up"
    rules["web"].update(status="Healthy", healthy_since=760)
    track(inv, needs, rules, 1060)
    assert "verified" not in rules["db"]["chain"]
    rules["web"]["report"]["resolved"] = 1060
    track(inv, needs, rules, 1060)
    assert chains.summary(rules, 1060, False) == [
        {"name": "db", "status": "Stability verified", "stable": 2, "count": 2}
    ]
    assert not chains.summary(rules, 1060 + 86401, False)


@pytest.mark.parametrize("reason", ["unapproved", "alert", "paused", "manual"])
def test_no_quiet_period_for_owner_intervention(outage, reason):
    inv, needs, rules = outage
    if reason == "unapproved":
        del rules["web"]
    elif reason == "alert":
        rules["db"]["alert"] = "Retry limit reached"
    elif reason == "manual":
        rules["db"]["status"] = "Stopped · manual start required"
    else:
        rules["web"]["report"]["paused"] = True
    assert not track(inv, needs, rules, 100)


def test_replacement_does_not_inherit_verification(outage):
    inv, needs, rules = outage
    track(inv, needs, rules, 100)
    inv["projects"][0]["containers"][-1]["id"] = "replacement"
    assert not track(inv, needs, rules, 160)
    assert chains.summary(rules, 160, False)[0]["status"] == "Needs attention"


def test_root_gets_the_first_available_restart(outage, monkeypatch):
    inv, needs, rules = outage
    inv["projects"][0]["containers"].append(app("other", status="unhealthy"))
    rules = {
        key: {"name": key, "attempts": 0, "due": due}
        for key, due in (("other", 1), ("db", 2))
    }
    monkeypatch.setattr(
        recovery, "classification", lambda _: ("failure", [], "unhealthy")
    )
    monkeypatch.setattr(recovery, "check_dependencies", lambda *_: "")
    monkeypatch.setattr(recovery, "needed", lambda *_: [])
    restart = Mock()
    monkeypatch.setattr(recovery, "docker", restart)
    recovery.recover(
        None, None, rules, inv, Mock(), 100, roots=chains.groups(inv, needs)
    )
    restart.assert_called_once_with("restart", "db", timeout=45)
    assert rules["other"]["attempts"] == 0
