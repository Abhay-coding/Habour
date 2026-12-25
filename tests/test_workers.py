import shutil
import subprocess
import threading
import time

import pytest
from werkzeug.serving import make_server

from harbor import playback, worker, workers
from harbor.worker import Worker
from tests.test_compute import CLIENT, HOST
from tests.test_server import client as client

STATS = dict(
    arch="x86_64",
    cores=8,
    cpu=10,
    ram=4096,
    free=20 * 1024**3,
    ffmpeg=True,
    battery=False,
    hot=False,
)


def pair(owner):
    invite = owner.post_json("workers", op="invite").json
    agent = owner.application.test_client()
    agent.environ_base["HTTP_X_HARBOR"] = "1"

    def call(action, **data):
        return agent.post("/api/v1/worker/" + action, json=data)

    token = call("pair", name="Studio", **invite).json["token"]
    assert call("pair", name="Again", **invite).status_code == 401
    agent.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    assert call("poll", **STATS).json["wait"] == "Idle"
    agent.call = call
    agent.token = token
    agent.key = token.split(".")[0]
    return agent


def pending(client, tmp_path):
    f = tmp_path / "Library" / "movie.mp4"
    f.write_bytes(b"dummy")
    q = client.application.extensions["compute"]
    return q.enqueue(
        "transcode",
        path=f.name,
        stamp=playback.signature(f),
        reserve=1000,
        recipe={"mode": "transcode"},
    )


def assign(client, agent, j):
    assert (
        client.post_json("workers", op="send", id=j["id"], worker=agent.key).status_code
        == 200
    )
    ticket = agent.call("poll", **STATS).json["ticket"]
    agent.environ_base["HTTP_X_ASSIGNMENT"] = ticket


def test_placement_preview_uses_scheduler_estimates(client, tmp_path):
    agent = pair(client)
    job = pending(client, tmp_path)
    url = "/api/v1/workers?video=" + job["id"]
    assert agent.get(url).status_code == 401
    preview = client.get(url).json["workers"][0]["estimate"]
    assert preview["seconds"] > 0 and preview["joules"] > 0
    assert "assignment" not in job
    agent.call("poll", **dict(STATS, free=1))
    assert client.get(url).json["workers"][0]["estimate"]["reason"] == "Not enough free space"
    agent.call("poll", **STATS)
    assert client.post_json("workers", op="auto", id=job["id"], workers=[agent.key]).status_code == 200
    assert str(preview["seconds"]) + "s" in job["reason"]
    assert client.get(url).status_code == 409


def test_worker_access(client, tmp_path):
    a = pair(client)
    b = pair(client)
    for name in ["home", "files", "compute", "workers", "manage", "metrics"]:
        assert a.get("/api/v1/" + name).status_code == 401
    j = pending(client, tmp_path)
    assign(client, a, j)
    b.environ_base["HTTP_X_ASSIGNMENT"] = a.environ_base["HTTP_X_ASSIGNMENT"]
    assert b.call("source").status_code == 409
    with a.call("source") as res:
        assert res.data == b"dummy"
    assert a.call("renew", **STATS).status_code == 200
    assert client.post_json("workers", op="revoke", worker=a.key).status_code == 200
    assert j["state"] == "Queued"
    assert a.call("source").status_code == 401
    assert a.call("poll", **STATS).status_code == 401


def test_expiry_and_stale_results(client, tmp_path):
    a = pair(client)
    j = pending(client, tmp_path)
    assign(client, a, j)
    q = client.application.extensions["compute"]
    q.pool.expire(time.time() + workers.LEASE + 1)
    assert j["state"] == "Queued" and j["approved"]
    assert a.call("result").status_code == 409
    assert a.call("renew", **STATS).status_code == 409
    assign(client, a, j)
    client.post_json("compute", op="pause", id=j["id"])
    assert a.call("source").status_code == 409
    assert j["state"] == "Paused"


def test_capacity_policy_and_wake_failure(client, tmp_path, monkeypatch):
    a = pair(client)
    j = pending(client, tmp_path)
    send = dict(op="send", id=j["id"], worker=a.key)
    assert a.call("poll", **dict(STATS, battery=True)).json["wait"] == "On battery"
    assert client.post_json("workers", **send).status_code == 409
    hour = time.localtime().tm_hour
    policy = dict(
        op="policy",
        worker=a.key,
        start=(hour + 1) % 24,
        end=(hour + 2) % 24,
        mac="00:11:22:33:44:55",
        battery=True,
    )
    client.post_json("workers", **policy)
    assert a.call("poll", **STATS).json["wait"] == "Outside schedule"
    client.post_json("workers", **dict(policy, start=0, end=0))
    q = client.application.extensions["compute"]
    q.pool.stats.clear()

    def fail(mac):
        raise OSError

    monkeypatch.setattr(workers, "wake", fail)
    assert client.post_json("workers", **send).status_code == 200
    assert j["state"] == "Queued" and "Wake failed" in j["reason"]


@pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("ffprobe", "ffmpeg")),
    reason="Requires media tools",
)
@pytest.mark.parametrize("tls", [False, True])
def test_real_handoff(client, tmp_path, monkeypatch, tls):
    path = tmp_path / "Library" / "video.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=12",
            "-t",
            "3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
    )
    q = client.application.extensions["compute"]
    a = pair(client)

    def plan(height):
        result = client.post_json(
            "compute",
            op="plan",
            path=path.name,
            client=dict(CLIENT, height=height, width=320),
        )
        return q.job(result.json["id"])

    j = plan(180)
    assert (
        client.post_json("workers", op="send", id=j["id"], worker=a.key).status_code
        == 200
    )
    context = None
    if tls:
        if not shutil.which("openssl"):
            pytest.skip("OpenSSL needed to issue a temporary test certificate")
        cert, key = str(tmp_path / "cert.pem"), str(tmp_path / "key.pem")
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-keyout",
                key,
                "-out",
                cert,
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            check=True,
        )
        context = (cert, key)
        monkeypatch.setenv("SSL_CERT_FILE", cert)
    http = make_server(
        "127.0.0.1", 0, client.application, threaded=True, ssl_context=context
    )
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(worker, "telemetry", lambda: STATS)
    try:
        scheme = "https" if tls else "http"
        agent = Worker(f"{scheme}://127.0.0.1:{http.server_port}", a.token)
        assert agent.once()
        assert not agent.once()
        assert j["state"] == "Ready" and playback.probe(q.output(j))["height"] == 180
        next_job = plan(144)
        assign(client, a, next_job)
        now = int(time.time()) + workers.LEASE + 2
        q.metrics = dict(HOST, at=now)
        for _ in range(100):
            q.tick(now)
            if next_job["state"] == "Ready":
                break
            time.sleep(0.1)
        assert next_job["state"] == "Ready"
        original = q.output(next_job).read_bytes()
        assert a.post("/api/v1/worker/result", data=b"late").status_code == 409
        assert q.output(next_job).read_bytes() == original
        assert len(list(q.cache.glob("*.mp4"))) == 2
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def test_worker_requires_private_transport():
    with pytest.raises(ValueError):
        Worker("http://server.test")


def test_account_recovery_revokes_workers(client):
    a = pair(client)
    invite = client.post_json("workers", op="invite").json
    assert (
        client.post_json(
            "recover", password="replacement password", code=client.recovery
        ).status_code
        == 200
    )
    assert a.call("poll", **STATS).status_code == 401
    assert a.call("pair", name="Test", **invite).status_code == 401


def test_automatic_failover(client, tmp_path):
    first, second, other = (pair(client) for _ in range(3))
    j = pending(client, tmp_path)
    q = client.application.extensions["compute"]
    first.call("poll", **dict(STATS, cores=16))
    other.call("poll", **dict(STATS, cores=16, cpu=0))
    assert (
        client.post_json("workers", op="auto", id=j["id"], workers=[]).status_code
        == 400
    )
    assert (
        client.post_json(
            "workers", op="auto", id=j["id"], workers=[second.key, first.key]
        ).status_code
        == 200
    )
    assert j["assignment"]["worker"] == first.key
    first.environ_base["HTTP_X_ASSIGNMENT"] = first.call("poll", **STATS).json["ticket"]
    second.call("poll", **STATS)
    j["assignment"]["until"] = time.time() - 1
    q.pool.expire(time.time())
    assert first.call("source").status_code == 409
    assert j["assignment"]["worker"] == second.key
    second.environ_base["HTTP_X_ASSIGNMENT"] = second.call("poll", **STATS).json[
        "ticket"
    ]
    assert second.call("renew", **dict(STATS, foreground=True)).status_code == 409
    assert j["state"] == "Queued" and "assignment" not in j
    assert other.call("poll", **STATS).json["wait"] == "Idle"
    assert "local server" in client.get("/api/v1/workers").json["history"][0]["text"]


def test_placement_costs_and_limits(client, tmp_path):
    a, b = pair(client), pair(client)
    j = pending(client, tmp_path)
    j["reserve"] = 100_000_000
    for agent, speed, power in [(a, 10, 20), (b, 100, 60)]:
        client.post_json(
            "workers",
            op="policy",
            worker=agent.key,
            start=0,
            end=0,
            mbps=speed,
            watts=power,
        )

    def schedule():
        client.post_json("workers", op="auto", id=j["id"], workers=[a.key, b.key])

    schedule()
    assert j["assignment"]["worker"] == b.key
    client.post_json("compute", op="pause", id=j["id"])
    client.post_json("workers", op="policy", worker=a.key, start=0, end=0, mbps=100)
    schedule()
    assert j["assignment"]["worker"] == a.key
    client.post_json("compute", op="pause", id=j["id"])
    a.call("poll", **dict(STATS, free=100))
    b.call("poll", **dict(STATS, battery=True))
    schedule()
    assert j["state"] == "Queued" and "assignment" not in j


