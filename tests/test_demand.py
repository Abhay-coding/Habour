from datetime import datetime, timedelta

import pytest

from harbor import autonomy, demand, maintenance, points
from tests.test_compute import HOST
from tests.test_server import client as client


@pytest.fixture
def routine(client):
    q = client.application.extensions["compute"]
    q.state["prefs"].update(autoIndex=True, quietStart=0, quietEnd=0)
    # Local Friday, with two full weeks of weekday and weekend readings.
    start = datetime(2026, 2, 20, 18, 15)
    now = start.timestamp() - 120
    q.metrics = dict(HOST, at=now)
    history = []
    for i in range(13, 0, -1):
        day = start - timedelta(days=i)
        for offset in (-300, 0, 300):
            history.append(dict(
                HOST, at=day.timestamp() + offset, focus=False, busy=False,
                working=False, playing=day.weekday() < 5 and offset >= 0,
            ))
    return q, history, now


@pytest.mark.parametrize("field,signal", [
    ("playing", "Playback"), ("busy", "Focused work"),
    ("cpu", "CPU demand"), ("ram", "Memory demand"),
])
def test_short_routine_uses_distinct_comparable_days(routine, field, signal):
    q, history, now = routine
    for row in history:
        if row["playing"]:
            row["playing"] = False
            row[field] = 95 if field in ("cpu", "ram") else True
    demand.update(q, history * 2, now)
    row = demand.current(q, now)
    assert row["signal"] == signal and row["days"] == row["hits"] == 9
    assert row["start"] == now + 120 and row["end"] == now + 420
    assert not demand.current(q, now - 1)
    q.metrics["at"] = now + 420
    assert not demand.current(q, now + 420)


@pytest.mark.parametrize("why", ["sparse", "misses", "working", "reset", "skipped", "offline", "steady"])
def test_weak_or_contaminated_evidence_does_not_reserve(routine, why):
    q, history, now = routine
    model = q.state.setdefault("learning", {})
    if why == "sparse":
        history = history[-6:] * 10
    elif why == "misses":
        for row in history[-6:]:
            row["playing"] = False
    elif why == "working":
        for row in history:
            row.update(cpu=95 if row["playing"] else 10, playing=False, working=True)
    elif why == "reset":
        model["reset"] = now - 86400
    elif why == "skipped":
        model["skip"] = [[0, now]]
    elif why == "offline":
        for row in history:
            row["offline"] = True
    elif why == "steady":
        for row in history:
            row["playing"] = True
    demand.update(q, history, now)
    assert q.demand is None


@pytest.mark.parametrize("control", ["care", "predictive", "pause", "learning", "reset", "stale", "hour"])
def test_existing_controls_win(routine, control):
    q, history, now = routine
    demand.update(q, history, now)
    assert demand.current(q, now)
    if control in ("care", "predictive"):
        autonomy.switch(q, control, False)
    elif control == "pause":
        autonomy.pause(q, True)
    elif control == "learning":
        q.state["learningPaused"] = now
    elif control == "reset":
        autonomy.forget(q)
    elif control == "hour":
        q.reserve_until = now + 3600
    else:
        q.metrics["at"] -= 21
    assert not demand.defer(q, now)


@pytest.mark.parametrize("override", ["resume", "prioritize", "expiry"])
def test_scheduler_protects_only_flexible_work(routine, override, monkeypatch):
    q, history, now = routine
    job = q.enqueue("index")
    q.plan_at = now
    q.idle_at = q.window_end = None
    demand.update(q, history, now)
    calls = []
    monkeypatch.setattr(q, "explain", lambda *args, **kw: calls.append(args))
    q.tick(now)
    q.tick(now + 1)
    assert job["reason"] == "Making room for playback"
    assert q.demand["applied"] and len(calls) == 1
    if override == "expiry":
        now = q.demand["end"]
        q.metrics["at"] = q.plan_at = now
    else:
        q.control(job["id"], override)
    q.tick(now)
    assert job["state"] == "Ready"


def test_three_of_four_dates_qualify_but_three_of_five_do_not(routine):
    q, history, now = routine
    rows = [row for row in history if datetime.fromtimestamp(row["at"]).weekday() < 5][-15:]
    for row in rows[:6]:
        row["playing"] = False
    demand.update(q, rows, now)
    assert q.demand is None
    demand.update(q, rows[3:], now)
    assert (q.demand["hits"], q.demand["days"]) == (3, 4)


