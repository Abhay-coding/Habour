"""Evidence for preventive memory repairs must belong to the same running app."""

import time
from unittest.mock import Mock

import pytest
from werkzeug.exceptions import ServiceUnavailable

from harbor import prevention, repairs, server
from tests.test_server import client as client  # noqa: PLC0414

DAY = 86400
MB = 1024**2


def start(q, monkeypatch, now, confirmed=True):
    engine = Mock()
    engine.resolve.return_value = {"state": "running"}
    call = Mock(side_effect=None if confirmed else ServiceUnavailable())
    monkeypatch.setattr(prevention, "docker", call)
    q.state["rules"]["one"] = {"name": "music"}
    leaks = {"one": {"name": "music", "start": 200 * MB, "end": 1000 * MB}}
    prevention.refresh_service(q, engine, leaks, now - DAY, True)
    call.assert_called_once()
    return q.state["fixes"]["leak:music"]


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
