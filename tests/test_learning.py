import json
import time

import pytest

from harbor import learning, maintenance, predictive
from harbor.scheduler import DAY, DEFAULTS
from tests.test_compute import HOST
from tests.test_predictive import history, hour_start, store
from tests.test_server import client as client


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setattr(time, "localtime", time.gmtime)


MONDAY = 1704715200


def readings(at, **values):
    return [{**HOST, "at": at + i * 300, **values} for i in range(12)]


def check(model, at, expected, samples, reserved=True):
    assert learning.record(model, at, expected, DEFAULTS, reserved)
    assert not learning.record(model, at, [], DEFAULTS, False)
    assert not learning.settle(model, samples, at + 3599)
    assert learning.settle(model, samples, at + 3600)
    assert not learning.settle(model, samples, at + 3601)


def test_changed_week_and_relearning():
    model = {}
    for offset in range(2):
        at = MONDAY + offset * DAY
        check(model, at, ["Playback"], readings(at))
    now = MONDAY + 2 * DAY - 600
    rows = history(MONDAY + 2 * DAY, playing=True)
    assert predictive.schedule(rows, DEFAULTS, now)[2]
    assert predictive.schedule(rows, DEFAULTS, now, model)[2] is None
    stats = learning.summary(model, now)
    assert stats["muted"] == 1 and stats["unused"] == 2
    for offset in (2, 3):
        at = MONDAY + offset * DAY
        check(model, at, [], readings(at, playing=True), False)
    now = MONDAY + 4 * DAY - 600
    assert predictive.schedule([], DEFAULTS, now, model)[2]["name"] == "Playback"
    assert learning.summary(model, now)["surprises"] == 2
    assert learning.summary(model, now + 15 * DAY)["accuracy"] is None


def test_holiday_missing_data_and_background_load():
    model = {}
    check(model, MONDAY, ["CPU"], readings(MONDAY, working=True, cpu=99))
    check(model, MONDAY + DAY, ["Playback"], readings(MONDAY + DAY)[:4])
    check(model, MONDAY + 2 * DAY, ["GPU"], readings(MONDAY + 2 * DAY))
    stats = learning.summary(model, MONDAY + 3 * DAY)
    assert stats["accuracy"] is None
    assert not stats["surprises"] and not stats["unused"] and stats["skipped"] == 1


def test_missing_slots_that_could_change_outcome():
    model = {}
    at = MONDAY
    rows = readings(at)[:10]
    rows[0]["playing"] = True
    check(model, at, ["Playback"], rows)
    assert learning.summary(model, at + 3600)["misses"] == 0


def test_forecast_is_saved_before_use_and_reset_keeps_history(client):
    q = client.application.extensions["compute"]
    target = hour_start() + 3600
    store(q, history(target, playing=True))
    q.last = target - 1200
    maintenance.alerts(q, q.last)
    data = json.loads(q.file.read_text())
    assert data["learning"]["pending"][0]["expected"] == ["Playback"]
    store(q, readings(target, playing=True))
    maintenance.alerts(q, target + 3600)
    assert learning.summary(q.state["learning"], target + 3600)["hits"] == 1
    assert (
        client.post_json("compute", op="reset-learning", confirm=1).status_code == 400
    )
    assert (
        client.post_json("compute", op="reset-learning", confirm=True).status_code
        == 200
    )
    assert not q.reserve_until and q.history()
    assert "pending" not in q.state["learning"]
    assert q.view()["routines"]["feedback"]["accuracy"] is None
    assert q.view()["predictive"]["routine"] is None


def test_thresholds_locked_and_distinct_patterns_scored():
    model = {}
    prefs = dict(DEFAULTS)
    learning.record(model, MONDAY, ["CPU", "Playback"], prefs, True)
    prefs["cpu"] = 99
    learning.settle(model, readings(MONDAY, cpu=90, focus=True), MONDAY + 3600)
    stats = learning.summary(model, MONDAY + 3600)
    assert stats["accuracy"] == 50 and stats["surprises"] == 1
    assert not stats["unused"]
