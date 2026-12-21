import shutil
import subprocess
import time

import pytest

from harbor import playback, recovery, scheduler
from harbor.scheduler import DEFAULTS, Scheduler, blocked, forecast
from tests.test_admin import manage
from tests.test_admin import phone as phone
from tests.test_server import client as client

CLIENT = dict(
    codecs=["h264", "aac"], types=["video/mp4"], height=1080, width=1920, kbps=10000
)
HOST = dict(cpu=15, ram=45, gpu=None, capacity=100 * 1024**3, taken=10 * 1024**3)


def sample(i, **extra):
    return {**HOST, "at": 1700000000 + i * 3600, **extra}


def test_forecasts():
    assert forecast([sample(0)])["disk"] == "Insufficient history"
    assert forecast([sample(i) for i in range(36)])["disk"].startswith("Stable")
    history = [
        sample(i, taken=(10 + i) * 1024**3, cpu=92 if i % 24 == 3 else 12)
        for i in range(43)
    ]
    result = forecast(history)
    assert result["disk"] == "About 2 days left"
    assert "Recurring" in result["cpu"]
    assert result["gpu"] == "Insufficient history"


@pytest.mark.parametrize(
    "key,value",
    [
        ("cpu", 78),
        ("gpu", 99),
        ("ram", 91),
        ("temp", 96),
        ("busy", True),
        ("battery", True),
    ],
)
def test_yield(key, value):
    m = sample(0, **{key: value})
    assert blocked(DEFAULTS, m, m["at"])
    assert blocked(DEFAULTS, sample(0), m["at"] + 25)


def test_overnight():
    start = int(time.time())
    hr = time.localtime(start).tm_hour
    policy = dict(DEFAULTS, quietStart=(hr - 1) % 24, quietEnd=(hr + 1) % 24)
    assert blocked(policy, dict(HOST, at=start), start) == "Quiet hours"
    assert not blocked(policy, dict(HOST, at=start), start, True)


def test_index(client, tmp_path):
    q = client.application.extensions["compute"]
    for i in range(160):
        (tmp_path / "Library" / f"item{i}").write_text(str(i))
    client.post_json("compute", op="index")
    job = q.jobs[0]
    q.metrics = dict(HOST, at=100)
    q.tick(100)
    assert job["state"] == "Suggested"
    client.post_json("compute", op="resume", id=job["id"])
    q.tick(101)
    assert job["count"] == 64
    assert q.search("item") == []
    q.metrics["busy"] = True
    q.tick(102)
    assert job["state"] == "Waiting" and job["count"] == 64
    q.metrics = dict(HOST, at=119)
    q.tick(119)
    assert job["count"] == 128
    q.tick(120)
    assert job["state"] == "Ready"
    assert q.search("item150") == [dict(path="item150", size=3)]
    client.post_json("compute", op="settings", prefs=dict(DEFAULTS, autoIndex=True))
    client.post_json("compute", op="index")
    restored = Scheduler(tmp_path, q.library)
    assert restored.jobs[0]["approved"]
    restored.db.close()


def test_phone_scope(client, phone):
    q = client.application.extensions["compute"]
    job = q.enqueue("index")
    assert phone.get("/api/v1/compute").status_code == 401
    assert manage(phone, "job", id=job["id"], action="resume").status_code == 403
    q.control(job["id"], "resume")
    assert manage(phone, "job", id=job["id"], action="pause").status_code == 200
    assert job["state"] == "Paused"
    assert phone.get("/api/v1/play?path=file.mp4").status_code == 401


