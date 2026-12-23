"""Power cuts, missing files, clock changes and other work at an awkward moment."""

import http.client
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from werkzeug.exceptions import NotFound

from harbor import autonomy, backup, points, prevention, startup, updates, watchdog
from harbor.coordination import Slot
from tests.test_autopilot import NEW, OLD, fresh_compute, fresh_state, owner_files
from tests.test_autopilot import swap as swap_files
from tests.test_compute import HOST
from tests.test_monitoring import finish
from tests.test_monitoring import pilot as pilot
from tests.test_server import client as client

SHA = "a" * 64
FRESH = {"state.json": fresh_state, "compute.json": fresh_compute}


# Settings recovery


@pytest.mark.parametrize("name", ["state.json", "compute.json"])
def test_missing_settings_return_from_a_recovery_point(tmp_path, name):
    owner_files(tmp_path, paused=5)
    points.capture(tmp_path, "test", 1_700_000_000)
    (tmp_path / name).unlink()
    data = points.load(tmp_path, name, FRESH[name])
    assert data.get("password") == "hash" or data.get("paused") == 5
    assert data["recovered"]["kept"] is None
    assert json.loads((tmp_path / name).read_text()) == data


def test_missing_settings_with_only_damaged_points_never_reset(tmp_path):
    owner_files(tmp_path)
    points.capture(tmp_path, "test", 1_700_000_000)
    for path in (tmp_path / "recovery-points").iterdir():
        path.write_text("{")
    (tmp_path / "state.json").unlink()
    with pytest.raises(ValueError):
        points.load(tmp_path, "state.json", dict)


def test_new_folder_still_gets_first_time_setup(tmp_path):
    assert points.load(tmp_path, "state.json", lambda: dict(name="")) == dict(name="")
    owner_files(tmp_path)
    (tmp_path / "compute.json").unlink()
    points.capture(tmp_path, "test", 1_700_000_000)
    # The point holds nothing for this file, so there is nothing to report.
    assert points.load(tmp_path, "compute.json", dict) == {}


