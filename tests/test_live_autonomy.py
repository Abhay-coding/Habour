"""Opt-in drills with disposable containers and a disposable packaged server."""

import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from harbor import (
    autonomy,
    causes,
    incidents,
    learning,
    prevention,
    recovery,
    repairs,
    resources,
    server,
    trends,
    updates,
    watchdog,
)
from harbor.engine import docker
from harbor.scheduler import DEFAULTS

HEADERS = {"X-Harbor": "1", "Content-Type": "application/json"}


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("HARBOR_DOCKER", "1")
    app = server.create_app(tmp_path)
    client = app.test_client()
    client.environ_base["HTTP_X_HARBOR"] = "1"
    assert (
        client.post(
            "/api/v1/setup",
            json=dict(
                name="Drill",
                password=secrets.token_hex(20),
                code=app.config["SETUP_CODE"],
            ),
        ).status_code
        == 200
    )
    name = "harbor-" + secrets.token_hex(8)
    folder = app.extensions["engine"].root / "disposable" / name
    folder.mkdir(parents=True)
    (folder.parent / "current.json").write_text(json.dumps(name))
    (folder / "compose.json").write_text(
        json.dumps({"services": {"app": {"image": "alpine:3.22"}}})
    )
    made = []

    def run(*extra, command=("sleep", "300")):
        cid = docker(
            "run",
            "-d",
            "--network",
            "none",
            "--memory",
            "64m",
            "--label",
            "com.docker.compose.project=" + name,
            "--label",
            "com.docker.compose.service=app",
            *extra,
            "alpine:3.22",
            *command,
        )
        made.append(cid)
        return cid

    try:
        yield app, client, run
    finally:
        for cid in made:
            docker("rm", "-f", cid)
        app.extensions["compute"].db.close()


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
@pytest.mark.parametrize("shared", [False, True])
def test_forecast_holds_index_without_restarting_live_app(live, shared):
    """Use a real app and queue with an accelerated, synthetic pressure history."""
    app, _, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    label = "com.docker.compose.service="
    target = run("--label", label + "db")
    started = prevention.started_at(target)
    assert started
    now = learning.hour_start(time.time()) + 600
    q.state.update(prevent=True, rules={target: {"name": "app"}})
    q.state["prefs"].update(autoIndex=True, ram=78, quietStart=0, quietEnd=0)
    q.state["failures"] = [
        {"at": now + 400 - day * 86400, "name": "app", "target": target,
         "conditions": ["memory"]}
        for day in range(1, 4)
    ]
    q.metrics = {"at": now, "ram": 70, "cpu": 5, "capacity": 10**10, "taken": 0}
    job = q.enqueue("index")
    q.plan_at = now
    q.idle_at = q.window_end = None
    if shared:
        folder = engine.active("disposable")
        services = {"db": {"image": "alpine:3.22"}, "web": {"image": "alpine:3.22", "depends_on": ["db"]}}
        (folder / "compose.json").write_text(json.dumps({"services": services}))
        web = run("--label", label + "web")
        web_started = prevention.started_at(web)
        q.state["rules"][web] = {"name": "web"}
        q.state["failures"].extend([
            dict(event, target=web, name="web", at=event["at"] + 120, conditions=[])
            for event in q.state["failures"]
        ])
    inventory = engine.overview(False)
    needs = causes.dependencies(engine, inventory)
    prevention.run(q, engine, [], {}, True, now, inventory, needs)
    if shared:
        assert web in q.state["learning"]["incident"]["peers"]
    q.tick(now)
    assert job["state"] == "Waiting" and "predicted" in job["reason"]
    for step in range(1, 11):
        incidents.observe(q, engine.overview(False), now + step * 120, needs)
    if shared:
        assert web_started and prevention.started_at(web) == web_started
    assert incidents.summary(q, now + 1200)["status"] == "Stayed running"
    assert not incidents.active(q, now + 1200)
    assert prevention.started_at(target) == started
    assert repairs.restart_budget(q, now + 1200)["used"] == 0


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_adaptive_stop_preserves_live_app_and_restart_budget(live):
    """Supply three previous incidents and observe a real unhealthy container."""
    app, client, run = live
    q = app.extensions["compute"]
    target = run("--health-cmd", "false", "--health-interval", "1s", "--health-retries", "1")
    started = prevention.started_at(target)
    assert started
    deadline = time.monotonic() + 30
    while recovery.classification(target)[0] != "failure":
        assert time.monotonic() < deadline
        time.sleep(0.5)
    diagnosis = recovery.classification(target)[2]
    now = int(time.time())
    history = [
        {"started": now - day * 86400, "resolved": now - day * 86400 + 600,
         "attempts": 1, "diagnosis": diagnosis, "verifiedRestart": True}
        for day in (6, 4, 2)
    ]
    q.state["rules"][target] = {"name": "app", "attempts": 0, "due": 0, "history": history}
    app.extensions["monitor"]()
    plans = client.get("/api/v1/autonomy").json["repairs"]["strategies"]
    assert plans[0]["status"] == "Review needed" and plans[0]["returns"] == 3
    assert target not in json.dumps(plans)
    assert prevention.started_at(target) == started
    assert repairs.restart_budget(q, time.time())["used"] == 0


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_memory_failures_and_pause_with_real_containers(live):
    app, client, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    cid = run()
    inventory = engine.overview(False)
    trends.observe_services(q, inventory, time.time())
    autonomy.sample_services(q, inventory, time.time())
    rows = q.db.execute("SELECT id, mem FROM services").fetchall()
    assert [r[0] for r in rows] == [cid] and rows[0][1] > 0

    # While paused, a crashed app is reported but never restarted.
    bad = run(command=("sh", "-c", "sleep 1; exit 3"))
    q.state["rules"][bad] = dict(name="app", attempts=0, due=0)
    assert (
        client.post("/api/v1/autonomy", json=dict(action="pause", enabled=True))
    ).status_code == 200
    time.sleep(3)
    started = docker("inspect", "--format", "{{.State.StartedAt}}", bad)
    for _ in range(3):
        app.extensions["monitor"]()
    assert docker("inspect", "--format", "{{.State.StartedAt}}", bad) == started
    assert any(
        k.startswith("app-") for k in client.get("/api/v1/manage").json["incidents"]
    )
    # Resuming hands the same app back to bounded recovery.
    client.post("/api/v1/autonomy", json=dict(action="pause", enabled=False))
    app.extensions["monitor"]()
    assert q.state["rules"][bad]["status"].startswith("Retry in")
    q.state["rules"][bad]["due"] = 0  # Skip the deliberate one-minute wait.
    app.extensions["monitor"]()
    assert docker("inspect", "--format", "{{.State.StartedAt}}", bad) != started
    assert trends.observe_services(q, engine.overview(False), time.time()) is not None


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_failed_database_is_fixed_before_the_app_that_needs_it(live):
    app, client, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    project = json.loads((engine.root / "disposable" / "current.json").read_text())
    (engine.root / "disposable" / project / "compose.json").write_text(
        json.dumps(
            {
                "services": {
                    "db": {"image": "alpine:3.22"},
                    "web": {"image": "alpine:3.22", "depends_on": ["db"]},
                }
            }
        )
    )
    label = "com.docker.compose.service="
    # The database fails once and works after a restart.
    db = run(
        "--label",
        label + "db",
        command=("sh", "-c", "[ -f /ok ] && exec sleep 300; touch /ok; exit 1"),
    )
    web = run(
        "--label",
        label + "web",
        "--health-cmd",
        "false",
        "--health-interval",
        "1s",
        "--health-retries",
        "1",
    )

    def state(target, field):
        return docker("inspect", "--format", "{{.State." + field + "}}", target)

    until = time.monotonic() + 30
    while state(web, "Health.Status") != "unhealthy" and time.monotonic() < until:
        time.sleep(0.5)
    for target, name in ((db, "db"), (web, "web")):
        q.state["rules"][target] = dict(name=name, attempts=0, due=0)
    web_started = state(web, "StartedAt")
    monitor = app.extensions["monitor"]
    monitor()
    dashboard = client.get("/api/v1/autonomy").json
    causes = dashboard["causes"]
    plan = dashboard["repairs"]["coordination"]
    assert plan["status"] == "Background work held for recovery"
    chain = dashboard["repairs"]["chains"][0]
    assert chain["name"] == "db" and chain["count"] == 2
    assert chain["status"] == "Checking recovery"
    assert len(causes) == 1 and causes[0]["confidence"] == "Confirmed", causes
    assert causes[0]["symptoms"]
    # Skip the deliberate waits. Only the database is restarted.
    for _ in range(3):
        for rule in q.state["rules"].values():
            rule["due"] = 0
        monitor()
        if state(db, "Running") == "true":
            break
    assert state(db, "Running") == "true"
    assert state(web, "StartedAt") == web_started
    assert [q.state["rules"][t]["attempts"] for t in (db, web)] == [1, 0]
    # The outcome stays open until the app has been stable for a while.
    assert q.db.execute("SELECT COUNT(*) FROM repairs").fetchone()[0] >= 1


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_indirect_database_outage_keeps_web_running(live):
    app, client, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    folder = engine.active("disposable")
    services = {
        "db": {"image": "alpine:3.22"},
        "api": {"image": "alpine:3.22", "depends_on": ["db"]},
        "web": {"image": "alpine:3.22", "depends_on": ["api"]},
    }
    (folder / "compose.json").write_text(json.dumps({"services": services}))
    label = "com.docker.compose.service="
    db = run("--label", label + "db", command=("true",))
    run("--label", label + "api")
    web = run(
        "--label",
        label + "web",
        "--health-cmd",
        "false",
        "--health-interval",
        "1s",
        "--health-retries",
        "1",
    )
    until = time.monotonic() + 30
    while docker("inspect", "--format", "{{.State.Health.Status}}", web) != "unhealthy":
        assert time.monotonic() < until
        time.sleep(0.5)
    started = docker("inspect", "--format", "{{.State.StartedAt}}", web)
    q.state["rules"][web] = {"name": "web", "attempts": 0, "due": 0}
    app.extensions["monitor"]()
    dashboard = client.get("/api/v1/autonomy").json
    assert dashboard["repairs"]["dependencies"][0]["service"] == "db"
    assert q.state["rules"][web]["attempts"] == 0
    assert docker("inspect", "--format", "{{.State.StartedAt}}", web) == started
    assert docker("inspect", "--format", "{{.State.Running}}", db) == "false"


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
@pytest.mark.parametrize("external", [False, True])
def test_memory_verification_with_live_samples(live, external):
    """Use real Docker stats, a simulated high baseline and an accelerated clock."""
    app, _, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    target = run()
    q.state["prevent"] = True
    now = int(time.time()) + 86460
    q.state["rules"][target] = {"name": "app", "attempts": 0}
    leaks = {target: {"name": "app", "start": 10 * trends.MB, "end": 60 * trends.MB}}
    prevention.refresh_service(q, engine, leaks, now, True)
    assert q.state["fixes"]["leak:app"]["confirmed"]
    if external:
        docker("restart", target, timeout=45)
    due = now + 86400
    for at in (due, due + 300, due + 600):
        inventory = engine.overview(False)
        autonomy.sample_services(q, inventory, at)
        prevention.settle_refresh(q, at, inventory)
        outcome = repairs.rows(q, at)[0]["outcome"]
        if external:
            assert outcome == "Unknown"
            assert "restarted again" in q.state["fixes"]["leak:app"]["detail"]
        else:
            assert outcome == ("Verified" if at == due + 600 else "Checking")


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_server_limit_holds_fourth_container_without_a_retry(live):
    app, client, run = live
    q = app.extensions["compute"]
    containers = [
        run(
            "--health-cmd",
            "test -f /healthy",
            "--health-interval",
            "1s",
            "--health-retries",
            "1",
            command=(
                "sh",
                "-c",
                "test -f /booted && touch /healthy; touch /booted; exec sleep 300",
            ),
        )
        for _ in range(4)
    ]

    def inspect(cid, field):
        return docker("inspect", "--format", "{{.State." + field + "}}", cid)

    until = time.monotonic() + 30
    for index, cid in enumerate(containers):
        while inspect(cid, "Health.Status") != "unhealthy":
            assert time.monotonic() < until
            time.sleep(0.5)
        q.state["rules"][cid] = {"name": f"app-{index}", "attempts": 0, "due": 0}

    starts = [inspect(cid, "StartedAt") for cid in containers]
    for _ in range(4):
        app.extensions["monitor"]()
    assert [inspect(cid, "StartedAt") != at for cid, at in zip(containers, starts)] == [
        True,
        True,
        True,
        False,
    ]
    assert q.state["rules"][containers[-1]]["attempts"] == 0
    budget = client.get("/api/v1/autonomy").json["repairs"]["budget"]
    assert budget["used"] == 3 and budget["waiting"] == ["app-3"]


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_priority_rollback_precedes_a_due_restart(live):
    app, _, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    target = run("--cpu-shares", "512", "--health-cmd", "test ! -f /bad",
                 "--health-interval", "1s", "--health-retries", "1")
    started = prevention.started_at(target)
    assert started
    now = int(time.time())
    q.metrics = {"busy": True}
    q.state["rules"][target] = {"name": "app", "attempts": 0, "due": now}
    resources.approve(q, engine, target, True)
    balancer = resources.Balancer()
    balancer.step(q, engine, engine.overview(False), now)
    assert resources.shares(target) == resources.LOWERED
    docker("exec", target, "touch", "/bad")
    deadline = time.monotonic() + 30
    while recovery.classification(target)[0] != "failure":
        assert time.monotonic() < deadline
        time.sleep(0.5)
    inventory = engine.overview(False)
    recovery.recover(engine, q.library, q.state["rules"], inventory, lambda *_: None,
                     now + 60, holds=resources.priority_holds(q, now + 60))
    balancer.step(q, engine, inventory, now + 60)
    assert resources.shares(target) == 512
    assert target in resources.priority_holds(q, now + 120)
    assert prevention.started_at(target) == started
    assert not q.state["rules"][target]["attempts"]


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_background_app_gives_way_and_returns(live):
    app, client, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    cid = run("--cpu-shares", "512")
    balancer = resources.Balancer()
    now = time.time()
    q.metrics = dict(q.metrics, busy=True)
    balancer.step(q, engine, engine.overview(False), now)
    assert resources.shares(cid) == 512  # Never touched without approval.
    assert (
        client.post(
            "/api/v1/autonomy",
            json=dict(action="background", id=cid, enabled=True),
        ).status_code
        == 200
    )
    balancer.step(q, engine, engine.overview(False), now)
    assert resources.shares(cid) == resources.LOWERED
    q.metrics["busy"] = False
    balancer.step(q, engine, engine.overview(False), now + 60)
    assert resources.shares(cid) == resources.LOWERED
    balancer.step(q, engine, engine.overview(False), now + 60 + resources.CALM)
    assert resources.shares(cid) == 512
    assert docker("inspect", "--format", "{{.State.Running}}", cid) == "true"


