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
def test_real_handoff(client, tmp_path, monkeypatch):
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
    http = make_server("127.0.0.1", 0, client.application, threaded=True)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(worker, "telemetry", lambda: STATS)
    try:
        agent = Worker(f"http://127.0.0.1:{http.server_port}", a.token)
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
