import json
from types import SimpleNamespace

from harbor import causes
from harbor.scheduler import DEFAULTS

CALM = dict(ram=40, cpu=5, temp=50, capacity=100 * 1024**3, taken=10 * 1024**3)


def app(name, state="running", status="Up"):
    return dict(
        id=name, name=name, service=name, project="p", state=state, status=status
    )


def stack(*containers, online=True):
    return dict(
        enabled=True,
        online=online,
        projects=[dict(name="p", containers=list(containers))],
    )


def trace(inventory, needs=None, metrics=CALM, issues=(), **kw):
    return causes.trace(inventory, needs or {}, metrics, issues, DEFAULTS, **kw)


def test_database_failure_explains_the_apps_that_need_it():
    inventory = stack(
        app("db", "exited", "Exited (1)"),
        app("api", status="Up (unhealthy)"),
        app("web", status="Up (unhealthy)"),
        app("music"),
    )
    needs = dict(api=["db"], web=["api"], db=[], music=[])
    found = trace(inventory, needs)
    assert len(found) == 1 and found[0]["key"] == "app-db"
    assert found[0]["symptoms"] == ["api", "web"]
    assert found[0]["confidence"] == "Confirmed"
    alerts, covered, main = causes.problems(found)
    assert list(alerts) == ["cause-app-db"]
    assert covered == {"api", "web"} and main == {"db"}


def test_unhealthy_dependency_is_likely_not_confirmed():
    inventory = stack(
        app("db", status="Up (unhealthy)"), app("api", status="Up (unhealthy)")
    )
    assert trace(inventory, dict(api=["db"]))[0]["confidence"] == "Likely"


def test_stopped_dependency_is_the_cause():
    inventory = stack(
        app("db", "exited", "Exited (0)"), app("api", status="Up (unhealthy)")
    )
    found = trace(inventory, dict(api=["db"]))
    assert "db is stopped" == found[0]["title"]


def test_dependency_cycles_end():
    inventory = stack(
        app("a", status="Up (unhealthy)"), app("b", status="Up (unhealthy)")
    )
    assert trace(inventory, dict(a=["b"], b=["a"]))


def test_reachable_stopped_replica_explains_failure_through_healthy_api(tmp_path):
    services = {"web": {"depends_on": ["api"]}, "api": {"depends_on": ["db"]}, "db": {}}
    (tmp_path / "compose.json").write_text(json.dumps({"services": services}))
    inventory = stack(
        app("web", status="Up (unhealthy)"),
        app("api"),
        {**app("db-1", "exited", "Exited (0)"), "service": "db"},
        {**app("db-2"), "service": "db"},
        app("unrelated", "exited", "Exited (0)"),
    )
    needs = causes.dependencies(SimpleNamespace(active=lambda _: tmp_path), inventory)
    assert needs["api"] == ["db-1", "db-2"]
    (cause,) = trace(inventory, needs)
    assert cause["title"] == "db-1 is stopped"
    assert cause["symptoms"] == ["web"]


def test_host_pressure_groups_unrelated_failures():
    inventory = stack(
        app("a", status="Up (unhealthy)"), app("b", "exited", "Exited (1)")
    )
    full = dict(CALM, taken=CALM["capacity"] - 1024**2)
    found = trace(inventory, metrics=full, issues=("space",))
    assert [f["key"] for f in found] == ["space"]
    assert set(causes.holds(found, inventory)) == {"a", "b"}
    # Pressure alongside one failure is only a possibility. Nothing is held back.
    one = stack(app("a", status="Up (unhealthy)"), app("b"))
    found = trace(one, metrics=dict(CALM, ram=95))
    assert found[0]["confidence"] == "Possible" and not causes.holds(found, one)
    assert any(f["key"] == "app-a" for f in found)


