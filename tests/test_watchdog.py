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
