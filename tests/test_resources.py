import time
from unittest.mock import Mock

import pytest

from harbor import autonomy, prevention, resources
from tests.test_compute import HOST
from tests.test_server import client as client

DAY = 86400
MB = 1024**2


def usage(q, now, name="music", mem=200 * MB, cpu=2, late=None, days=3, step=600):
    rows = []
    for at in range(int(now - days * DAY), int(now) + 1, step):
        recent = late and now - at < 1800
        rows.append((at, name, name, *(late if recent else (mem, cpu))))
    if late:
        rows += [(int(now - i * 300) - 1, name, name, *late) for i in range(5)]
    with q.db:
        q.db.executemany("INSERT OR REPLACE INTO services VALUES (?,?,?,?,?)", rows)


def test_docker_sizes():
    assert resources.size("1.5GiB") == 1.5 * 1024**3
    assert resources.size("12kB") == 12000 and resources.size("0B") == 0
    assert resources.size("--") is None and resources.both("1kB / --") is None
    assert resources.both("1kB / 2kB") == 3000


def test_excess_needs_a_learned_baseline(client):
    q = client.application.extensions["compute"]
    now = time.time()
    usage(q, now, "new", days=0.2, late=(900 * MB, 2))
    usage(q, now, "calm")
    usage(q, now, "heavy", late=(900 * MB, 2))
    usage(q, now, "busy", late=(200 * MB, 180))
    found = {i["name"]: i for i in resources.apps(q, now)}
    assert not found["new"]["learned"] and not found["new"]["excess"]
    assert found["calm"]["learned"] and not found["calm"]["excess"]
    assert found["heavy"]["excess"] == "Uses 900 MB of memory. Usually 200 MB."
    assert "180%" in found["busy"]["excess"]


def test_unused_app_needs_a_quiet_week_and_network_readings(client):
    q = client.application.extensions["compute"]
    now = time.time()
    usage(q, now, "idle", cpu=0.1, days=8)
    assert not resources.unused(resources.apps(q, now), now)
    with q.db:
        q.db.executemany(
            "INSERT INTO traffic VALUES (?,?,?,?)",
            [(int(now - i * 300), "idle", 5000 - i, 0) for i in range(20)],
        )
    assert (
        "Almost no activity" in resources.unused(resources.apps(q, now), now)[0]["text"]
    )


def climb(now, values):
    n = len(values)
    return [dict(HOST, at=now - (n - i) * 300, ram=v) for i, v in enumerate(values)]


def test_contention_is_predicted_only_for_a_steady_climb():
    now = time.time()
    prefs = dict(cpu=80, ram=85)
    text = resources.ahead(climb(now, range(55, 81, 2)), prefs, now)
    assert "Memory" in text
    assert not resources.ahead(climb(now, [40, 75] * 6 + [78]), prefs, now)
    assert not resources.ahead(climb(now, [60] * 13), prefs, now)
    assert not resources.ahead(climb(now, [70, 72, 74]), prefs, now)


@pytest.fixture
def shared(client, monkeypatch):
    """One approved background app with a fake Docker that keeps its shares."""
    q = client.application.extensions["compute"]
    engine = client.application.extensions["engine"]
    box = dict(id="job", name="job", state="running", status="Up", service="job")
    inventory = dict(online=True, projects=[dict(name="p", containers=[box])])
    monkeypatch.setattr(engine, "resolve", lambda target, owner: box)
    shares = dict(job=0)

    def fake(*args, **kw):
        if args[0] == "inspect":
            return str(shares[args[-1]])
        shares[args[-1]] = int(args[2])

    monkeypatch.setattr(resources, "docker", fake)
    q.metrics = dict(HOST, at=time.time())
    q.state["prevent"] = True
    return client, q, engine, inventory, box, shares


def test_only_approved_apps_change_and_return_to_normal(shared):
    client, q, engine, inventory, box, shares = shared
    balancer = resources.Balancer()
    now = time.time()
    q.playing = now + 100
    balancer.step(q, engine, inventory, now)
    assert shares["job"] == 0  # Not approved yet.
    data = dict(action="background", id="job", enabled=True)
    assert client.post("/api/v1/autonomy", json=data).status_code == 200
    balancer.step(q, engine, inventory, now, recovering=True)
    assert shares["job"] == 0
    balancer.step(q, engine, inventory, now)
    assert shares["job"] == resources.LOWERED
    assert q.state["background"]["job"]["original"] == 1024
    q.playing = 0
    balancer.step(q, engine, inventory, now + 200)
    assert shares["job"] == resources.LOWERED  # Short pauses do not flip it back.
    balancer.step(q, engine, inventory, now + 200 + resources.CALM)
    assert shares["job"] == 1024 and "since" not in q.state["background"]["job"]
    titles = [r["title"] for r in autonomy.timeline(q, engine.base)]
    assert titles[0].startswith("Returned job") and "lower priority" in titles[1]