@pytest.fixture
def packaged(tmp_path, monkeypatch):
    source = Path(os.getenv("HARBOR_EXE", "dist/Harbor.exe")).resolve(strict=True)
    exe = tmp_path / "program" / "Harbor.exe"
    exe.parent.mkdir()
    shutil.copyfile(source, exe)
    home = tmp_path / "data"
    home.mkdir()
    for key in list(os.environ):
        if key.startswith("HARBOR_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HARBOR_DOCKER", "0")
    app = server.create_app(home)
    response = app.test_client().post(
        "/api/v1/setup",
        json=dict(
            name="Drill", password=secrets.token_hex(20), code=app.config["SETUP_CODE"]
        ),
        headers={"X-Harbor": "1"},
    )
    cookie = response.headers["Set-Cookie"].split(";")[0]
    app.extensions["compute"].db.close()
    (home / "Library" / "check.txt").write_bytes(b"preserve me")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    def api(path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(
                "POST" if body else "GET",
                "/api/v1/" + path,
                json.dumps(body) if body else None,
                dict(HEADERS, Cookie=cookie),
            )
            res = conn.getresponse()
            data = json.loads(res.read())
            assert res.status == 200, data
            return data
        finally:
            conn.close()

    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    started = []

    def start():
        started.append(
            subprocess.Popen(
                [str(exe), "--server", "--no-browser"],
                env=dict(os.environ, HARBOR_HOME=str(home), PORT=str(port)),
                startupinfo=startup,
            )
        )
        return started[-1]

    def wait(check, limit=170):
        until = time.monotonic() + limit
        while time.monotonic() < until:
            if check():
                return
            time.sleep(1)
        files = {f.name: f.read_text() for f in home.glob("update*.json")}
        pytest.fail(f"Timed out. {files} {watchdog.history(home)}")

    try:
        yield exe, home, port, api, start, wait
    finally:
        for launcher in started:
            if launcher.poll() is None:
                for process in psutil.Process(launcher.pid).children(recursive=True):
                    process.kill()
                launcher.kill()
                launcher.wait(timeout=10)


windows = pytest.mark.skipif(
    sys.platform != "win32" or os.getenv("HARBOR_TEST_EXE") != "1",
    reason="Requires a Windows release build and HARBOR_TEST_EXE=1",
)


def begin_update(packaged):
    """Start an attended update to a build that works but has another identity."""
    exe, home, port, api, start, wait = packaged
    # Trailing bytes give the same working program a different identity.
    candidate = home / "updates" / "Harbor.exe"
    candidate.parent.mkdir()
    candidate.write_bytes(exe.read_bytes() + b"\0" * 16)
    sha = updates.checksum(candidate)
    (home / "updates.json").write_text(
        json.dumps(
            dict(
                policy="scheduled",
                checked=1,
                retry=int(time.time()) + 86400,
                info=dict(version="v9.0.0", sha256=sha, size=candidate.stat().st_size),
            )
        )
    )
    # Use the owner setting so a busy test computer can still run the drill.
    settings = dict(
        prefs=dict(DEFAULTS, ram=99, cpu=99), jobs=[], events=[], rules={}, indexed=0
    )
    (home / "compute.json").write_text(json.dumps(settings))
    launcher = start()
    wait(lambda: watchdog.healthy(port), 90)
    wait(lambda: api("compute")["samples"] is not None, 20)
    time.sleep(6)  # The first host reading must be recorded.
    waiting = api("autonomy")["update"]
    assert not waiting["blocked"] and not waiting["support"], waiting
    api("autonomy", dict(action="install", sha256=sha))
    return launcher, sha


@windows
def test_packaged_update_replaces_running_server(packaged):
    exe, home, port, api, start, wait = packaged
    own = exe.with_name("Harbor.previous-mine.exe")
    own.write_bytes(b"owner copy")
    _, sha = begin_update(packaged)
    wait(lambda: updates.read(home / "update-result.json").get("outcome"))
    result = updates.read(home / "update-result.json")
    assert result["outcome"] == "Installed", result
    assert updates.checksum(exe) == sha and watchdog.healthy(port)
    assert api("autonomy")["point"]["count"] >= 1
    assert own.read_bytes() == b"owner copy"
    assert (home / "Library" / "check.txt").read_bytes() == b"preserve me"


@windows
def test_packaged_update_killed_midway_is_finished_at_the_next_start(packaged):
    exe, home, port, api, start, wait = packaged
    launcher, sha = begin_update(packaged)

    def swapped():
        assert exe.is_file()
        return updates.checksum(exe) == sha

    wait(swapped)
    family = psutil.Process(launcher.pid).children(recursive=True)
    for process in [*family, psutil.Process(launcher.pid)]:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
    launcher.wait(timeout=10)
    assert not (home / "update-result.json").exists()
    # The settings file is lost as well. The saved point brings the owner back.
    (home / "state.json").unlink()
    start()
    wait(lambda: updates.read(home / "update-result.json").get("outcome"))
    assert updates.read(home / "update-result.json")["outcome"] == "Installed"
    assert watchdog.healthy(port) and updates.checksum(exe) == sha
    state = json.loads((home / "state.json").read_text())
    assert state["name"] == "Drill" and state["password"]


@windows
def test_packaged_update_that_cannot_start_is_undone(packaged):
    import ctypes

    exe, home, port, api, start, wait = packaged
    original = updates.checksum(exe)
    candidate = home / "updates" / "Harbor.exe"
    candidate.parent.mkdir()
    # A real program that always exits with an error for these arguments.
    shutil.copyfile(Path(os.environ["WINDIR"]) / "System32" / "where.exe", candidate)
    launcher = start()
    wait(lambda: watchdog.healthy(port), 90)
    request = dict(
        version="v9.0.0", sha256=updates.checksum(candidate), at=int(time.time())
    )
    (home / "update-request.json").write_text(json.dumps(request))
    child = next(
        p
        for p in psutil.Process(launcher.pid).children(recursive=True)
        if "--desktop-child" in p.cmdline()
    )
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.OpenProcess(1, False, child.pid))
    assert kernel.TerminateProcess(handle, updates.RESTART)
    kernel.CloseHandle(handle)
    wait(lambda: updates.read(home / "update-result.json").get("outcome"), 60)
    result = updates.read(home / "update-result.json")
    assert result["outcome"] == "Rolled back", result
    wait(lambda: watchdog.healthy(port), 90)
    assert updates.checksum(exe) == original
    assert request["sha256"] in [f["sha256"] for f in result["failed"]]
    assert (home / "Library" / "check.txt").read_bytes() == b"preserve me"


@pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)
def test_preventive_restart_waits_for_database(live):
    app, _, run = live
    q, engine = app.extensions["compute"], app.extensions["engine"]
    services = {
        "app": {"image": "alpine:3.22", "depends_on": ["db"]},
        "db": {"image": "alpine:3.22"},
    }
    (engine.active("disposable") / "compose.json").write_text(json.dumps({"services": services}))
    target = run()
    initial = prevention.started_at(target)
    assert initial
    q.state["prevent"] = True
    q.state["rules"][target] = {"name": "app"}
    now = int(time.time()) + 86460
    leaks = {target: {"name": "app", "start": 10 * trends.MB, "end": 60 * trends.MB}}
    prevention.refresh_service(q, engine, leaks, now, True)
    assert "Dependency db" in q.refresh_holds[target]["detail"]
    assert prevention.started_at(target) == initial
    assert repairs.restart_budget(q, now)["used"] == 0
    run("--label", "com.docker.compose.service=db")
    prevention.refresh_service(q, engine, leaks, now, True)
    assert q.state["fixes"]["leak:app"]["confirmed"]
    assert repairs.restart_budget(q, now)["used"] == 1
    assert not q.refresh_holds
