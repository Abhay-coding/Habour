"""Exercise guarded rollouts without connecting to the host Docker daemon."""

import json
from types import SimpleNamespace

import pytest
from werkzeug.exceptions import HTTPException, ServiceUnavailable

from harbor import engine, recovery


@pytest.fixture
def project(tmp_path, monkeypatch):
    manager = engine.Engine(tmp_path)
    manager.enabled = True
    old = manager.root / "music" / "harbor-original"
    old.mkdir(parents=True)
    engine.write(old.parent / "current.json", old.name)
    doc = {"services": {"music": {"image": "example:1"}}, "volumes": {}}
    engine.write(old / "compose.json", doc)
    calls = []
    candidate = []
    readings = iter(["running first healthy"] * 4)

    def compose(folder, op, *args, **kwargs):
        calls.append((folder, op, *args))
        if op == "ps":
            return "" if "--all" in args else "music"
        if op == "config":
            candidate.append(folder)

    def inventory():
        return [
            {
                "project": folder.name,
                "id": folder.name,
                "service": "music",
                "state": "running",
                "status": "Up",
            }
            for folder in [old, *candidate]
        ]

    def docker(*args, **kwargs):
        if args[-1] == old.name:
            return "running old healthy"
        return next(readings)

    monkeypatch.setattr(manager, "compose", compose)
    monkeypatch.setattr(manager, "inventory", inventory)
    monkeypatch.setattr(engine, "docker", docker)
    monkeypatch.setattr(engine.time, "sleep", lambda seconds: None)

    def update(samples=None):
        nonlocal readings
        if samples is not None:
            readings = iter(samples)
        return manager.deploy(
            "music", "update", {"compose": "services:\n  music:\n    image: example:2"}
        )

    return manager, old, calls, update


@pytest.mark.parametrize(
    "failure", ["running later healthy", "exited first none", "running first unhealthy"]
)
def test_unstable_update_returns_to_original_services(project, failure):
    manager, old, calls, update = project
    with pytest.raises(HTTPException, match="Previous configuration retained"):
        update(["running first healthy", failure])
    assert manager.active("music") == old
    assert calls[-3][0] != old and calls[-3][1] == "down"
    assert calls[-2] == (calls[-3][0], "ps", "--all", "--quiet")
    assert calls[-1] == (old, "start", "music")
    assert not any(c[:2] == (old, "down") for c in calls)
    assert (
        manager.overview(True)["projects"][0]["updateReport"]["outcome"]
        == "Update rolled back"
    )
    assert "updateReport" not in manager.overview(False)["projects"][0]


def test_verified_update_promotes_candidate(project):
    manager, old, calls, update = project
    assert update()["ok"]
    assert manager.active("music") != old
    assert calls[-1] == (old, "down")
    assert (
        manager.overview(True)["projects"][0]["updateReport"]["outcome"]
        == "Update verified"
    )


def test_unconfirmed_teardown_never_starts_second_copy(project, monkeypatch):
    manager, old, calls, update = project
    original = manager.compose

    def blocked(folder, op, *args, **kwargs):
        if op == "down":
            raise ServiceUnavailable()
        return original(folder, op, *args, **kwargs)

    monkeypatch.setattr(manager, "compose", blocked)
    with pytest.raises(ServiceUnavailable):
        update(["running first unhealthy"])
    assert not any(c[1] == "start" for c in calls)
    assert manager.active("music") == old
    assert (
        manager.overview(True)["projects"][0]["updateReport"]["outcome"]
        == "Review required"
    )


def test_diagnose_oom_without_restarting_or_leaking_logs(monkeypatch):
    state = {
        "Status": "exited",
        "ExitCode": 137,
        "OOMKilled": True,
        "Error": "private text",
    }
    monkeypatch.setattr(recovery, "inspect", lambda target: (state, [], "no"))
    flag, _, diagnosis = recovery.classification("one")
    assert flag == "held" and "memory" in diagnosis and "private" not in diagnosis


def test_post_recovery_report_waits_for_stability(monkeypatch):
    rule = {"attempts": 0}
    events = []
    inventory = {
        "projects": [{"name": "music", "containers": [{"name": "music", "id": "one"}]}]
    }
    state = {"Status": "running", "Health": {"Status": "unhealthy"}}
    monkeypatch.setattr(recovery, "inspect", lambda target: (state, [], "no"))
    monkeypatch.setattr(recovery, "check_dependencies", lambda *args: "")
    monkeypatch.setattr(
        recovery,
        "docker",
        lambda *args, **kwargs: state["Health"].update(Status="healthy"),
    )

    def check(now):
        recovery.recover(None, None, {"one": rule}, inventory, events.append, now)

    check(10)
    check(70)
    assert rule["report"]["attempts"] == 1
    assert "health check" in rule["report"]["diagnosis"]
    check(220)
    assert "resolved" not in rule["report"]
    check(370)
    check(430)
    assert rule["report"]["resolved"] == 370
    assert len([e for e in events if "stable for" in e]) == 1
    assert json.loads(json.dumps(rule))["report"]["lastAttempt"] == 70


def test_missing_dependency_explains_why_recovery_waited(project, monkeypatch):
    manager, old, calls, update = project
    doc = {"services": {"music": {"depends_on": ["db"]}}}
    engine.write(old / "compose.json", doc)
    monkeypatch.setattr(
        recovery,
        "classification",
        lambda target: ("failure", [], "Health check failed"),
    )
    library = SimpleNamespace(check=lambda: None)
    inventory = {
        "projects": [
            {
                "name": "music",
                "containers": [
                    {
                        "name": "music",
                        "service": "music",
                        "project": old.name,
                        "id": "one",
                    }
                ],
            }
        ]
    }
    rule = {"attempts": 0, "due": 1}
    recovery.recover(
        manager, library, {"one": rule}, inventory, lambda event: None, 100
    )
    assert "Dependency db" in rule["report"]["blocker"]
    assert rule["attempts"] == 0 and not calls


def test_stopped_original_stays_stopped_on_rollback(project, monkeypatch):
    manager, old, calls, update = project
    compose = manager.compose

    def stopped(folder, op, *args, **kwargs):
        if folder == old and op == "ps":
            return ""
        return compose(folder, op, *args, **kwargs)

    monkeypatch.setattr(manager, "compose", stopped)
    with pytest.raises(HTTPException, match="left stopped"):
        update(["running first unhealthy"])
    assert not any(c[1] == "start" for c in calls)
    assert manager.active("music") == old