def test_shared_pressure_needs_two_fresh_readings_even_if_one_app_recovers():
    rules = {name: {"name": name} for name in ("a", "b", "other")}
    a, b = app("a", status="unhealthy"), app("b", status="unhealthy")
    inventory = stack(a, b, app("other"))

    def check(now, **values):
        metrics = {**CALM, "at": now, **values}
        found = trace(inventory, metrics=metrics)
        return causes.pressure_holds(rules, found, inventory, metrics, DEFAULTS, {}, now)

    assert set(check(100, ram=95)) == {"a", "b"}
    a["status"] = "Up"
    assert "b" in check(160, ram=95)
    assert "b" in check(220)
    assert causes.pressure_status(rules)[0]["confirming"]
    assert "b" in check(280, at=220)
    assert "b" in check(340)
    assert "b" in check(400, ram=84)
    assert "b" in check(460)
    assert "b" in check(700)
    assert "b" in check(759)
    assert not check(760)
    assert not causes.pressure_status(rules)


def test_heat_hold_requires_temperature_and_bounds_background_pause():
    inventory = stack(app("a", status="unhealthy"), app("b", status="unhealthy"))
    rules = {"a": {"name": "one"}}
    q = SimpleNamespace(state={"rules": rules, "prevent": True}, suspended=lambda: False)
    hot = trace(inventory, issues=("heat",))
    causes.pressure_holds(rules, hot, inventory, CALM, DEFAULTS, {"heat"}, 100)
    assert causes.easing(q, 699)
    assert not causes.easing(q, 700)
    q.state["prevent"] = False
    assert not causes.easing(q, 200)
    for now, temp in [(200, 70), (260, None), (320, 84), (380, 70), (440, 70)]:
        m = {**CALM, "at": now, "temp": temp}
        held = causes.pressure_holds(rules, [], inventory, m, DEFAULTS, {}, now)
        assert ("a" in held) == (now < 440)


def test_pressure_checks_hold_due_retries_until_calm(monkeypatch):
    from unittest.mock import Mock

    from harbor import recovery

    first = app("web", status="unhealthy")
    inventory = stack(first, app("music", status="unhealthy"))
    rules = {"music": {"name": "music", "attempts": 0, "due": 1}}
    reserve = Mock(return_value=None)
    restart = Mock()
    monkeypatch.setattr(recovery, "classification", lambda _: ("failure", [], "unhealthy"))
    monkeypatch.setattr(recovery, "check_dependencies", lambda *_: "")
    monkeypatch.setattr(recovery, "docker", restart)

    def check(now, ram):
        metrics = {**CALM, "at": now, "ram": ram}
        holds = causes.pressure_holds(
            rules, trace(inventory, metrics=metrics), inventory, metrics, DEFAULTS, {}, now
        )
        recovery.recover(None, None, rules, inventory, Mock(), now, holds, reserve=reserve)

    check(100, 96)
    first["status"] = "Up"
    check(160, 96)
    check(220, 65)
    reserve.assert_not_called()
    restart.assert_not_called()
    check(280, 62)
    reserve.assert_called_once_with("music", 280)
    restart.assert_called_once_with("restart", "music", timeout=45)


def test_missing_drive_and_docker_hide_unknown_app_states():
    inventory = stack(app("a", "exited", "Exited (1)"))
    assert [f["key"] for f in trace(inventory, metrics=dict(offline=True))] == [
        "storage"
    ]
    assert [f["key"] for f in trace(stack(online=False))] == ["docker"]
    assert not trace(dict(enabled=False, online=False, projects=[]))


def test_healthy_server_has_no_causes():
    assert trace(stack(app("a"), app("b", "exited", "Exited (0)"))) == []
    assert [f["key"] for f in trace(stack(app("a")), network=True)] == ["network"]


def test_dependencies_come_from_compose_files(tmp_path):
    (tmp_path / "compose.json").write_text(
        json.dumps({"services": {"api": {"depends_on": ["db"]}, "db": {}}})
    )
    engine = SimpleNamespace(active=lambda name: tmp_path)
    inventory = stack(app("db"), app("api"))
    assert causes.dependencies(engine, inventory) == dict(api=["db"], db=[])
    engine.active = lambda name: None
    assert causes.dependencies(engine, inventory) == {}
