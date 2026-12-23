"""Server-wide automatic restart limits, using disposable app rules."""

import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

from werkzeug.exceptions import ServiceUnavailable

from harbor import prevention, recovery, repairs, server
from tests.test_server import client as client  # noqa: PLC0414


def approve(q, *names):
    for name in names:
        q.state["rules"][name] = {"name": name, "attempts": 0, "due": 0}


def test_storm_waits_without_spending_app_retries(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    names = ["photos", "music", "files", "video", "chat"]
    approve(q, *names)
    projects = [
        {
            "name": name,
            "status": "Needs attention",
            "containers": [
                {
                    "id": name,
                    "name": name,
                    "service": name,
                    "state": "running",
                    "status": "Up (unhealthy)",
                }
            ],
        }
        for name in names
    ]
    monkeypatch.setattr(
        app.extensions["engine"],
        "overview",
        lambda _: {
            "online": True,
            "projects": projects,
        },
    )
    calls, healthy = [], set()

    def classify(name):
        if name in healthy:
            return "healthy", [], ""
        return "failure", [], "Docker health check failed"

    def restart(action, name, **kwargs):
        assert action == "restart"
        calls.append(name)
        healthy.add(name)

    monkeypatch.setattr(recovery, "classification", classify)
    monkeypatch.setattr(recovery, "check_dependencies", lambda *_: "")
    monkeypatch.setattr(recovery, "docker", restart)
    monitor = app.extensions["monitor"]
    now = int(time.time())
    monkeypatch.setattr(time, "time", lambda: now)
    for _ in range(5):
        monitor()
        now += 60
    assert calls == names[:3]
    view = client.get("/api/v1/autonomy").json["repairs"]["budget"]
    assert view["used"] == 3 and view["availableAt"] == now + 300
    assert sorted(view["waiting"]) == ["chat", "video"]
    for name in names[3:]:
        assert q.state["rules"][name]["attempts"] == 0
    healthy.add("video")
    now += 300
    monitor()
    assert calls == [*names[:3], "chat"]
    assert q.state["rules"]["video"]["attempts"] == 0


def test_idle_refresh_shares_limit_and_preserves_last_slot(client, monkeypatch):
    q = client.application.extensions["compute"]
    approve(q, "a", "b", "c", "d")
    now = time.time()
    engine = Mock()
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")
    docker = Mock()
    monkeypatch.setattr(prevention, "docker", docker)
    monkeypatch.setattr(prevention, "started_at", lambda _: now - 200000 + docker.call_count)

    def refresh(name):
        leak = {"name": name, "start": 10, "end": 100}
        prevention.refresh_service(q, engine, {name: leak}, now, True)

    refresh("a")
    assert repairs.reserve_restart(q, "b", now) is None
    refresh("c")
    assert docker.call_count == 1
    assert "leak:c" not in q.state["fixes"]
    assert repairs.reserve_restart(q, "d", now) is None
    assert repairs.reserve_restart(q, "c", now) == repairs.WAITING


def test_reservations_survive_relaunch_and_rule_removal(client, tmp_path):
    q = client.application.extensions["compute"]
    now = time.time()
    approve(q, "old")
    for offset in (0, 50, 100):
        assert repairs.reserve_restart(q, "old", now + offset) is None
    q.state["rules"].clear()
    q.save()
    second = server.create_app(tmp_path).extensions["compute"]
    try:
        approve(second, "new")
        assert repairs.reserve_restart(second, "new", now + 599) == repairs.WAITING
        assert repairs.reserve_restart(second, "new", now + 600) is None
        assert repairs.reserve_restart(second, "new", now + 601) == repairs.WAITING
    finally:
        second.db.close()


def test_concurrent_requests_cannot_overbook_or_bypass_pause(client):
    q = client.application.extensions["compute"]
    now = time.time()
    approve(q, "a")
    assert repairs.reserve_restart(q, "unapproved", now)
    q.state["paused"] = now
    assert repairs.reserve_restart(q, "a", now)
    q.state["paused"] = None
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: repairs.reserve_restart(q, "a", now), range(12))
        )
    assert results.count(None) == 3
    assert results.count(repairs.WAITING) == 9


def test_clock_rollback_keeps_a_bounded_wait(client):
    q = client.application.extensions["compute"]
    approve(q, "app")
    now = int(time.time())
    for _ in range(3):
        assert repairs.reserve_restart(q, "app", now + 7200) is None
    assert repairs.reserve_restart(q, "app", now) == repairs.WAITING
    assert repairs.restart_budget(q, now)["availableAt"] == now + 600
    assert repairs.reserve_restart(q, "app", now + 599) == repairs.WAITING
    assert repairs.reserve_restart(q, "app", now + 600) is None
    assert q.db.execute("SELECT count(*) FROM restart_attempts").fetchone()[0] == 1


def test_unconfirmed_restart_still_counts(client, monkeypatch):
    q = client.application.extensions["compute"]
    approve(q, "music")
    now = time.time()
    engine = Mock()
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")

    def timeout(*args, **kwargs):
        assert repairs.restart_budget(q, now)["used"] == 1
        raise ServiceUnavailable()

    monkeypatch.setattr(prevention, "docker", timeout)
    monkeypatch.setattr(prevention, "started_at", lambda _: now - 200000)
    leak = {"music": {"name": "music", "start": 10, "end": 100}}
    prevention.refresh_service(q, engine, leak, now, True)
    assert repairs.restart_budget(q, now + 10)["used"] == 1
