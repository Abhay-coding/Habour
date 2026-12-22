import time
from datetime import date, timedelta

import pytest

from harbor import habits, learning, predictive
from harbor.scheduler import DAY, DEFAULTS
from tests.test_server import client as client

START = date(2030, 1, 7)  # A Monday.


def noon(day):
    return time.mktime((*day.timetuple()[:3], 12, 0, 0, 0, 0, -1))


def hour(day, number, **values):
    row = dict(n=12, play=0, work=0, load=0, idle=12, cpu=5, ram=40, temp=50)
    return {**row, "date": day.isoformat(), "hour": number, **values}


def days(count, build):
    return [
        row
        for offset in range(count)
        for row in build(START + timedelta(days=offset), offset)
    ]


def test_weekly_pattern_needs_repeated_dates():
    def build(day, _):
        playing = day.weekday() == 4  # Friday evenings.
        return [hour(day, 20, play=12 * playing)]

    rows = days(42, build)
    now = noon(START + timedelta(days=42))
    found = habits.patterns(rows, now)
    assert set(found) == {(4, 20)}
    assert found[4, 20]["matches"] == 6 and found[4, 20]["confidence"] == "High"
    text = habits.describe(found)[0]
    assert text["text"] == "Playback · Fri 20:00–21:00"
    assert "6 of 6" in text["basis"]
    # Two evenings are a coincidence, not a habit.
    early = [r for r in rows if r["date"] < (START + timedelta(days=14)).isoformat()]
    assert not habits.patterns(early, noon(START + timedelta(days=14)))


def test_old_habits_fade_and_a_stopped_one_is_dropped():
    def build(day, offset):
        return [hour(day, 20, play=12 * (offset < 35))]

    rows = days(49, build)
    assert not habits.patterns(rows, noon(START + timedelta(days=49)))
    changed = habits.changes(
        [
            row
            for offset in range(56)
            for n in range(24)
            for row in [
                hour(
                    START + timedelta(days=offset),
                    n,
                    play=12 * (n in (20, 21) and offset >= 42),
                )
            ]
        ],
        noon(START + timedelta(days=55)),
    )
    assert any("rose from 0.0 to 2.0" in text for text in changed)
    assert any("now common at 20:00–22:00" in text for text in changed)


def test_partial_hours_teach_nothing():
    rows = days(42, lambda day, _: [hour(day, 20, n=4, play=4)])
    assert not habits.patterns(rows, noon(START + timedelta(days=42)))


def test_seasons_need_three_observed_months():
    def build(day, _):
        warm = day.month == 4
        return [hour(day, n, temp=62 if warm else 50) for n in range(24)]

    rows = days(110, build)
    assert not habits.seasons(rows[: 24 * 50], noon(START + timedelta(days=50)))
    text = habits.seasons(rows, noon(START + timedelta(days=109)))
    assert text == [
        "Typical temperature was 62°C in 2030-04. Earlier months were usually 50°C."
    ]


def readings(start, hours, **values):
    row = dict(cpu=5, ram=40, gpu=0, temp=50, playing=False, busy=False)
    return [{**row, "at": int(start + i * 300), **values} for i in range(hours * 12)]


def this_hour():
    return int(time.mktime((*time.localtime()[:4], 0, 0, 0, 0, -1)))


def test_pause_and_reset_stop_learning(client):
    q = client.application.extensions["compute"]
    now = this_hour()
    history = readings(now - 10 * 3600, 10, playing=True)
    learning.pause(q.state, True, now - 5 * 3600)
    habits.roll(q, history, now)
    assert len(habits.load(q)) == 5  # Only hours before the pause.
    learning.pause(q.state, False, now)
    habits.roll(q, history, now)
    assert len(habits.load(q)) == 5  # The gap stays excluded after resuming.

    def post(**data):
        return client.post("/api/v1/autonomy", json=data)

    assert post(action="reset-learning").status_code == 400
    assert post(action="learning", enabled=False).status_code == 200
    assert q.state["learningPaused"]
    assert post(action="learning", enabled=True).status_code == 200
    assert not q.state["learningPaused"]
    assert post(action="reset-learning", confirm=True).status_code == 200
    assert not habits.load(q)
    # Readings from before the reset cannot come back.
    habits.roll(q, history, now)
    assert not habits.load(q)


def test_rolling_twice_or_with_fewer_readings_keeps_the_fuller_hour(client):
    q = client.application.extensions["compute"]
    now = this_hour()
    history = readings(now - 3 * 3600, 3)
    habits.roll(q, history, now)
    first = habits.load(q)
    habits.roll(q, history[7:], now)
    assert habits.load(q) == first and len(first) == 3


def test_habit_fills_a_gap_in_the_two_week_model():
    now = noon(START + timedelta(days=1))
    known = {
        (time.localtime(now + 3600).tm_wday, 13): dict(
            name="Playback", matches=5, days=6
        )
    }
    result = predictive.schedule_windows([], DEFAULTS, now, known=known)
    assert result[2] and result[2]["name"] == "Playback"
    assert predictive.schedule_windows([], DEFAULTS, now)[2] is None


@pytest.mark.parametrize("gap", [0, DAY])
def test_skip_ranges(gap):
    model = dict(skip=[[100, 200]], reset=50)
    assert learning.skipped(model, 150) and learning.skipped(model, 40)
    assert not learning.skipped(model, 250 + gap)
    assert learning.skipped(model, 250 + gap, paused=200)
