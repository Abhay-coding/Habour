"""An update follows the owner's latest choice and never talks over other care."""

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harbor import points, updates
from tests.test_admin import manage
from tests.test_admin import phone as phone
from tests.test_monitoring import finish
from tests.test_monitoring import pilot as pilot
from tests.test_server import client as client

SHA = "a" * 64


@pytest.fixture
def slow(monkeypatch):
    """Hold a download open so the test can act while it runs."""
    begun, release = threading.Event(), threading.Event()

    def download(info, folder):
        begun.set()
        assert release.wait(20)
        return folder / "x"

    monkeypatch.setattr(updates, "download", download)
    return SimpleNamespace(begun=begun, release=release)


def stopped(pilot):
    pilot.app.config["RESTART"].assert_not_called()
    return not (pilot.updater.base / "update-request.json").exists()


@pytest.mark.parametrize("policy", ["automatic", "scheduled", "manual"])
def test_switching_to_manual_stops_a_running_update(pilot, slow, policy):
    item = pilot.updater
    item.state["policy"] = policy
    if policy == "manual":
        item.install_now(SHA)
    else:
        item.state["approved"] = SHA
        item.step(time.time(), True)
    assert slow.begun.wait(20)
    item.policy("manual")
    slow.release.set()
    finish(item)
    assert stopped(pilot)
    assert pilot.q.draining == 0


def test_withdrawn_schedule_stops_but_automatic_continues(pilot, slow):
    item = pilot.updater
    item.step(time.time(), True)
    assert slow.begun.wait(20)
    item.policy("scheduled")  # Now needs an approval nobody has given.
    slow.release.set()
    finish(item)
    assert stopped(pilot)


@pytest.mark.parametrize("attended", [False, True])
@pytest.mark.parametrize("route", ["dashboard", "phone"])
def test_focus_mode_during_a_download_prevents_the_restart(
    pilot, slow, client, phone, route, attended
):
    item = pilot.updater
    if attended:
        item.install_now(SHA)
    else:
        item.step(time.time(), True)
    assert slow.begun.wait(20)
    if route == "phone":
        sent = manage(phone, "hold", scope="compute", enabled=True)
    else:
        prefs = dict(pilot.q.state["prefs"], focus=True)
        sent = client.post_json("compute", op="settings", prefs=prefs)
    assert sent.status_code == 200
    slow.release.set()
    finish(item)
    assert stopped(pilot)
    assert "Focus Mode" in item.state["waiting"]
    assert pilot.q.updating == 0


def test_focus_mode_takes_back_a_waiting_request(pilot, client):
    item = pilot.updater
    item.step(time.time(), True)
    finish(item)
    request = item.base / "update-request.json"
    assert request.exists()
    prefs = dict(pilot.q.state["prefs"], focus=True)
    client.post_json("compute", op="settings", prefs=prefs)
    assert not request.exists() and pilot.q.updating == 0


def test_protected_application_started_during_a_download(pilot, slow):
    item = pilot.updater
    item.step(time.time(), True)
    assert slow.begun.wait(20)
    pilot.q.metrics["busy"] = True
    slow.release.set()
    finish(item)
    assert stopped(pilot) and "protected" in item.state["waiting"]


def test_failed_attended_install_leaves_no_permission(pilot, monkeypatch):
    item, app = pilot.updater, pilot.app
    good = updates.download
    monkeypatch.setattr(updates, "download", Mock(side_effect=OSError(1, "offline")))
    item.install_now(SHA)
    finish(item)

    def connected(info, folder):
        # Private access starts while the unattended retry downloads.
        monkeypatch.setitem(app.config, "PRIVATE_SESSION", True)
        return good(info, folder)

    monkeypatch.setattr(updates, "download", connected)
    later = item.state["pauseUntil"] + 1
    monkeypatch.setattr(time, "time", lambda: later)
    pilot.q.metrics["at"] = later
    item.step(later, True)
    finish(item)
    assert app.config["PRIVATE_SESSION"]
    assert stopped(pilot)
    assert "private access" in item.state["waiting"]


def test_old_saved_permission_is_dropped(tmp_path):
    (tmp_path / "updates.json").write_text(json.dumps(dict(attended=True)))
    queue = SimpleNamespace(state={})
    item = updates.Updater(tmp_path, queue, SimpleNamespace(config={}))
    assert "attended" not in item.state


def test_private_access_does_not_block_background_jobs(pilot, monkeypatch):
    item, q, now = pilot.updater, pilot.q, time.time()
    monkeypatch.setitem(pilot.app.config, "PRIVATE_SESSION", True)
    item.step(now, True)
    assert "private access" in item.state["waiting"]
    assert q.draining == 0