def test_capped_recovery(monkeypatch):
    calls = []
    monkeypatch.setattr(
        recovery,
        "classification",
        lambda target: ("failure", [], "Health check failed"),
    )
    monkeypatch.setattr(recovery, "check_dependencies", lambda *args: "")
    monkeypatch.setattr(recovery, "docker", lambda *args, **kwargs: calls.append(args))
    rules = {"one": {"attempts": 0}}
    inventory = {
        "projects": [{"name": "project", "containers": [{"name": "app", "id": "one"}]}]
    }
    for now in [1, 60, 61, 180, 181, 420, 421, 999]:
        problems = recovery.recover(
            None, None, rules, inventory, lambda message: None, now
        )
    assert calls == [("restart", "one")] * 3
    assert "recovery-one" in problems
    recovery.decide(rules["one"], "healthy", 1000)
    assert rules["one"]["attempts"] == 3
    recovery.decide(rules["one"], "healthy", 1150)
    recovery.decide(rules["one"], "healthy", 1300)
    assert rules["one"]["attempts"] == 0


def test_dependency_and_stop_guards(monkeypatch):
    rule = dict(attempts=0, due=0)
    assert "manual" in recovery.decide(rule, "held", 100)
    assert "due" not in rule
    rule["due"] = 100  # A subsequent confirmed failure has completed its delay.
    assert not recovery.reliable_crash("abc", {"ExitCode": 137}, "no")
    monkeypatch.setattr(recovery, "docker", lambda *a, **kw: "start\nkill\ndie")
    assert not recovery.reliable_crash(
        "x", dict(ExitCode=1, StartedAt="yesterday"), "no"
    )
    monkeypatch.setattr(
        recovery,
        "classification",
        lambda target: ("failure", [], "Health check failed"),
    )
    monkeypatch.setattr(
        recovery, "check_dependencies", lambda *args: "Missing dependencies"
    )
    recovery.recover(
        None,
        None,
        {"one": rule},
        {"projects": [{"name": "music", "containers": [dict(id="one", name="music")]}]},
        print,
        100,
    )
    assert rule["attempts"] == 0 and "dependencies" in rule["status"]


def test_manual_stop_disarms(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    q.state["rules"]["x"] = dict(attempts=0)
    monkeypatch.setattr(
        app.extensions["engine"], "perform", lambda *args: dict(ok=True)
    )
    assert manage(client, "stop", id="x").status_code == 200
    assert not q.state["rules"]


def test_media_priority_and_manual_pause(client):
    q = client.application.extensions["compute"]
    job = q.enqueue("index")
    q.control(job["id"], "resume")
    q.playing = 101
    q.metrics = dict(HOST, at=100)
    q.tick(100)
    assert job["state"] == "Waiting" and "playback" in job["reason"]
    q.control(job["id"], "pause")
    q.tick(102)
    assert job["state"] == "Paused"
    q.control(job["id"], "resume")
    q.tick(103)
    assert job["state"] == "Ready"


def test_plan_network_and_codec():
    info = dict(
        video="h264", audio="aac", mime="video/mp4", width=800, height=600, kbps=5500
    )
    assert playback.plan(info, CLIENT)["mode"] == "direct"
    assert playback.plan(info, dict(CLIENT, kbps=1200))["mode"] == "transcode"
    assert playback.plan(dict(info, video="hevc"), CLIENT)["mode"] == "transcode"


@pytest.mark.skipif(
    not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")),
    reason="FFmpeg tools missing",
)
def test_real_playback(client, tmp_path):
    root = tmp_path / "Library"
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
            "2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(root / "clip.mp4"),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(root / "clip.mp4"),
            "-c",
            "copy",
            str(root / "clip.mkv"),
        ],
        check=True,
    )
    q = client.application.extensions["compute"]
    for mode, name, profile in [
        ("direct", "clip.mp4", CLIENT),
        ("remux", "clip.mkv", CLIENT),
        ("transcode", "clip.mp4", dict(CLIENT, height=180, width=320, kbps=500)),
    ]:
        r = client.post_json("compute", op="plan", path=name, client=profile)
        assert r.status_code == 200, r.json
        assert r.json["recipe"]["mode"] == mode
        url = "/api/v1/play?path=" + name
        if mode != "direct":
            job = q.job(r.json["id"])
            q.control(job["id"], "resume")
            for i in range(100):
                q.metrics = dict(HOST, at=100)
                q.tick(100)
                if job["state"] in scheduler.DONE:
                    break
                time.sleep(0.1)
            assert job["state"] == "Ready", job
            info = playback.probe(q.output(job))
            assert info["height"] == (360 if mode == "remux" else 180)
            url = "/api/v1/play?id=" + job["id"]
        with client.get(url, headers={"Range": "bytes=0-15"}) as result:
            assert result.status_code == 206 and len(result.data) == 16
    (root / "clip.mp4").write_bytes(b"changed")
    assert client.get(url).status_code == 410