def test_harmful_change_is_undone_and_not_repeated(shared):
    client, q, engine, inventory, box, shares = shared
    balancer = resources.Balancer()
    now = time.time()
    resources.approve(q, engine, "job", True)
    for round_ in range(4):
        at = now + round_ * 1000
        box["status"] = "Up"
        q.playing = at + 900
        balancer.step(q, engine, inventory, at)
        box["status"] = "Up (unhealthy)"
        balancer.step(q, engine, inventory, at + 60)
        assert shares["job"] in (0, 1024)
    assert prevention.given_up(q, "shares:job", now + 4000)
    box["status"] = "Up"
    balancer.step(q, engine, inventory, now + 4100)
    assert shares["job"] == 1024


def test_restore_precedes_restart_and_keeps_retry_budget(shared, monkeypatch):
    from harbor import recovery, repairs

    _, q, engine, inventory, box, shares = shared
    now = int(time.time())
    q.playing = now + 2000
    rule = {"name": "job", "attempts": 0, "due": now}
    q.state["rules"]["job"] = rule
    resources.approve(q, engine, "job", True)
    balancer = resources.Balancer()
    balancer.step(q, engine, inventory, now)
    assert shares["job"] == resources.LOWERED
    box["status"] = "unhealthy"
    restart = Mock()
    monkeypatch.setattr(recovery, "docker", restart)
    monkeypatch.setattr(recovery, "check_dependencies", lambda *_: "")
    monkeypatch.setattr(recovery, "classification", lambda _: (
        ("failure", [], "Health check failed") if box["status"] == "unhealthy"
        else ("healthy", [], "")
    ))

    def check(at):
        recovery.recover(engine, q.library, q.state["rules"], inventory,
                         lambda *_: None, at, holds=resources.priority_holds(q, at))
        repairs.follow(q, "job", rule, at)

    check(now + 60)
    balancer.step(q, engine, inventory, now + 60)
    assert shares["job"] == 1024
    check(now + 120)
    assert "job" not in resources.priority_holds(q, now + 180)
    box["status"] = "Up"
    for offset in range(180, 481, 60):
        check(now + offset)
        balancer.step(q, engine, inventory, now + offset)
    restart.assert_not_called()
    assert not rule["attempts"] and shares["job"] == 1024
    assert resources.priority_checks(q, now + 480)[0]["status"] == "Stability verified"
    assert repairs.rows(q, now + 480)[0]["action"] == "Restored processor priority"


@pytest.mark.parametrize("change", ["withdraw", "pause"])
def test_priority_rechecks_permission_after_inspection(shared, monkeypatch, change):
    _, q, engine, inventory, _, shares = shared
    now = int(time.time())
    q.playing = now + 300
    resources.approve(q, engine, "job", True)

    def inspect(target):
        if change == "withdraw":
            resources.approve(q, engine, target, False)
        else:
            q.state["paused"] = now
        return 512

    monkeypatch.setattr(resources, "shares", inspect)
    resources.Balancer().step(q, engine, inventory, now)
    assert shares["job"] == 0
    assert "since" not in q.state["background"].get("job", {})
    assert "shares:job" not in q.state.get("fixes", {})


def test_manual_priority_change_is_preserved(shared):
    _, q, engine, inventory, box, shares = shared
    now = int(time.time())
    q.playing = now + 2000
    resources.approve(q, engine, "job", True)
    balancer = resources.Balancer()
    balancer.step(q, engine, inventory, now)
    shares["job"] = 768
    box["status"] = "unhealthy"
    balancer.step(q, engine, inventory, now + 60)
    assert shares["job"] == 768 and not q.state["background"]


def test_pause_and_withdrawn_approval_restore_the_priority(shared):
    client, q, engine, inventory, box, shares = shared
    balancer = resources.Balancer()
    now = time.time()
    resources.approve(q, engine, "job", True)
    q.playing = now + 9999
    balancer.step(q, engine, inventory, now)
    resources.approve(q, engine, "job", False)
    balancer.step(q, engine, inventory, now + 60)
    assert shares["job"] == 1024 and not q.state["background"]
    resources.approve(q, engine, "job", True)
    balancer.step(q, engine, inventory, now + 120)
    q.state["paused"] = 1
    balancer.step(q, engine, inventory, now + 180)
    assert shares["job"] == 1024
    balancer.step(q, engine, inventory, now + 240)
    assert shares["job"] == 1024


def test_replaced_container_is_forgotten(shared):
    client, q, engine, inventory, box, shares = shared
    resources.approve(q, engine, "job", True)
    box["id"] = "other"
    resources.Balancer().step(q, engine, inventory, time.time())
    assert not q.state["background"]


def test_unverified_change_is_not_reported(shared, monkeypatch):
    client, q, engine, inventory, box, shares = shared
    resources.approve(q, engine, "job", True)
    monkeypatch.setattr(resources, "apply", Mock(side_effect=ValueError("ignored")))
    q.playing = time.time() + 100
    resources.Balancer().step(q, engine, inventory, time.time())
    assert not any(r["area"] == "Resources" for r in autonomy.timeline(q, engine.base))


def test_reading_exactly_half_an_hour_old_is_not_recent(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    with q.db:
        q.db.execute(
            "INSERT INTO services VALUES (?,?,?,?,?)",
            (now - 1800, "a", "a", 200 * MB, 1),
        )
    assert resources.apps(q, now) == []
