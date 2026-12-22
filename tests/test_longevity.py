import time
from datetime import date, timedelta

from harbor import longevity

NOW = time.mktime((2030, 6, 15, 12, 0, 0, 0, 0, -1))
GB = 1024**3
QUIET = dict(text="No increase in errors", warning=False)


def rows(count, build):
    today = date.fromtimestamp(NOW)
    return [
        dict(
            date=(today - timedelta(days=age)).isoformat(), stats=build(age), counts={}
        )
        for age in reversed(range(count))
    ]


def test_cooling_compares_idle_temperatures():
    assert longevity.cooling([], NOW, 85)["status"] == longevity.UNKNOWN
    steady = rows(60, lambda age: dict(idleTemp=48))
    assert longevity.cooling(steady, NOW, 85)["status"] == longevity.OK
    warmer = rows(60, lambda age: dict(idleTemp=58 if age < 10 else 48))
    found = longevity.cooling(warmer, NOW, 85)
    assert found["status"] == longevity.WATCH and "58°C" in found["text"]
    assert "warmer room" in found["advice"]  # Never claims a broken fan.
    # A short history cannot show a decline.
    young = rows(12, lambda age: dict(idleTemp=58 if age < 7 else 48))
    assert longevity.cooling(young, NOW, 85)["status"] == longevity.OK


def test_sustained_heat():
    def build(hot):
        return rows(7, lambda age: dict(tempSlots=288, hot=hot))

    assert longevity.heat([], NOW)["status"] == longevity.UNKNOWN
    assert longevity.heat(build(0), NOW)["status"] == longevity.OK
    assert longevity.heat(build(3), NOW)["status"] == longevity.WATCH
    assert longevity.heat(build(24), NOW)["status"] == longevity.ACT


def test_storage_forecast_gives_a_range():
    def build(age):
        return dict(capacity=100 * GB, taken=(80 - age + age % 2) * GB)

    assert longevity.storage(rows(5, build), NOW)["status"] == longevity.UNKNOWN
    found = longevity.storage(rows(40, build), NOW)
    assert found["status"] == longevity.WATCH
    assert "Full in about 20 days" in found["text"] and "between" in found["text"]
    steady = rows(40, lambda age: dict(capacity=100 * GB, taken=50 * GB))
    assert longevity.storage(steady, NOW)["status"] == longevity.OK
    # One large copy is not a trend.
    jump = rows(
        40, lambda age: dict(capacity=100 * GB, taken=(70 if age < 3 else 50) * GB)
    )
    assert longevity.storage(jump, NOW)["status"] == longevity.OK


def test_drive_wear_and_missing_counters():
    slow = rows(100, lambda age: dict(wear=60 - age // 5))
    found = longevity.drive(slow, QUIET, NOW)
    assert found["status"] == longevity.WATCH and "60%" in found["text"]
    failing = longevity.drive([], dict(text="New errors", warning=True), NOW)
    assert failing["status"] == longevity.ACT
    hidden = dict(text="Drive counters unavailable", warning=False)
    assert longevity.drive([], hidden, NOW)["status"] == longevity.UNKNOWN


def test_battery_advice_never_claims_to_change_the_limit():
    full = rows(
        60, lambda age: dict(health=80 - (60 - age) / 20, full=280, chargeSlots=288)
    )
    found = longevity.battery(full, [], NOW, 80)
    assert "a month" in found["text"] and "one set to 80%" in found["advice"]
    assert "Harbor never changes it" in found["advice"]
    assert longevity.battery([], [], NOW)["status"] == longevity.UNKNOWN


def test_stress_names_reasons():
    assert longevity.stress([], NOW)["status"] == longevity.UNKNOWN
    busy = rows(14, lambda age: dict(samples=288, hot=20, high=100, away=0))
    assert "processor above 80% for 35%" in longevity.stress(busy, NOW)["text"]


def test_charge_limit_is_only_read(tmp_path, monkeypatch):
    battery = tmp_path / "BAT0"
    battery.mkdir()
    file = battery / "charge_control_end_threshold"
    file.write_text("80\n")
    monkeypatch.setattr(longevity.sys, "platform", "linux")
    assert longevity.charge_limit(tmp_path) == 80
    file.write_text("unknown")
    assert longevity.charge_limit(tmp_path) is None
    monkeypatch.setattr(longevity.sys, "platform", "win32")
    file.write_text("80")
    assert longevity.charge_limit(tmp_path) is None


def test_overview_puts_urgent_items_first():
    found = longevity.overview(
        rows(7, lambda age: dict(tempSlots=288, hot=24)), [], dict(disk=QUIET), NOW, 85
    )
    assert found[0]["key"] == "heat" and found[-1]["status"] == longevity.UNKNOWN
