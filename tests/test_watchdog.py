import json
from unittest.mock import Mock

import pytest

from harbor import watchdog


def simulate(home, exits):
    delays = []
    attempts = []

    def launch(attempt, marker):
        assert not marker.exists()
        attempts.append(attempt)
        rc, ready = exits[attempt]
        if ready:
            marker.touch()
        return rc

    result = watchdog.supervise(home, launch, delays.append)
    return result, attempts, delays


@pytest.mark.parametrize("exit_code,ready", [(0, True), (0, False), (1, False)])
def test_normal_exit_worker_and_startup_failure(tmp_path, exit_code, ready):
    result, attempts, delays = simulate(tmp_path, [(exit_code, ready)])
    assert result == exit_code
    assert attempts == [0] and not delays


def test_crash_budget_and_history(tmp_path):
    result, attempts, delays = simulate(tmp_path, [(1, True)] * 4)
    assert result != 0
    assert attempts == [0, 1, 2, 3]
    assert delays == [5, 15, 60]
    assert "limit" in watchdog.history(tmp_path)[0]["text"]


def test_restart_then_clean_exit(tmp_path):
    assert simulate(tmp_path, [(9, True), (0, True)]) == (0, [0, 1], [5])


def test_failed_recovery_stops(tmp_path):
    assert simulate(tmp_path, [(1, True), (1, False)]) == (1, [0, 1], [5])
    assert "failed" in watchdog.history(tmp_path)[0]["text"]


@pytest.mark.parametrize("config", ['{"care": false}', "{", "[]", '{"care": "yes"}'])
def test_no_restart_when_disabled_or_invalid(tmp_path, config):
    (tmp_path / "compute.json").write_text(config)
    assert simulate(tmp_path, [(1, True)]) == (1, [0], [])


def test_disable_during_backoff(tmp_path):
    def launch(attempt, marker):
        assert attempt == 0
        marker.touch()
        return 1

    def disable(delay):
        (tmp_path / "compute.json").write_text(json.dumps(dict(care=False)))

    assert watchdog.supervise(tmp_path, launch, disable) == 1


def test_probe_rejects_wrong_endpoint(monkeypatch):
    conn = Mock()
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = b'{"setup":false}'
    monkeypatch.setattr(watchdog.http.client, "HTTPConnection", lambda *a, **kw: conn)
    assert not watchdog.healthy(8787)
    conn.getresponse.return_value.read.return_value = b'{"setup":false,"signed":false}'
    assert watchdog.healthy(8787)
    conn.close.assert_called()


def test_freeze_requires_both_signals_and_continuous_samples():
    check = watchdog.FreezeCheck()
    for now in range(0, 120, 10):
        assert not check.frozen(now, False, now)
    assert not check.frozen(120, True, 110)
    for now in range(130, 210, 10):
        assert not check.frozen(now, False, 110)
    assert not check.frozen(800, False, 110)  # sleep or scheduling gap
    for now in range(810, 890, 10):
        assert not check.frozen(now, False, 110)
    assert check.frozen(890, False, 110)
    assert not check.frozen(900, False, 900)


@pytest.mark.parametrize("allow", [False, True])
def test_watchdog_owns_only_armed_child(tmp_path, monkeypatch, allow):
    marker = tmp_path / "0"
    marker.write_text("9876")
    (tmp_path / "compute.json").write_text(json.dumps(dict(care=allow)))
    child = Mock()
    child.poll.return_value = None
    child.wait.side_effect = [watchdog.subprocess.TimeoutExpired("child", 10)] * 10 + [
        1
    ]
    monkeypatch.setattr(watchdog, "healthy", lambda port: False)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(watchdog.time, "monotonic", lambda: next(clock))
    watchdog.monitor(tmp_path, child, marker, 0)
    assert child.kill.call_count == int(allow)
