"""A preventive restart must leave a working app alone during an outage."""

import json
import time
from unittest.mock import Mock

import pytest
from werkzeug.exceptions import ServiceUnavailable

from harbor import prevention, recovery, repairs
from tests.test_server import client as client  # noqa: PLC0414


@pytest.mark.parametrize(
    "problem, expected",
    [
        ("unhealthy", "app to be healthy"),
        ("replaced", "approved container"),
        ("offline", "Docker to reconnect"),
        ("inspect", "Could not verify"),
        ("compose", "Could not verify"),
        ("library", "Library drive unavailable"),
        ("volume", "Expected data volume"),
        ("db", "Dependency db"),
        ("missing", "Dependency db"),
        ("ready", None),
    ],
)
def test_refresh_checks_deployment(client, tmp_path, monkeypatch, problem, expected):
    q = client.application.extensions["compute"]
    engine = Mock()
    engine.active.return_value = tmp_path
    services = {
        "web": {"depends_on": ["api"], "volumes": ["data:/data"]},
        "api": {"depends_on": ["db"]},
        "db": {"image": "postgres"},
    }
    (tmp_path / "compose.json").write_text(
        "{" if problem == "compose" else json.dumps({"services": services})
    )
    items = [
        {"id": name, "service": name, "project": tmp_path.name, "state": "running"}
        for name in services
    ]
    if problem == "replaced":
        items[0]["id"] = "other"
    if problem == "missing":
        items.pop()
    if problem == "library":
        monkeypatch.setattr(q.library, "check", Mock(side_effect=OSError))
    engine.overview.return_value = {
        "online": problem != "offline",
        "projects": [{"name": "site", "containers": items}],
    }

    def classify(target):
        if problem == "inspect":
            raise ServiceUnavailable()
        mounts = [{"Type": "volume", "Name": tmp_path.name + "_data"}]
        failed = problem == "unhealthy" or (problem == "db" and target == "db")
        return (
            "failure" if failed else "healthy",
            [] if problem == "volume" else mounts,
            "",
        )

    monkeypatch.setattr(recovery, "classification", classify)
    volume = Mock()
    monkeypatch.setattr(recovery, "docker", volume)
    restart = Mock()
    monkeypatch.setattr(prevention, "docker", restart)
    now = int(time.time())
    monkeypatch.setattr(
        prevention, "started_at", lambda _: now - 200000 + restart.call_count
    )
    q.state["prevent"] = True
    q.state["rules"]["web"] = {"name": "web"}
    leaks = {"web": {"name": "web", "start": 10, "end": 100}}
    prevention.refresh_service(q, engine, leaks, now, True)
    if expected:
        restart.assert_not_called()
        assert expected in prevention.memory_checks(q, now)[0]["detail"]
        assert repairs.restart_budget(q, now)["used"] == 0
        assert "leak:web" not in q.state["fixes"]
        assert "restarts" not in q.state["rules"]["web"]
    else:
        volume.assert_called_once_with(
            "volume", "inspect", tmp_path.name + "_data", timeout=8
        )
        restart.assert_called_once_with("restart", "web", timeout=45)


@pytest.mark.parametrize("change", ["paused", "focus", "prevent", "remove"])
def test_policy_change_during_probe_cancels_restart(client, monkeypatch, change):
    q = client.application.extensions["compute"]
    q.state["prevent"] = True
    q.state["rules"]["web"] = {"name": "web"}
    now = int(time.time())

    def probe(*args):
        if change == "focus":
            q.state["prefs"]["focus"] = True
        elif change == "remove":
            q.state["rules"].clear()
        else:
            q.state[change] = change == "paused"
        return ""

    check = Mock(side_effect=probe)
    monkeypatch.setattr(prevention, "refresh_blocker", check)
    monkeypatch.setattr(prevention, "started_at", lambda _: now - 200000)
    restart = Mock()
    monkeypatch.setattr(prevention, "docker", restart)
    prevention.refresh_service(
        q, Mock(), {"web": {"name": "web", "start": 10, "end": 100}}, now, True
    )
    check.assert_called_once()
    restart.assert_not_called()
    assert repairs.restart_budget(q, now)["used"] == 0