def test_adjacent_peak_cannot_extend_a_delay(routine):
    q, history, now = routine
    demand.update(q, history, now)
    assert demand.defer(q, now)
    for offset in (600, 1800):
        shifted = [dict(row, at=row["at"] + offset) for row in history]
        q.metrics["at"] = now + offset
        demand.update(q, shifted, now + offset)
        assert bool(demand.current(q, now + offset)) == (offset == 1800)


def test_running_conversion_is_not_interrupted(routine, monkeypatch):
    q, history, now = routine
    q.state["prefs"]["autoMedia"] = True
    job = q.enqueue("video")
    job["state"] = "Running"
    q.child, q.process = object(), job["id"]
    monkeypatch.setattr(q, "stop_child", lambda: pytest.fail("conversion interrupted"))
    monkeypatch.setattr(q, "media", lambda job: None)
    demand.update(q, history, now)
    try:
        q.tick(now)
        assert not q.demand["applied"]
    finally:
        q.child = q.process = None


def test_monitor_plans_without_changing_hourly_reservations(routine, monkeypatch):
    q, history, now = routine
    monkeypatch.setattr(q, "history", lambda: history)
    maintenance.alerts(q, now)
    assert q.reserve_until == 0
    assert demand.current(q, now)["signal"] == "Playback"


def watch(q, start, *, playing=False, gap=False):
    q.playing = start + 120 if playing else 0
    for t in range(int(start), int(start) + 301, 15):
        if gap and start + 30 < t < start + 120:
            continue
        q.observe(dict(HOST, at=t), t)


def test_miss_shortens_lead_then_match_clears_it(routine):
    q, history, now = routine
    demand.update(q, history, now)
    assert demand.defer(q, now)
    start = q.demand["start"]
    watch(q, start)
    assert demand.feedback(q, start + 300)["misses"] == 1
    assert points.entries_complete("compute.json", q.state)
    later = now + 3 * 86400  # Following Monday.
    q.metrics["at"] = later
    demand.update(q, history, later)
    assert not demand.defer(q, later)
    q.metrics["at"] += 60
    assert demand.defer(q, later + 60)
    watch(q, q.demand["start"], playing=True)
    assert demand.feedback(q, later + 500)["misses"] == 0
    autonomy.forget(q)
    assert not demand.feedback(q, later + 500)


def test_two_misses_pause_only_matching_routine(routine):
    q, history, now = routine
    for offset in (0, 3):
        at = now + offset * 86400
        q.metrics["at"] = at
        demand.update(q, history, at)
        q.metrics["at"] += 60
        assert demand.defer(q, at + 60)
        watch(q, q.demand["start"])
    model = q.state["learning"]
    last = model["shortResults"][-1]
    assert last["misses"] == 2
    assert demand.prior(model, "Memory demand", last["at"] + 86400) is None
    assert demand.prior(model, "Playback", last["at"] + 86400 + 300) is None
    assert demand.prior(model, "Playback", last["at"] + 5 * 86400) is None
    both = [dict(row, busy=row["playing"]) for row in history]
    alternative = demand.forecast(both, model, q.state["prefs"], now + 4 * 86400)
    assert alternative["signal"] == "Focused work"
    for offset in (4, 10):
        at = now + offset * 86400
        q.metrics["at"] = at
        shifted = [dict(row, at=row["at"] + (7 * 86400 if offset == 10 else 0)) for row in history]
        demand.update(q, shifted, at)
        assert bool(q.demand) == (offset == 10)


@pytest.mark.parametrize("mode", ["gap", "unused", "late", "interrupted", "own_load"])
def test_uncertain_delays_are_not_misses(routine, mode):
    q, history, now = routine
    demand.update(q, history, now)
    start = q.demand["start"]
    if mode == "own_load":
        q.demand["signal"] = "CPU demand"
        q.jobs.append({"state": "Running"})
    if mode != "unused":
        at = start + 15 if mode == "late" else now
        q.metrics["at"] = at
        assert demand.defer(q, at)
    if mode == "interrupted":
        autonomy.switch(q, "predictive", False)
    watch(q, start, gap=mode == "gap")
    assert not demand.feedback(q, start + 300)


def test_invalid_feedback_cannot_be_restored(routine):
    q, history, now = routine
    q.state.setdefault("learning", {})["shortResults"] = [
        dict(at=int(now), signal="Playback", misses=3)
    ]
    assert not points.entries_complete("compute.json", q.state)
