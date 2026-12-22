import time
from datetime import date, timedelta

import pytest

from harbor import energy
from tests.test_compute import HOST
from tests.test_server import client as client

NOW = time.mktime((2030, 3, 15, 12, 0, 0, 0, 0, -1))


def row(ago, load=0, samples=288, **stats):
    day = date.fromtimestamp(NOW) - timedelta(days=ago)
    return dict(
        date=day.isoformat(),
        stats=dict(load=load, cpu=load, samples=samples, **stats),
        counts={},
    )


def test_estimate_uses_observed_hours_only():
    p = dict(energy.DEFAULTS, idle=10, busy=50, price=0.5)
    result = energy.period([row(0, samples=144), row(1), row(9)], p, NOW, 7)
    assert result["hours"] == 36 and result["wh"] == 360
    assert result["cost"] == 0.18 and result["measured"] is None
    empty = energy.period([row(0, samples=5)], p, NOW, 1)
    assert empty["wh"] is None and empty["cost"] is None
    p["price"] = None
    assert energy.period([row(0)], p, NOW, 1)["cost"] is None


def test_measured_energy_stays_separate():
    p = dict(energy.DEFAULTS, idle=10, busy=10)
    result = energy.period([row(0, watts=20, wattSlots=24), row(1)], p, NOW, 7)
    assert result["wh"] == 480
    assert result["measured"] == dict(wh=40, hours=2.0, watts=20.0)


def test_app_cost_needs_a_baseline():
    p = dict(energy.DEFAULTS, idle=10, busy=50, price=1)
    items = [
        dict(name="music", learned=True, meanCpu=100),
        dict(name="new", learned=False),
    ]
    assert energy.by_app(items, p, 4) == [dict(name="music", wh=7200, cost=7.2)]
    assert energy.by_app(items, p, None) == []


def test_cheap_hours_wrap_midnight():
    state = dict(power=dict(energy.DEFAULTS, cheapStart=22, cheapEnd=6))

    def at(hour):
        return time.mktime((2030, 3, 15, hour, 30, 0, 0, 0, -1))

    assert not energy.waits(state, at(23)) and not energy.waits(state, at(5))
    assert energy.waits(state, at(6)) and energy.waits(state, at(12))
    assert not energy.waits(dict(state, profile="performance"), at(12))
    assert not energy.waits({}, at(12))


@pytest.mark.parametrize(
    "bad",
    [
        dict(profile="turbo"),
        dict(idle=10),
        dict(idle=50, busy=10),
        dict(idle=True, busy=20),
        dict(price=-1),
        dict(price="1"),
        dict(currency="dollars"),
        dict(cheapStart=24),
    ],
)
def test_invalid_settings_are_refused(client, bad):
    data = dict(action="energy", profile="balanced")
    assert client.post("/api/v1/autonomy", json={**data, **bad}).status_code == 400
    q = client.application.extensions["compute"]
    assert "power" not in q.state


def test_profile_only_lowers_the_thread_count(client):
    q = client.application.extensions["compute"]
    q.metrics = dict(HOST, cores=8, at=time.time())
    usual = q.threads()
    assert usual >= 1
    saved = dict(
        action="energy", profile="saver", idle=8, busy=30, price=6, currency="₹"
    )
    assert client.post("/api/v1/autonomy", json=saved).status_code == 200
    assert q.threads() == 1
    client.post("/api/v1/autonomy", json=dict(action="profile", value="performance"))
    assert q.threads() == usual
    view = client.get("/api/v1/autonomy").json["energy"]
    assert view["configured"] and view["settings"]["currency"] == "₹"
    assert view["periods"][0]["wh"] is None  # No readings yet, so no number.
