"""Settings that parse but are damaged inside, and holds that must outlive them."""

import copy
import json
import time

import pytest

from harbor import autonomy, backup, points, protect, server
from tests.test_compute import HOST

GUARD = dict(at=1_700_000_000, changed=5, missing=30, total=60, sampled=False)


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Start Harbor on the same folder as often as needed."""
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    opened = []

    def boot():
        while opened:
            opened.pop().extensions["compute"].db.close()
        app = server.create_app(tmp_path)
        opened.append(app)
        return app, app.extensions["compute"]

    app, q = boot()
    response = app.test_client().post(
        "/api/v1/setup",
        headers={"X-Harbor": "1"},
        json=dict(
            name="Tester", password="test-only-password", code=app.config["SETUP_CODE"]
        ),
    )
    assert response.status_code == 200
    (tmp_path / "Library" / "a.txt").write_text("a")
    q.enqueue("index")
    points.capture(tmp_path, "test", time.time())
    yield boot
    while opened:
        opened.pop().extensions["compute"].db.close()


def damage(path, change):
    data = json.loads(path.read_text("utf8"))
    change(data)
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("content", ["{", "{}", None])
def test_bulk_change_hold_survives_damaged_settings(start, tmp_path, content):
    app, q = start()
    protect.raise_alarm(q, 1_700_000_000, 5, 30, 60)
    q.save()
    path = tmp_path / "compute.json"
    path.unlink() if content is None else path.write_text(content)
    assert protect.active(tmp_path)  # Sync asks before Harbor has restarted.
    app, q = start()
    assert q.state["guard"] == GUARD and q.recovered
    called = []
    q.library.expire_trash = lambda: called.append(1) or 0
    app.extensions["cleanup"]()
    assert not called and protect.active(tmp_path)
    protect.reviewed(q, time.time())
    app.extensions["cleanup"]()
    assert called and not protect.active(tmp_path)
    app, q = start()
    assert not q.state.get("guard")


def test_pause_after_the_last_point_survives_damaged_settings(start, tmp_path):
    _, q = start()
    autonomy.pause(q, True)
    (tmp_path / "compute.json").write_text("{")
    _, q = start()
    assert q.state["paused"]
    autonomy.pause(q, False)
    _, q = start()
    assert not q.state["paused"]


def test_resume_overrides_an_older_paused_point(start, tmp_path):
    _, q = start()
    autonomy.pause(q, True)
    points.capture(tmp_path, "paused", time.time() + 60)
    autonomy.pause(q, False)
    (tmp_path / "compute.json").write_text("{}")
    _, q = start()
    assert q.recovered and not q.state.get("paused")
    _, q = start()
    assert not q.state.get("paused")


def test_interrupted_recovery_never_exposes_unprotected_settings(
    start, tmp_path, monkeypatch
):
    _, q = start()
    protect.raise_alarm(q, GUARD["at"], 5, 30, 60)
    q.save()
    path = tmp_path / "compute.json"
    damage(path, lambda d: d.update(jobs=[{}]))
    (tmp_path / points.HOLDS).write_text("{")
    write = points.write

    def interrupt_after_write(target, data):
        write(target, data)
        if target == path:
            raise OSError("interrupted after settings replacement")

    with monkeypatch.context() as patch:
        patch.setattr(points, "write", interrupt_after_write)
        with pytest.raises(OSError, match="interrupted"):
            start()
    assert protect.active(tmp_path)
    app, q = start()
    assert q.state["guard"] == GUARD
    q.library.expire_trash = lambda: pytest.fail("cleanup ran before review")
    app.extensions["cleanup"]()


def test_hold_of_an_earlier_version_is_kept(start, tmp_path):
    """Earlier previews kept the hold only inside the settings file."""
    start()
    holds = tmp_path / points.HOLDS
    path = tmp_path / "compute.json"
    damage(path, lambda d: d.update(guard=GUARD, jobs=[3]))
    holds.unlink(missing_ok=True)
    _, q = start()
    assert q.state["guard"] == GUARD
    # Nothing readable is left. Harbor asks instead of assuming all is well.
    path.write_text("{")
    holds.write_text("{")
    app, q = start()
    assert q.state["guard"]["unknown"]
    item = autonomy.waiting(q, app.extensions["autonomy"].updater)[0]
    assert item["kind"] == "guard" and "0 changed" not in item["text"]


def test_healthy_recovery_does_not_invent_a_hold(start, tmp_path):
    _, q = start()
    q.save()
    (tmp_path / "compute.json").write_text("{")
    _, q = start()
    assert q.recovered and not q.state.get("guard") and not q.state.get("paused")


@pytest.mark.parametrize(
    "job", [3, {}, dict(id="a"), dict(id="a", kind="index", state=None)]
)
def test_malformed_job_is_recovered(start, tmp_path, job):
    start()
    damage(tmp_path / "compute.json", lambda d: d["jobs"].append(job))
    app, q = start()
    assert q.recovered and q.jobs == []
    assert app.test_client().get("/api/v1/status").json["setup"] is False


def places(value, path=()):
    """Every position inside nested settings."""
    items = (
        value.items()
        if isinstance(value, dict)
        else enumerate(value)
        if isinstance(value, list)
        else ()
    )
    for key, item in items:
        yield (*path, key)
        yield from places(item, (*path, key))


def test_no_single_damaged_value_stops_startup(start, tmp_path):
    app, q = start()
    now = int(time.time())
    q.state.update(
        rules={"a" * 64: dict(name="web", attempts=0, status="Monitoring")},
        failures=[dict(at=now, name="web", kind="x")],
        fixes={"shares:web": dict(name="web", at=now)},
        durations=dict(index=[2.5]),
        background={"b" * 64: dict(name="wiki")},
        checks=[dict(at=now, ok=True)],
        drillPaths=["a.txt"],
        power=dict(idle=9, busy=38, price=7.5, currency="", cheapStart=0, cheapEnd=6),
        guard=GUARD,
        workers={},
        learning=dict(results=[]),
    )
    q.jobs.append(
        dict(
            q.jobs[0],
            id="c" * 20,
            kind="remux",
            path="a.mp4",
            stamp=[1, 2, 3],
            recipe=dict(mode="remux"),
            reserve=1,
            duration=60,
            state="Running",
        )
    )
    q.save()
    q.db.close()
    for name in ("compute.json", "state.json"):
        path = tmp_path / name
        good = json.loads(path.read_text("utf8"))
        assert points.complete(name, good)
        broken = []
        for place in places(good):
            for wrong in (None, 3, "x", [], {}, [3]):
                data = copy.deepcopy(good)
                target = data
                for key in place[:-1]:
                    target = target[key]
                target[place[-1]] = wrong
                if not points.complete(name, data):
                    continue  # Recovered from a point instead.
                if name == "compute.json":
                    try:
                        exercise(app, q, data)
                    except Exception as error:
                        broken.append((place, wrong, repr(error)[:80]))
        assert not broken, broken[:20]


def exercise(app, q, data):
    from harbor.scheduler import Scheduler

    library = q.library
    q.file.write_text(json.dumps(data))
    trial = Scheduler(library.base, library)
    try:
        now = time.time()
        trial.observe(dict(HOST, at=now), now)
        with trial.lock:
            trial.save("check")
        trial.maintenance_plan(now)
        [trial.estimate(j) for j in trial.jobs]
    finally:
        trial.db.close()


def test_folders_are_not_counted_as_restored_files(tmp_path):
    (tmp_path / "compute.json").write_text(
        json.dumps(dict(drillPaths=["docs", "empty"]))
    )
    names = {
        "Library/docs/": None,
        "Library/docs/sub/": None,
        "Library/docs/a.txt": "a",
        "Library/empty/": None,
        "Library/empty/inner/": None,
    }
    assert backup.selected(names, tmp_path) == {"docs": 1, "empty": 0}
