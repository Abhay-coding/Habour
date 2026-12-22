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