def test_draining_has_a_fixed_limit_and_a_rest(pilot, monkeypatch):
    item, q, start = pilot.updater, pilot.q, time.time()
    monkeypatch.setattr(item, "obstacle", lambda *a: updates.JOBS)
    held = 0
    for minute in range(60):
        now = start + minute * 60
        item.step(now, True)
        held += q.draining > now
    assert 0 < held <= 16
    item.step(start + 4600, True)
    assert q.draining > start + 4600  # Tries again after an hour.


def test_leaving_automatic_updates_releases_waiting_jobs(pilot, monkeypatch):
    item, now = pilot.updater, time.time()
    monkeypatch.setattr(item, "obstacle", lambda *a: updates.JOBS)
    item.step(now, True)
    assert pilot.q.draining > now
    item.policy("manual")
    assert pilot.q.draining == 0


def test_drill_and_update_never_overlap(pilot, slow, monkeypatch):
    auto = pilot.app.extensions["autonomy"]
    item, now = pilot.updater, time.time()
    begun, release = threading.Event(), threading.Event()

    def drill(*_):
        begun.set()
        assert release.wait(20)
        return dict(at=int(now), result="Passed", steps=[])

    monkeypatch.setattr(points, "drill", drill)
    points.capture(item.base, "test", now, force=True)
    pilot.q.state["drills"] = True
    # One monitor pass where both are due. The drill goes first.
    auto.before(now, True, {})
    assert begun.wait(20)
    assert not slow.begun.is_set()
    assert "drill" in item.state["waiting"]
    with pytest.raises(updates.Rejected):
        item.install_now(SHA)
    release.set()
    auto.thread.join(20)
    item.step(time.time(), True)
    assert slow.begun.wait(20)
    assert not auto.start_drill(time.time())
    slow.release.set()
    finish(item)
    # The server is about to restart, so a drill still has to wait.
    pilot.app.config["RESTART"].assert_called_once()
    assert not auto.start_drill(time.time())


def linux(tmp_path, monkeypatch, code, verdict):
    home, root = tmp_path / "home", tmp_path / "root"
    home.mkdir()
    request = dict(version="v9.0.0", sha256=SHA, at=int(time.time()))
    (home / "update-request.json").write_text(json.dumps(request))
    monkeypatch.setattr(updates, "latest", lambda name: request)
    monkeypatch.setattr(updates.os, "O_NOFOLLOW", 0, raising=False)

    def unpack(info, stage):
        source = stage / "harbor" / "deploy"
        source.mkdir(parents=True)
        (source / "install.sh").write_text("")
        archive = stage / "package.tar.gz"
        with updates.tarfile.open(archive, "w:gz") as bundle:
            bundle.add(stage / "harbor", "harbor")
        return archive

    monkeypatch.setattr(updates, "download", unpack)
    run = Mock(return_value=SimpleNamespace(returncode=code))
    if code is None:
        run.side_effect = updates.subprocess.TimeoutExpired("sh", 1)
    service = Mock()
    service.kept.return_value = verdict
    updates.apply_linux(home, root, run, service)
    return updates.read(root / "result.json")


@pytest.mark.parametrize(
    "code, verdict, outcome",
    [
        (0, None, "Installed"),
        (1, "restored", "Rolled back"),
        (1, "unchanged", "Failed"),
        (1, "", "Review required"),
        (None, "", "Review required"),
    ],
)
def test_linux_reports_only_what_it_verified(
    tmp_path, monkeypatch, code, verdict, outcome
):
    result = linux(tmp_path, monkeypatch, code, verdict)
    assert result["outcome"] == outcome
    if outcome == "Review required":
        assert "could not confirm" in result["detail"]


def test_previous_service_must_match_run_and_answer(tmp_path, monkeypatch):
    unit = tmp_path / "harbor.service"
    unit.write_text("old")
    answers = [("1" * 32, False)]
    active = [0]
    monkeypatch.setattr(updates.probe, "sample", lambda port: answers[-1])
    monkeypatch.setattr(updates.probe, "observe", lambda *a, **k: None)
    service = updates.Service(
        8787, unit, lambda *a, **k: SimpleNamespace(returncode=active[-1])
    )
    assert service.kept() == "unchanged"
    answers.append(("2" * 32, False))
    assert service.kept() == "restored"
    answers.append(("2" * 32, True))  # An empty first-time setup is not a restore.
    assert service.kept() == ""
    answers.append(("2" * 32, False))
    active.append(3)
    assert service.kept() == ""
    active.append(0)
    unit.write_text("new")
    assert service.kept() == ""
    unit.write_text("old")
    monkeypatch.setattr(updates.probe, "observe", Mock(side_effect=RuntimeError))
    assert service.kept() == ""