def test_power_cut_during_settings_recovery_can_be_repeated(tmp_path, monkeypatch):
    owner_files(tmp_path)
    points.capture(tmp_path, "test", 1_700_000_000)
    (tmp_path / "state.json").write_text("{broken")
    with monkeypatch.context() as patch:
        patch.setattr(points, "write", Mock(side_effect=KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            points.load(tmp_path, "state.json", fresh_state)
    assert (tmp_path / "state.json").exists()
    assert points.load(tmp_path, "state.json", fresh_state)["name"] == "Home"


def test_sign_in_startup_and_watchdog_accept_recoverable_settings(tmp_path):
    owner_files(tmp_path, care=False)
    points.capture(tmp_path, "test", 1_700_000_000)
    (tmp_path / "state.json").write_text("{")
    assert startup.recoverable(tmp_path)
    (tmp_path / "compute.json").unlink()
    assert not watchdog.enabled(tmp_path)  # The owner's choice survives the loss.
    owner_files(tmp_path)
    points.capture(tmp_path, "test", 1_700_000_100)
    (tmp_path / "compute.json").write_text("{")
    assert watchdog.enabled(tmp_path)


def test_point_from_a_wrong_clock_does_not_hide_newer_settings(tmp_path):
    owner_files(tmp_path, "Old")
    points.capture(tmp_path, "test", 1_900_000_000)
    owner_files(tmp_path, "New")
    points.capture(tmp_path, "test", 1_700_000_000)
    assert points.points(tmp_path)[0]["content"]["state.json"]["name"] == "New"
    assert points.capture(tmp_path, "test", 1_700_000_060) is None


@pytest.mark.parametrize(
    "name, damage",
    [
        ("state.json", lambda d: {}),
        ("state.json", lambda d: dict(d, apps={})),
        ("state.json", lambda d: {k: v for k, v in d.items() if k != "password"}),
        ("state.json", lambda d: fresh_state()),
        ("compute.json", lambda d: {}),
        ("compute.json", lambda d: dict(d, prefs={})),
        ("compute.json", lambda d: dict(d, prefs=dict(d["prefs"], cpu="75"))),
        ("compute.json", lambda d: dict(d, rules=[])),
        ("compute.json", lambda d: dict(d, learning=3)),
    ],
)
def test_valid_json_with_damaged_structure_is_recovered(tmp_path, name, damage):
    owner_files(tmp_path, paused=5, care=False)
    points.capture(tmp_path, "test", 1_700_000_000)
    path = tmp_path / name
    broken = json.dumps(damage(json.loads(path.read_text())))
    path.write_text(broken)
    # Damaged settings must never become the newest "good" copy.
    with pytest.raises(ValueError):
        points.capture(tmp_path, "test", 1_700_000_100)
    assert not watchdog.enabled(tmp_path)
    data = points.load(tmp_path, name, FRESH[name])
    assert points.complete(name, data)
    assert data.get("password") == "hash" or data.get("paused") == 5
    assert (tmp_path / data["recovered"]["kept"]).read_text() == broken


def test_server_starts_after_both_files_lost_their_structure(tmp_path, monkeypatch):
    from harbor.server import create_app

    owner_files(tmp_path)
    points.capture(tmp_path, "test", 1_700_000_000)
    for name in FRESH:
        (tmp_path / name).write_text("{}")
    monkeypatch.delenv("HARBOR_MOUNT", raising=False)
    app = create_app(tmp_path)
    try:
        status = app.test_client().get("/api/v1/status").json
        assert status["setup"] is False or status.get("name") == "Home"
        assert app.extensions["compute"].recovered
    finally:
        app.extensions["compute"].db.close()


def test_empty_settings_without_a_point_never_reset_the_owner(tmp_path):
    (tmp_path / "state.json").write_text("{}")
    with pytest.raises(ValueError):
        points.load(tmp_path, "state.json", fresh_state)
    assert (tmp_path / "state.json").read_text() == "{}"


def test_older_point_replaces_one_saved_from_damaged_settings(tmp_path):
    owner_files(tmp_path, care=False)
    points.capture(tmp_path, "good", 1_700_000_000)
    content = points.points(tmp_path)[0]["content"]
    content["compute.json"] = dict(prefs=[])
    bad = dict(at=1_700_000_500, content=content, digest=points.digest(content))
    path = tmp_path / "recovery-points" / "1700000500-aaaaaaaa.json"
    path.write_text(json.dumps(bad))
    (tmp_path / "compute.json").write_text("{")
    data = points.load(tmp_path, "compute.json", fresh_compute)
    assert data["care"] is False and data["recovered"]["point"] == 1_700_000_000


# Windows package replacement


def test_unrelated_backups_are_kept_and_own_ones_removed(tmp_path):
    trial, live, _ = swap_files(tmp_path)
    mine = [live.with_name(f"Harbor.{n}.exe") for n in ("previous-mine", "failed")]
    for path in mine:
        path.write_bytes(b"owner copy")
    assert trial.begin()
    trial.commit()
    first = live.with_name(json.loads(trial.result.read_text())["previous"])
    assert first.read_bytes() == OLD
    # A second update removes the first retained build, never the owner's files.
    (trial.home / "updates" / "Harbor.exe").write_bytes(b"third build")
    sha = updates.checksum(trial.home / "updates" / "Harbor.exe")
    trial.request.write_text(
        json.dumps(dict(version="v9.0.1", sha256=sha, at=int(time.time())))
    )
    assert trial.begin()
    trial.commit()
    assert not first.exists()
    assert trial.undo_recent("Kept stopping") and live.read_bytes() == NEW
    assert all(path.read_bytes() == b"owner copy" for path in mine)
    assert len(list(live.parent.iterdir())) == 3


def cut(monkeypatch, name, after=0):
    """Simulate losing power at the given call, before or after it happens."""
    real = getattr(updates.os, name)

    def call(*args, **kw):
        if after:
            real(*args, **kw)
        raise KeyboardInterrupt

    monkeypatch.setattr(updates.os, name, call)


@pytest.mark.parametrize("name, after", [("link", 0), ("link", 1)])
def test_power_cut_before_the_swap_keeps_the_old_program(
    tmp_path, monkeypatch, name, after
):
    trial, live, _ = swap_files(tmp_path)
    with monkeypatch.context() as patch:
        cut(patch, name, after)
        with pytest.raises(KeyboardInterrupt):
            trial.begin()
    assert live.read_bytes() == OLD
    again = updates.Swap(trial.home, live)
    assert again.trial is None  # The old build must not be reported as installed.
    again.resume()
    assert not again.pending.exists() and not again.result.exists()
    assert [p.name for p in live.parent.iterdir()] == ["Harbor.exe"]


def test_partly_copied_build_is_removed(tmp_path, monkeypatch):
    trial, live, _ = swap_files(tmp_path)

    def copyfile(source, target):
        target.write_bytes(b"ne")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(updates.shutil, "copyfile", copyfile)
        with pytest.raises(KeyboardInterrupt):
            trial.begin()
    updates.Swap(trial.home, live).resume()
    assert [p.name for p in live.parent.iterdir()] == ["Harbor.exe"]


def test_program_is_present_at_every_moment_of_a_swap(tmp_path, monkeypatch):
    trial, live, _ = swap_files(tmp_path)
    seen = []
    real = updates.os.replace

    def replace(a, b):
        if str(b) == str(live):
            seen.append(live.exists())
        real(a, b)
        assert live.exists()

    monkeypatch.setattr(updates.os, "replace", replace)
    assert trial.begin() and trial.rollback("Did not start")
    assert seen == [True, True] and live.read_bytes() == OLD


def test_drive_without_hard_links_keeps_the_program_untouched(tmp_path, monkeypatch):
    """Moving Harbor.exe aside would leave a moment without any program."""
    trial, live, _ = swap_files(tmp_path)
    monkeypatch.setattr(updates.os, "link", Mock(side_effect=OSError))
    monkeypatch.setattr(updates.Path, "rename", Mock(side_effect=AssertionError))
    assert not trial.begin() and live.read_bytes() == OLD
    result = json.loads(trial.result.read_text())
    assert result["outcome"] == "Failed" and result["failed"] == []
    assert "Nothing was changed" in result["detail"]
    assert [p.name for p in live.parent.iterdir()] == ["Harbor.exe"]


def test_drive_without_hard_links_is_explained_before_downloading(
    tmp_path, monkeypatch
):
    config = dict(RESTART=Mock(), PROGRAM=str(tmp_path / "Harbor.exe"))
    queue = SimpleNamespace(state={})
    item = updates.Updater(tmp_path, queue, SimpleNamespace(config=config))
    assert item.support() == "" and list(tmp_path.iterdir()) == []
    item.drive = None
    monkeypatch.setattr(updates.os, "link", Mock(side_effect=OSError))
    assert "NTFS" in item.support()


def test_rollback_without_hard_links_keeps_both_programs(tmp_path, monkeypatch):
    trial, live, _ = swap_files(tmp_path)
    assert trial.begin()
    previous = live.with_name(trial.trial["previous"])
    monkeypatch.setattr(updates.os, "link", Mock(side_effect=OSError))
    assert not trial.rollback("Did not start")
    assert live.read_bytes() == NEW and previous.read_bytes() == OLD
    result = json.loads(trial.result.read_text())
    assert result["outcome"] == "Review required" and previous.name in result["detail"]


@pytest.mark.parametrize("left", [None, b"", b"half a program"])
def test_recovery_copies_survive_a_missing_or_partial_program(tmp_path, left):
    """Harbor 0.2.17 could be cut off here on drives without hard links."""
    trial, live, _ = swap_files(tmp_path)
    assert trial.begin()
    previous = live.with_name(trial.trial["previous"])
    live.unlink()
    if left is not None:
        live.write_bytes(left)
    updates.Swap(trial.home, live).resume()
    assert previous.read_bytes() == OLD


def test_a_started_recovery_copy_never_removes_itself(tmp_path):
    trial, live, _ = swap_files(tmp_path)
    assert trial.begin()
    previous = live.with_name(trial.trial["previous"])
    live.unlink()
    spare = updates.Swap(trial.home, previous)
    spare.resume()
    trial.request.write_text(
        json.dumps(dict(version="v9.0.0", sha256=SHA, at=int(time.time())))
    )
    assert not spare.begin()
    assert previous.read_bytes() == OLD


def test_power_cut_during_a_rollback_is_finished_at_the_next_start(
    tmp_path, monkeypatch
):
    trial, live, sha = swap_files(tmp_path)
    assert trial.begin()
    with monkeypatch.context() as patch:
        patch.setattr(updates, "conclude", Mock(side_effect=KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            trial.rollback("Did not start")
    updates.Swap(trial.home, live).resume()
    result = json.loads(trial.result.read_text())
    assert live.read_bytes() == OLD and result["outcome"] == "Rolled back"
    assert [f["sha256"] for f in result["failed"]] == [sha]


def test_temporary_file_problem_does_not_block_a_release(tmp_path, monkeypatch):
    trial, live, _ = swap_files(tmp_path)
    monkeypatch.setattr(updates.shutil, "copyfile", Mock(side_effect=OSError(28, "")))
    assert not trial.begin()
    result = json.loads(trial.result.read_text())
    assert result["outcome"] == "Failed" and result["failed"] == []


def test_launcher_survives_a_failing_update_step(tmp_path):
    broken = Mock()
    broken.begin.side_effect = OSError("disk")
    codes = iter([updates.RESTART, 0])
    assert watchdog.supervise(tmp_path, lambda *_: next(codes), updater=broken) == 0


def test_windows_shutdown_during_a_trial_is_not_a_bad_version(tmp_path):
    child = Mock()
    child.wait.return_value = 0x40010004
    assert watchdog.settle(child, tmp_path / "marker") == 0


# Downloads and requests


def test_interrupted_download_does_not_block_a_release(pilot, monkeypatch):
    item = pilot.updater
    monkeypatch.undo()
    monkeypatch.setattr(updates, "fetch", lambda url, out, *_: out.write_bytes(b"half"))
    with pytest.raises(OSError):
        updates.download(dict(version="v9.0.0", sha256=SHA, size=9), item.base / "u")


def test_dropped_connection_waits_before_retrying(pilot, monkeypatch):
    item, now = pilot.updater, time.time()
    opener = Mock()
    opener.open.side_effect = http.client.IncompleteRead(b"")
    monkeypatch.setattr(updates, "build_opener", lambda *_: opener)
    assert not item.check(now)
    assert item.state["retry"] > now


def test_slow_download_has_a_time_limit(tmp_path, monkeypatch):
    clock = iter(range(0, 10**6, 600))
    monkeypatch.setattr(updates.time, "monotonic", lambda: next(clock))
    response = Mock()
    response.read.return_value = b"x"
    opener = Mock()
    opener.open.return_value.__enter__ = lambda _: response
    opener.open.return_value.__exit__ = lambda *_: False
    monkeypatch.setattr(updates, "build_opener", lambda *_: opener)
    with pytest.raises(OSError):
        updates.fetch("https://github.com/x", tmp_path / "x", 10**9)


def test_damaged_or_future_update_settings_do_not_stop_checks(tmp_path):
    saved = dict(policy="automatic", retry="x", info=[], tries=3, pauseUntil=None)
    (tmp_path / "updates.json").write_text(json.dumps(saved))
    queue = SimpleNamespace(
        state={}, explain=Mock(), draining=0, updating=0, lock=Mock()
    )
    item = updates.Updater(tmp_path, queue, SimpleNamespace(config={}))
    item.start = Mock()
    item.step(1000, False)
    item.start.assert_called_once()
    item.state["retry"] = 1000 + 400 * 86400  # Written while the clock was wrong.
    item.step(1000, False)
    assert item.start.call_count == 2


def test_handover_without_a_result_is_not_repeated_forever(pilot):
    item = pilot.updater
    for _ in range(6):
        item.state["pauseUntil"] = 0
        item.release()
        item.step(time.time(), True)
        finish(item)
    assert pilot.app.config["RESTART"].call_count == 3
    assert "failed here before" in item.blocked(item.state["info"])


def test_withdrawn_update_is_not_a_failed_attempt(pilot):
    item = pilot.updater
    for _ in range(5):
        item.step(time.time(), True)
        finish(item)
        assert (item.base / "update-request.json").exists()
        item.policy("manual")
        assert pilot.q.updating == 0
        item.policy("automatic")
        item.state["retry"] = time.time() + 3600  # Skip the release check.
    assert not item.blocked(item.state["info"])


def test_withdrawn_linux_request_stops_before_the_installer(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    updates.apply_linux(home, tmp_path / "root")  # Nothing requested, no error.
    request = dict(version="v9.0.0", sha256=SHA, at=int(time.time()))
    path = home / "update-request.json"
    path.write_text(json.dumps(request))
    monkeypatch.setattr(updates, "latest", lambda name: request)

    def download(info, stage):
        source = stage / "harbor" / "deploy"
        source.mkdir(parents=True)
        (source / "install.sh").write_text("")
        with updates.tarfile.open(stage / "p.tar.gz", "w:gz") as bundle:
            bundle.add(stage / "harbor", "harbor")
        path.unlink()  # The owner pauses automation meanwhile.
        return stage / "p.tar.gz"

    monkeypatch.setattr(updates, "download", download)
    run = Mock()
    updates.apply_linux(home, tmp_path / "root", run, Mock())
    run.assert_not_called()


# Updates next to other work


def test_update_waits_for_backup_verification(pilot):
    item, other = pilot.updater, Slot(pilot.updater.base)
    assert other.acquire()
    item.step(time.time(), True)
    assert not item.busy() and "backup" in item.state["waiting"]
    with pytest.raises(updates.Rejected):
        item.install_now(SHA)
    other.release()
    item.step(time.time(), True)
    finish(item)
    pilot.app.config["RESTART"].assert_called_once()
    assert not other.acquire()  # Verification waits for the restart in turn.
    item.release()
    assert other.acquire()
    other.release()


def test_update_waits_for_a_running_app_operation(pilot, monkeypatch):
    engine = pilot.app.extensions["engine"]
    monkeypatch.setattr(updates, "PATIENCE", 0.05)
    with engine.lock:
        pilot.updater.step(time.time(), True)
        finish(pilot.updater)
    pilot.app.config["RESTART"].assert_not_called()
    assert "app" in pilot.updater.state["waiting"]


def test_no_job_or_app_change_starts_during_a_reservation(pilot, client):
    q, now = pilot.q, time.time()
    q.metrics = dict(HOST, at=now)
    job = q.enqueue("index")
    job.update(approved=True, state="Queued", background=False)
    q.updating = now + 600
    q.tick(now)
    assert job["state"] == "Waiting" and "update" in job["reason"]
    q.refresh_if_idle(now)
    assert "update" in q.index_status
    q.pool.place = Mock()
    job["eligible"] = ["worker"]
    q.pool.distribute(now)
    q.pool.place.assert_not_called()
    q.updating = 0
    q.tick(now + 60)
    assert job["state"] != "Waiting" or "update" not in job["reason"]


# Pause


def test_pause_closes_the_backup_window_at_once(client, monkeypatch):
    app = client.application
    q, pilot = app.extensions["compute"], app.extensions["autonomy"]
    window = pilot.base / "backup-window.json"
    window.write_text(json.dumps(dict(at=int(time.time()), ready=True, end=None)))
    request = pilot.base / "update-request.json"
    request.write_text("{}")
    client.post("/api/v1/autonomy", json=dict(action="pause", enabled=True))
    assert json.loads(window.read_text())["ready"] is False
    assert not request.exists()
    # Even a window written by a check that began before the pause is refused.
    window.write_text(json.dumps(dict(at=int(time.time()), ready=True, end=None)))
    monkeypatch.setattr(
        backup,
        "status",
        lambda _: dict(status="Verified", verified=1, restoreBytes=1, snapshot=SHA),
    )
    check = Mock()
    monkeypatch.setattr(backup, "verify_latest", check)
    assert backup.scheduled(pilot.base) == "Automation is paused"
    check.assert_not_called()
    assert q.state["paused"]


# Drills, prevention and readings


def test_failed_drill_start_waits_an_hour(client, monkeypatch):
    pilot = client.application.extensions["autonomy"]
    now = time.time()
    points.capture(pilot.base, "test", now)
    monkeypatch.setattr(points, "drill", Mock(side_effect=OSError("disk full")))
    assert pilot.drill_ready(now, True) and pilot.start_drill(now)
    pilot.thread.join(20)
    assert not pilot.drill_ready(now + 60, True)
    assert pilot.drill_ready(now + 3700, True)


def test_unexpected_drill_error_is_reported(tmp_path):
    library = Mock()
    library.check.side_effect = ZeroDivisionError
    engine = SimpleNamespace(root=tmp_path / "projects")
    engine.root.mkdir()
    report = points.drill(tmp_path, library, engine, 1000)
    assert report["result"] == "Failed"


def test_recovery_point_problem_does_not_stop_other_care(client, monkeypatch):
    app = client.application
    q, pilot = app.extensions["compute"], app.extensions["autonomy"]
    q.session -= 600
    monkeypatch.setattr(points, "capture", Mock(side_effect=OSError))
    pilot.updater.step = Mock()
    problems = {}
    pilot.before(time.time(), False, problems)
    pilot.updater.step.assert_called_once()
    assert "point" in problems


def test_withdrawn_app_approval_stops_a_refresh(client, monkeypatch):
    q = client.application.extensions["compute"]
    calls = Mock(return_value="")
    monkeypatch.setattr(prevention, "docker", calls)
    q.state["rules"]["app"] = dict(name="app")
    engine = Mock()

    def acquire(blocking):
        q.state["rules"].clear()  # The owner turned recovery off just before.
        return True

    engine.lock.acquire = acquire
    q.state["prevent"] = True
    monkeypatch.setattr(prevention, "refresh_blocker", lambda *_: "")
    leaks = {"app": dict(name="app", start=1, end=2)}
    prevention.refresh_service(q, engine, leaks, time.time(), True)
    calls.assert_not_called()


def test_failed_app_readings_do_not_stop_prevention(client, monkeypatch):
    app = client.application
    q, pilot = app.extensions["compute"], app.extensions["autonomy"]
    monkeypatch.setattr(autonomy, "docker", Mock(side_effect=NotFound))
    run = Mock()
    monkeypatch.setattr(prevention, "run", run)
    row = dict(id="a", name="a", state="running")
    inventory = dict(online=True, projects=[dict(containers=[row])])
    pilot.after(inventory, time.time(), False)
    run.assert_called_once()
    assert q.service_sample


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing")
def test_save_waits_for_a_program_reading_the_file(tmp_path):
    import threading

    from harbor.engine import write

    path = tmp_path / "x.json"
    write(path, 1)
    stream = path.open()
    threading.Timer(0.1, stream.close).start()
    write(path, 2)
    assert json.loads(path.read_text()) == 2
