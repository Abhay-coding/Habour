"""Evidence for preventive memory repairs must belong to the same running app."""

import time
from unittest.mock import Mock

import pytest
from werkzeug.exceptions import ServiceUnavailable

from harbor import prevention, repairs, server
from tests.test_server import client as client  # noqa: PLC0414

DAY = 86400
MB = 1024**2


@pytest.mark.parametrize(
    "value", ["", "bad", "0001-01-01T00:00:00Z", "2026-01-01T00:00:00"]
)
def test_docker_start_time_must_be_valid_and_zoned(monkeypatch, value):
    monkeypatch.setattr(prevention, "docker", lambda *args, **kwargs: value)
    assert prevention.started_at("one") is None


def test_docker_utc_start_time(monkeypatch):
    monkeypatch.setattr(
        prevention, "docker", lambda *args, **kwargs: "2025-01-01T00:00:00.125000000Z\n"
    )
    assert prevention.started_at("one") == 1735689600.125


def test_only_the_current_run_can_supply_a_growth_baseline(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    leak = {"name": "music", "start": 50 * MB, "end": 1200 * MB, "since": now - 3 * DAY}
    readings(q, now - DAY - 3600, [30, 70, 100])
    readings(q, now, [400] * 97, step=900)
    assert prevention.current_growth(q, "one", leak, now - DAY, now) is None
    readings(q, now, [200 + 5 * n for n in range(97)], step=900)
    current = prevention.current_growth(q, "one", leak, now - DAY, now)
    assert current["name"] == "music"
    assert 200 * MB <= current["start"] < current["end"] < 700 * MB


def test_no_credit_if_docker_reports_an_unchanged_start(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    q.state["rules"]["one"] = {"name": "music"}
    engine = Mock()
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")
    monkeypatch.setattr(prevention, "started_at", lambda _: now - 3 * DAY)
    monkeypatch.setattr(prevention, "docker", Mock())
    leaks = {"one": {"name": "music", "start": 200 * MB, "end": 1000 * MB}}
    prevention.refresh_service(q, engine, leaks, now, True)
    prevention.settle_refresh(q, now, inventory())
    assert outcome(q, now) == "Unknown"
    assert repairs.restart_budget(q, now)["used"] == 1


def start(q, monkeypatch, now, confirmed=True):
    engine = Mock()
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")
    call = Mock(side_effect=None if confirmed else ServiceUnavailable())
    monkeypatch.setattr(prevention, "docker", call)
    monkeypatch.setattr(
        prevention, "started_at", lambda _: now - (DAY if call.called else 3 * DAY)
    )
    q.state["rules"]["one"] = {"name": "music"}
    leaks = {"one": {"name": "music", "start": 200 * MB, "end": 1000 * MB}}
    prevention.refresh_service(q, engine, leaks, now - DAY, True)
    call.assert_called_once()
    return q.state["fixes"]["leak:music"]


def test_same_container_another_run_is_not_a_success(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    row = start(q, monkeypatch, now)
    readings(q, now, [200, 200, 200])
    monkeypatch.setattr(prevention, "started_at", lambda _: now - 1200)
    prevention.settle_refresh(q, now, inventory())
    assert outcome(q, now) == "Unknown" and row["strikes"] == 0
    assert "restarted again" in row["detail"]


def test_unavailable_run_can_be_verified_later(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    row = start(q, monkeypatch, now)
    readings(q, now, [200, 200, 200])
    with monkeypatch.context() as patch:
        patch.setattr(prevention, "started_at", lambda _: None)
        prevention.settle_refresh(q, now, inventory())
    assert outcome(q, now) == "Checking" and "start time" in row["detail"]
    prevention.settle_refresh(q, now + 60, inventory())
    assert outcome(q, now + 60) == "Verified"


@pytest.mark.parametrize("age", [None, 300, -60])
def test_stale_growth_cannot_restart_a_new_or_unknown_run(client, monkeypatch, age):
    q = client.application.extensions["compute"]
    q.state["rules"]["one"] = {"name": "music"}
    now = int(time.time())
    engine = Mock()
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")
    monkeypatch.setattr(
        prevention, "started_at", lambda _: now - age if age is not None else None
    )
    restart = Mock()
    monkeypatch.setattr(prevention, "docker", restart)
    leaks = {"one": {"name": "music", "start": 200 * MB, "end": 1000 * MB}}
    prevention.refresh_service(q, engine, leaks, now, True)
    restart.assert_not_called()
    assert repairs.restart_budget(q, now)["used"] == 0
    assert not repairs.rows(q, now)
    assert prevention.memory_checks(q, now)[0]["status"] == "Deferred"


def readings(q, now, values, target="one", step=300):
    with q.db:
        q.db.executemany(
            "INSERT OR REPLACE INTO services VALUES (?,?,?,?,?)",
            [
                (now - i * step, target, "music", v * MB, 1.0)
                for i, v in enumerate(reversed(values))
            ],
        )


def inventory(target="one", status="Up (healthy)"):
    app = {"id": target, "state": "running", "status": status}
    return {"online": True, "projects": [{"containers": [app]}]}


def outcome(q, now):
    return repairs.rows(q, now)[0]["outcome"]


def test_missing_readings_are_not_evidence_of_failure(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    row = start(q, monkeypatch, now)
    row["strikes"] = 1
    prevention.settle_refresh(q, now)
    assert outcome(q, now) == "Checking"
    assert row["strikes"] == 1
    prevention.settle_refresh(q, now + 6 * 3600)
    assert outcome(q, now + 6 * 3600) == "Unknown"
    assert row["strikes"] == 1 and not row.get("check")
    assert not prevention.given_up(q, "leak:music", now + 6 * 3600)


@pytest.mark.parametrize(
    "values,expected",
    [
        ([250], "Checking"),
        ([900, 900, 250], "Checking"),
        ([150, 200, 900], "Checking"),
        ([250, 500, 600], "Verified"),
        ([700, 800, 900], "Failed"),
    ],
)
def test_median_and_latest_must_agree(client, monkeypatch, values, expected):
    q = client.application.extensions["compute"]
    now = int(time.time())
    row = start(q, monkeypatch, now)
    readings(q, now, values)
    prevention.settle_refresh(q, now, inventory())
    assert outcome(q, now) == expected
    assert row.get("strikes", 0) == int(expected == "Failed")
    assert repairs.totals(q, now)["successful"] == int(expected == "Verified")


@pytest.mark.parametrize(
    "case",
    [
        "replacement",
        "offline",
        "unhealthy",
        "starting",
        "future",
        "stale",
        "cluster",
        "zero",
    ],
)
def test_unreliable_readings_cannot_verify_a_restart(client, monkeypatch, case):
    q = client.application.extensions["compute"]
    now = int(time.time())
    start(q, monkeypatch, now)
    readings(
        q,
        now + {"future": 1200, "stale": -800}.get(case, 0),
        [0 if case == "zero" else 200] * 3,
        step=5 if case == "cluster" else 300,
    )
    current = {
        "replacement": inventory("two"),
        "offline": {"online": False, "projects": []},
        "unhealthy": inventory(status="Up (unhealthy)"),
        "starting": inventory(status="Up (health: starting)"),
    }.get(case, inventory())
    prevention.settle_refresh(q, now, current)
    assert outcome(q, now) == "Checking"


def test_evidence_can_arrive_after_relaunch(client, tmp_path, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    start(q, monkeypatch, now)
    prevention.settle_refresh(q, now, inventory())
    second = server.create_app(tmp_path).extensions["compute"]
    try:
        readings(second, now + 900, [100, 140, 150])
        prevention.settle_refresh(second, now + 900, inventory())
        assert outcome(second, now + 900) == "Verified"
        assert len(repairs.rows(second, now + 900)) == 1
    finally:
        second.db.close()


def test_dashboard_explains_missing_evidence_and_unknown_outcomes(client, monkeypatch):
    q = client.application.extensions["compute"]
    now = int(time.time())
    start(q, monkeypatch, now)
    readings(q, now, [200, 200, 200, 0])
    prevention.settle_refresh(q, now, inventory())
    (check,) = client.get("/api/v1/autonomy").json["repairs"]["memoryChecks"]
    assert check["status"] == "Checking" and check["deadline"] == now + 6 * 3600
    assert "readings" in check["detail"] and "target" not in check
    prevention.settle_refresh(q, now + 6 * 3600, inventory())
    (result,) = prevention.memory_checks(q, now + 6 * 3600)
    assert result["status"] == "Unknown" and result["deadline"] is None
    assert not prevention.memory_checks(q, now + 15 * DAY)


@pytest.mark.parametrize("confirmed", [True, False])
def test_intervening_or_unconfirmed_restart_gets_no_credit(
    client, monkeypatch, confirmed
):
    q = client.application.extensions["compute"]
    now = int(time.time())
    start(q, monkeypatch, now, confirmed)
    if confirmed:
        assert repairs.reserve_restart(q, "one", now) is None
    readings(q, now, [200, 200, 200])
    prevention.settle_refresh(q, now, inventory())
    assert outcome(q, now) == "Unknown"