def test_worker_invitation_lifecycle(client, monkeypatch):
    def issue():
        return client.post_json("workers", op="invite").json

    def status(ticket, cancel=False):
        return client.post_json(
            "workers", op="invite-status", id=ticket["id"], cancel=cancel
        ).json["status"]

    def join(ticket):
        return client.post_json("worker/pair", code=ticket["code"], name="Work PC")

    old = issue()
    current = issue()
    assert status(old, True) == "inactive"
    assert status(current) == "waiting"
    assert join(old).status_code == 401
    assert status(current, True) == "inactive"
    assert join(current).status_code == 401
    expired = issue()
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 121)
    assert join(expired).status_code == 401
    assert status(expired) == "inactive"
    valid = issue()
    assert join(valid).status_code == 200
    assert status(valid, True) == "paired"
    assert join(valid).status_code == 401


def test_waiting_video_moves_only_to_selected_worker(client, tmp_path):
    selected, other = pair(client), pair(client)
    job = pending(client, tmp_path)
    selected.call("poll", **dict(STATS, hot=True))
    client.post_json("workers", op="auto", id=job["id"], workers=[selected.key])
    assert job["state"] == "Queued"
    assert other.call("poll", **STATS).json["wait"] == "Idle"
    q = client.application.extensions["compute"]
    q.state["prefs"]["focus"] = True
    assert selected.call("poll", **STATS).json["wait"] == "Idle"
    q.state["prefs"]["focus"] = False
    assert selected.call("poll", **STATS).json["ticket"]
    assert job["assignment"]["worker"] == selected.key
    assert "eligible" not in job


def test_pausing_ends_automatic_placement(client, tmp_path):
    worker = pair(client)
    job = pending(client, tmp_path)
    worker.call("poll", **dict(STATS, hot=True))
    client.post_json("workers", op="auto", id=job["id"], workers=[worker.key])
    client.post_json("compute", op="pause", id=job["id"])
    client.post_json("compute", op="resume", id=job["id"])
    assert worker.call("poll", **STATS).json["wait"] == "Idle"
    assert job["state"] == "Queued"


def test_busy_worker_yields_before_transfer(client, tmp_path):
    first, second = pair(client), pair(client)
    job = pending(client, tmp_path)
    first.call("poll", **dict(STATS, cores=16))
    client.post_json(
        "workers", op="auto", id=job["id"], workers=[first.key, second.key]
    )
    assert job["assignment"]["worker"] == first.key
    first.call("poll", **dict(STATS, foreground=True))
    assert job["assignment"]["worker"] == second.key
    assert second.call("poll", **STATS).json["ticket"]


def offered(client, tmp_path, agent):
    j = pending(client, tmp_path)
    client.post_json("workers", op="auto", id=j["id"], workers=[agent.key])
    return j


def test_flaky_worker_rests_and_work_stays_local(client, tmp_path):
    a, b = pair(client), pair(client)
    pool = client.application.extensions["compute"].pool
    j = pending(client, tmp_path)
    client.post_json("workers", op="auto", id=j["id"], workers=[a.key, b.key])
    for _ in range(workers.MOVES):
        assert j["state"] == "Assigned"
        agent = a if j["assignment"]["worker"] == a.key else b
        agent.environ_base["HTTP_X_ASSIGNMENT"] = agent.call("poll", **STATS).json[
            "ticket"
        ]
        assert agent.call("fail").status_code == 200
    # Two computers dropped it, so it finishes here instead of moving again.
    assert j["state"] == "Queued" and j["placement"] == "Local server"
    now = time.time()
    assert not pool.shaky(a.key, now)
    pool.trouble[a.key] = [now - 60, now]
    assert pool.shaky(a.key, now)
    assert not pool.place(j, [a.key], now)
    assert not pool.shaky(a.key, now + workers.UNSTABLE + 1)


def test_pace_is_learned_within_bounds(client):
    a = pair(client)
    pool = client.application.extensions["compute"].pool
    j = dict(assignment=dict(worker=a.key, started=100, estimate=100))
    pool.learn(j, 300)
    assert pool.workers[a.key]["pace"] == 1.3
    for _ in range(20):
        pool.learn(j, 100000)
    assert pool.workers[a.key]["pace"] <= 5


def test_wake_needs_approval_and_is_limited(client, tmp_path, monkeypatch):
    a = pair(client)
    pool = client.application.extensions["compute"].pool
    sent = []
    monkeypatch.setattr(workers, "wake", sent.append)
    pool.stats.clear()
    j = offered(client, tmp_path, a)
    now = time.time()
    pool.workers[a.key]["mac"] = "00:11:22:33:44:55"
    pool.distribute(now)
    assert not sent  # A known address alone is not permission.
    policy = dict(op="policy", worker=a.key, start=0, end=0, wake=True)
    client.post_json("workers", **policy, mac="")
    assert not pool.workers[a.key]["wake"]
    client.post_json("workers", **policy, mac="00:11:22:33:44:55")
    for minute in range(24 * 60):
        pool.distribute(now + minute * 60)
    assert len(sent) == workers.WAKES
    assert j["state"] in ("Queued", "Waiting")
