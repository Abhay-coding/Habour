import json
from types import SimpleNamespace

import pytest

from harbor import admin, recovery
from tests.test_admin import manage
from tests.test_admin import phone as phone
from tests.test_server import client as client


def inventory(target="one"):
    container = dict(
        id=target,
        name="music",
        service="app",
        project="music_v1",
        state="running",
        status="unhealthy",
    )
    return dict(
        online=True,
        projects=[dict(name="music", status="Needs attention", containers=[container])],
    )


@pytest.fixture
def service(monkeypatch):
    state = SimpleNamespace(
        healthy=False,
        reason="Health check failed",
        calls=[],
        blocker="",
        rule=dict(name="music", attempts=0),
    )

    def inspect(target):
        return ("healthy", [], "") if state.healthy else ("failure", [], state.reason)

    def restart(*args, **kwargs):
        state.calls.append(args)
        state.healthy = True

    monkeypatch.setattr(recovery, "classification", inspect)
    monkeypatch.setattr(recovery, "docker", restart)
    monkeypatch.setattr(recovery, "check_dependencies", lambda *args: state.blocker)
    state.check = lambda now: recovery.recover(
        None, None, {"one": state.rule}, inventory(), lambda msg: None, now
    )
    return state


def repaired(s, start):
    s.healthy = False
    for offset in (0, 60, 210, 360):
        assert not s.check(start + offset)
    assert s.rule["report"]["resolved"] == start + 360


def test_recurrence_survives_restart_and_requires_verified_health(service):
    s = service
    repaired(s, 100)
    repaired(s, 5000)
    s.rule = json.loads(json.dumps(s.rule))
    s.healthy = False
    for now in (10000, 10100, 10500, 100000):
        assert "recovery-one" in s.check(now)
        assert s.rule["status"] == recovery.REPEATED
    assert s.rule["report"]["occurrences"] == 3
    assert len(s.calls) == 2
    s.healthy = True
    s.check(100010)
    s.blocker = "Dependency db is missing or unhealthy"
    assert s.check(100160)
    s.blocker = ""
    assert s.check(100310)
    assert s.check(100460)
    assert not s.check(100610)
    assert s.rule["report"]["resolved"] == 100610


@pytest.mark.parametrize("different", [True, False])
def test_different_or_expired_failure_does_not_pause(service, different):
    s = service
    repaired(s, 100)
    repaired(s, 5000)
    if different:
        s.reason = "Unexpected exit (code 1)"
    repaired(s, 10000 if different else 100000)
    assert len(s.calls) == 3 and s.rule["report"]["occurrences"] == 1


def test_missing_drive_and_replacement_never_trigger_restart(monkeypatch):
    def missing():
        raise OSError("private path")

    monkeypatch.setattr(
        recovery,
        "classification",
        lambda target: ("failure", [], "Health check failed"),
    )
    monkeypatch.setattr(
        recovery, "docker", lambda *a, **kw: pytest.fail("Unexpected restart")
    )
    rules = {"one": dict(name="music", attempts=0, due=0)}

    def check(now, target):
        return recovery.recover(
            None,
            SimpleNamespace(check=missing),
            rules,
            inventory(target),
            lambda msg: None,
            now,
        )

    assert not check(10, "one")
    assert "original drive" in check(310, "one")["recovery-one"]
    assert "replacement" in check(610, "new")["recovery-one"]
    assert rules["one"]["attempts"] == 0


def test_one_phone_alert_through_verification(client, phone, monkeypatch, service):
    app = client.application
    monitor = app.extensions["monitor"]
    q = app.extensions["compute"]
    monkeypatch.setattr(app.extensions["engine"], "overview", lambda owner: inventory())
    sent = []
    monkeypatch.setattr(admin, "push", lambda device, key: sent.append(key) or True)
    manage(phone, "alerts", profile="server123", push="ExpoPushToken[example]")
    q.state["rules"] = {"one": service.rule}
    monitor()
    assert not sent
    q.state["rules"]["one"]["attempts"] = 3
    monitor()
    manage(phone, "ack", incident="recovery-one")
    service.healthy = True
    monitor()
    entry = phone.get("/api/v1/manage").json["incidents"]["recovery-one"]
    assert entry["ack"] and sent == ["recovery-one"]


def test_failed_dependency_waits_without_spending_retries(service):
    s = service
    s.blocker = "Dependency db is missing or unhealthy"
    s.check(10)
    assert not s.check(70)
    assert "Dependency db" in s.check(370)["recovery-one"]
    assert s.rule["attempts"] == 0
    s.blocker = ""
    assert s.check(430)
    assert s.calls == [("restart", "one")]
    assert s.check(580)
    assert not s.check(730)


def test_container_changed_before_restart(service, monkeypatch):
    states = iter([("failure", [], "Health check failed"), ("held", [], "Manual stop")])
    monkeypatch.setattr(recovery, "classification", lambda _: next(states))
    service.rule["due"] = 0
    service.check(60)
    assert not service.calls and "due" not in service.rule
