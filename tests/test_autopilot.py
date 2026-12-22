import json
import sqlite3
import time
from types import SimpleNamespace

import pytest

from harbor import points, session, trends, updates
from harbor.scheduler import DAY, DEFAULTS
from tests.test_compute import HOST
from tests.test_server import client as client

OLD, NEW = b"old build", b"new build"


def fresh_state():
    return dict(name="", auth={}, events=[], prefs={}, apps=[], shares=[])


def fresh_compute():
    return dict(prefs=DEFAULTS.copy(), jobs=[], events=[], rules={}, indexed=0)


def owner_files(base, name="Home", **compute):
    state = dict(fresh_state(), name=name, password="hash")
    (base / "state.json").write_text(json.dumps(state))
    settings = dict(fresh_compute(), **{"care": True, **compute})
    (base / "compute.json").write_text(json.dumps(settings))


def test_damaged_settings_return_from_last_good_point(tmp_path):
    owner_files(tmp_path)
    assert points.capture(tmp_path, "test", 1_700_000_000)
    assert points.capture(tmp_path, "unchanged", 1_700_000_100) is None
    (tmp_path / "state.json").write_text('{"name": "Ho')
    data = points.load(tmp_path, "state.json", fresh_state)
    assert data["name"] == "Home" and data["password"] == "hash"
    kept = tmp_path / data["recovered"]["kept"]
    assert kept.read_text() == '{"name": "Ho'


def test_damaged_settings_without_a_point_never_reset_the_owner(tmp_path):
    (tmp_path / "state.json").write_text("{")
    with pytest.raises(ValueError):
        points.load(tmp_path, "state.json", dict)
    assert (tmp_path / "state.json").read_text() == "{"


def test_damaged_points_are_ignored_and_only_eight_are_kept(tmp_path):
    for n in range(11):
        owner_files(tmp_path, f"Home {n}")
        points.capture(tmp_path, "test", 1_700_000_000 + n)
    saved = points.points(tmp_path)
    assert len(saved) == points.KEEP
    newest = tmp_path / "recovery-points" / (saved[0]["id"] + ".json")
    newest.write_text(newest.read_text().replace("Home 10", "Someone"))
    assert points.points(tmp_path)[0]["content"]["state.json"]["name"] == "Home 9"


@pytest.mark.parametrize(
    "previous, expected",
    [
        (None, None),
        (dict(at=1000, boot=10.0, clean=True), None),
        (dict(at=1000, boot=10.0, clean=False), "crashes"),
        (dict(at=1000, boot=900.0, clean=False), "interruptions"),
        (dict(at=100, boot=10.0, clean=False), "interruptions"),
    ],
)
def test_crash_is_told_apart_from_power_loss(previous, expected):
    assert session.classify(previous, 10.0, 1100) == expected


def test_daily_history_outlives_raw_samples():
    db = sqlite3.connect(":memory:")
    trends.tables(db)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
    assert {"daily", "services", "journal"} <= tables


def swap(tmp_path):
    live = tmp_path / "app" / "Harbor.exe"
    home = tmp_path / "home"
    live.parent.mkdir()
    (home / "updates").mkdir(parents=True)
    live.write_bytes(OLD)
    (home / "updates" / "Harbor.exe").write_bytes(NEW)
    sha = updates.checksum(home / "updates" / "Harbor.exe")
    request = dict(version="v9.0.0", sha256=sha, at=int(time.time()))
    (home / "update-request.json").write_text(json.dumps(request))
    return updates.Swap(home, live), live, sha


def test_healthy_update_is_kept_and_unhealthy_one_is_undone(tmp_path):
    trial, live, sha = swap(tmp_path)
    assert trial.begin() and live.read_bytes() == NEW
    assert trial.rollback("Did not start")
    assert live.read_bytes() == OLD and trial.trial is None
    result = json.loads(trial.result.read_text())
    assert result["outcome"] == "Rolled back"
    assert [f["sha256"] for f in result["failed"]] == [sha]