def test_recovery_staggers_services_and_honors_oldest_due(monkeypatch):
    rules = {"later": {"attempts": 0, "due": 90}, "first": {"attempts": 0, "due": 60}}
    inventory = {
        "projects": [
            {"name": "app", "containers": [{"name": key, "id": key} for key in rules]}
        ]
    }
    calls = []
    monkeypatch.setattr(
        recovery,
        "classification",
        lambda target: ("failure", [], "Health check failed"),
    )
    monkeypatch.setattr(recovery, "check_dependencies", lambda *args: "")
    monkeypatch.setattr(recovery, "docker", lambda *args, **kwargs: calls.append(args))
    recovery.recover(None, None, rules, inventory, lambda msg: None, 100)
    assert calls == [("restart", "first")]
    assert rules["later"]["attempts"] == 0
    assert "next recovery check" in rules["later"]["status"]
    recovery.recover(None, None, rules, inventory, lambda msg: None, 160)
    assert calls[-1] == ("restart", "later")
    assert rules["later"]["restarts"] == [160]


def test_repeated_recoveries_keep_rolling_limit(monkeypatch):
    rule = {"attempts": 0}
    inventory = {
        "projects": [{"name": "app", "containers": [{"name": "music", "id": "one"}]}]
    }
    calls = []
    monkeypatch.setattr(
        recovery,
        "classification",
        lambda target: ("failure", [], "Health check failed"),
    )
    monkeypatch.setattr(recovery, "check_dependencies", lambda *args: "")
    monkeypatch.setattr(recovery, "docker", lambda *args, **kwargs: calls.append(args))

    def check(now):
        return recovery.recover(
            None, None, {"one": rule}, inventory, lambda msg: None, now
        )

    for start in (10, 610, 1210):
        check(start)
        check(start + 60)
        for elapsed in range(120, 421, 60):
            recovery.decide(rule, "healthy", start + elapsed)
        assert rule["attempts"] == 0
    assert "cooldown-one" in check(1810)
    assert rule["resume_at"] == 3670
    check(3669)
    assert len(calls) == 3
    check(3670)
    assert len(calls) == 4
    assert rule["resume_at"] == 4270  # Fourth restart also failed.


def test_missing_observations_never_restore_attempts():
    rule = {"attempts": 3}
    recovery.decide(rule, "healthy", 10)
    assert recovery.decide(rule, "healthy", 400) == "Verifying stability"
    recovery.recover(None, None, {"one": rule}, {"projects": []}, lambda msg: None, 460)
    assert "healthy_since" not in rule
    assert recovery.decide(rule, "failure", 500) == "Retry limit reached"


def test_enable_is_idempotent(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    monkeypatch.setattr(
        app.extensions["engine"],
        "resolve",
        lambda *args: {"state": "running", "name": "music"},
    )
    q.state["rules"]["one"] = {"attempts": 2, "restarts": [30, 180]}
    assert (
        client.post_json("compute", op="recovery", id="one", enabled=True).status_code
        == 200
    )
    assert q.state["rules"]["one"] == {"attempts": 2, "restarts": [30, 180]}


def test_docker_outage_interrupts_stability(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    rule = {"attempts": 2, "healthy_since": 60, "verified_at": 120, "restarts": [1, 30]}
    q.state["rules"]["one"] = rule
    monkeypatch.setattr(
        app.extensions["engine"],
        "overview",
        lambda *args: {"online": False, "projects": []},
    )
    app.extensions["monitor"]()
    assert rule["status"] == "Waiting for Docker"
    assert "verified_at" not in rule and "healthy_since" not in rule
    assert rule["attempts"] == 2 and rule["restarts"] == [1, 30]
