"""Exercise a Compose chain without touching a live Docker engine."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harbor import recovery


@pytest.fixture
def stack(tmp_path, monkeypatch):
    services = {
        "web": {"image": "web", "depends_on": ["api"]},
        "api": {"image": "api", "depends_on": {"db": {"condition": "service_healthy"}}},
        "db": {"image": "db"},
    }
    (tmp_path / "compose.json").write_text(json.dumps({"services": services}))
    containers = [
        {"service": s, "id": s, "name": s, "project": tmp_path.name} for s in services
    ]
    inventory = {"projects": [{"name": "stack", "containers": containers}]}
    s = SimpleNamespace(
        rules={"web": {"attempts": 0, "due": 0, "name": "web"}},
        unhealthy={"db", "web"},
        calls=[],
        containers=containers,
    )

    def inspect(target):
        if target in s.unhealthy:
            return "failure", [], "Docker health check failed"
        return "healthy", [], ""

    def restart(action, target, **kwargs):
        assert action == "restart"
        s.calls.append(target)
        s.unhealthy.remove(target)

    monkeypatch.setattr(recovery, "classification", inspect)
    monkeypatch.setattr(recovery, "docker", restart)

    def check(now):
        recovery.recover(
            Mock(active=lambda _: tmp_path),
            Mock(),
            s.rules,
            inventory,
            lambda _: None,
            now,
        )
        return s.rules["web"]

    s.check = check
    return s


def test_indirect_failure_waits_through_a_flap_and_reload(stack):
    s = stack
    rule = s.check(100)
    assert not s.calls and "Dependency db" in rule["status"]
    assert recovery.dependency_status(rule, 100)["service"] == "db"
    assert rule["attempts"] == 0
    s.unhealthy.remove("db")
    s.check(160)
    assert recovery.dependency_status(rule, 160)["recheck"] == 220
    s.unhealthy.add("db")
    s.check(220)
    s.unhealthy.remove("db")
    s.check(280)
    s.rules = json.loads(json.dumps(s.rules))
    s.check(330)
    assert not s.calls
    s.check(340)
    assert s.calls == ["web"]
    assert recovery.dependency_status(s.rules["web"], 340) is None


@pytest.mark.parametrize("change", ["gap", "clock", "replacement", "pause", "damaged"])
def test_unverified_time_never_counts_as_stability(stack, change):
    s = stack
    s.check(100)
    s.unhealthy.remove("db")
    rule = s.check(160)
    at = 220
    if change == "gap":
        at = 400
    elif change == "clock":
        at = 140
    elif change == "replacement":
        s.containers[-1]["id"] = "replacement"
    elif change == "pause":
        recovery.interrupt(rule)
    elif change == "damaged":
        rule["dependencyCheck"] = ["incomplete"]
        assert recovery.dependency_status(rule, at)["recheck"] is None
    s.check(at)
    assert not s.calls
    s.check(at + 60)
    assert s.calls == ([] if change == "pause" else ["web"])
    s.check(at + 120)
    assert s.calls == ["web"]


def test_no_false_success_or_restart_when_app_returns_on_its_own(stack):
    s = stack
    s.check(100)
    s.unhealthy.remove("web")
    rule = s.check(160)
    s.check(310)
    s.check(460)
    assert not rule["report"].get("resolved")
    s.unhealthy.clear()
    for at in (520, 670, 820):
        s.check(at)
    assert rule["report"]["resolved"] == 820
    assert not rule.get("waited") and not s.calls


def test_one_unhealthy_replica_blocks_even_if_first_is_healthy(stack):
    s = stack
    s.unhealthy.remove("db")
    s.containers.append({**s.containers[-1], "id": "db2"})
    s.unhealthy.add("db2")
    assert "Dependency db" in s.check(100)["status"]
    assert not s.calls


def test_dependency_graph_is_bounded_and_deduplicated():
    graph = {
        "web": {"depends_on": ["api", "db"]},
        "api": {"depends_on": ["db"]},
        "db": {"depends_on": ["api"]},
    }
    order = recovery.upstream(graph, "web")
    assert len(order) == 2 and set(order) == {"api", "db"}


def test_failed_database_is_checked_before_its_consumer(stack):
    stack.unhealthy.add("api")
    rule = stack.check(100)
    assert rule["dependencyName"] == "db" and not stack.calls