def test_committed_update_can_still_be_undone_on_the_first_day(tmp_path):
    trial, live, _ = swap(tmp_path)
    assert trial.begin()
    trial.commit()
    assert trial.trial is None and live.read_bytes() == NEW
    assert trial.undo_recent("Kept stopping") and live.read_bytes() == OLD


def test_changed_package_is_never_installed(tmp_path):
    trial, live, _ = swap(tmp_path)
    (trial.home / "updates" / "Harbor.exe").write_bytes(b"tampered")
    assert not trial.begin()
    assert live.read_bytes() == OLD and not trial.pending.exists()


def release(monkeypatch, listed=None):
    name, tag, sha = "Harbor.exe", "v9.0.0", "a" * 64
    base = f"https://github.com/{updates.REPO}/releases/download/{tag}/"
    data = dict(
        tag_name=tag,
        draft=False,
        prerelease=False,
        assets=[
            dict(
                name=n,
                size=10,
                digest="sha256:" + sha,
                browser_download_url=base + n,
            )
            for n in (name, name + ".sha256")
        ],
    )
    monkeypatch.setattr(
        updates,
        "fetch",
        lambda url, *_: (
            json.dumps(data).encode()
            if url == updates.API
            else f"{listed or sha}  {name}\n".encode()
        ),
    )


def test_release_needs_two_matching_checksums(monkeypatch):
    release(monkeypatch)
    assert updates.latest("Harbor.exe")["sha256"] == "a" * 64
    release(monkeypatch, "b" * 64)
    with pytest.raises(updates.Rejected):
        updates.latest("Harbor.exe")


def test_only_official_https_hosts_are_used():
    assert updates.trusted("https://github.com/x")
    for url in (
        "http://github.com/x",
        "https://github.com.evil.test/x",
        "https://user@github.com/x",
        "https://github.com:8443/x",
    ):
        assert not updates.trusted(url)
    assert updates.number("v0.2.17-preview") < updates.number("v0.2.17")


def updater(tmp_path, sha="a" * 64):
    queue = SimpleNamespace(state={}, explain=lambda *a, **k: None)
    app = SimpleNamespace(config={}, logger=None)
    item = updates.Updater(tmp_path, queue, app)
    item.state["info"] = dict(version="v9.0.0", sha256=sha, size=1)
    return item


def test_failed_build_stays_blocked(tmp_path):
    item = updater(tmp_path)
    assert not item.blocked(item.state["info"])
    updates.conclude(
        tmp_path / "update-result.json", item.state["info"], "Rolled back", "Unhealthy"
    )
    assert "failed here before" in item.blocked(item.state["info"])


def test_owner_can_pause_and_steer_automation(client):
    q = client.application.extensions["compute"]
    view = client.get("/api/v1/autonomy").get_json()
    assert view["paused"] is None and view["autonomy"]["score"] is None

    def send(**data):
        return client.post("/api/v1/autonomy", json=data).status_code

    assert send(action="pause", enabled=True) == 200
    job = q.enqueue("index")
    q.metrics = dict(HOST, at=time.time())
    q.tick(time.time())
    assert next(j for j in q.jobs if j["id"] == job["id"])["state"] != "Running"
    assert client.get("/api/v1/autonomy").get_json()["paused"]
    assert send(action="drill") == 409
    assert send(action="pause", enabled=False) == 200
    assert send(action="switch", key="drills", enabled=False) == 200
    assert q.state["drills"] is False
    assert send(action="switch", key="unknown", enabled=True) == 400
    assert send(action="install", sha256="a" * 64) == 409
    assert send(action="recovered") == 200


def test_timeline_is_trimmed_after_ninety_days(client):
    q = client.application.extensions["compute"]
    now = time.time()
    q.explain("Test", "Old", now=now - 100 * DAY)
    q.explain("Test", "New", now=now)
    titles = [r[0] for r in q.db.execute("SELECT title FROM journal WHERE area='Test'")]
    assert titles == ["New"]


def test_automation_needs_the_owner(client):
    client.post("/api/logout", json={})
    fresh = client.application.test_client()
    assert fresh.get("/api/v1/autonomy").status_code in (401, 403)
    assert fresh.post("/api/v1/autonomy", json={}).status_code in (401, 403)
