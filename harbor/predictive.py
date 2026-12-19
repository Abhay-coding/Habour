"""Local hourly patterns from Harbor's rolling five-minute host readings."""

import time
from collections import defaultdict

RESOURCES = ("cpu", "ram", "gpu")


def idle(m, prefs):
    return (
        not any(m.get(k) for k in ("busy", "battery", "playing", "focus", "working"))
        and (m.get("temp") or 0) < prefs["temperature"]
        and m["cpu"] < min(35, prefs["cpu"])
        and m["ram"] < min(80, prefs["ram"])
        and (m.get("gpu") or 0) < min(35, prefs["gpu"])
    )


def patterns(history, prefs, now):
    buckets = defaultdict(lambda: defaultdict(dict))
    for m in history:
        if 0 <= now - m["at"] < 14 * 86400:
            local = time.localtime(m["at"])
            # A restart can produce extra readings in the same five-minute slot.
            buckets[local.tm_hour][local[:3]][local.tm_min // 5] = m
    quiet, pressure = set(), {}
    for hour, dates in buckets.items():
        days = [slots.values() for slots in dates.values() if len(slots) >= 6]
        if len(days) < 2:
            continue
        # Require agreement across days so a single long spike can't dominate.
        minimum = max(2, (2 * len(days) + 2) // 3)
        if (
            sum(sum(idle(m, prefs) for m in day) >= 0.75 * len(day) for day in days)
            >= minimum
        ):
            quiet.add(hour)
        for key in RESOURCES:
            if (
                sum(
                    sum((m.get(key) or 0) >= prefs[key] for m in day) >= 0.5 * len(day)
                    for day in days
                )
                >= minimum
            ):
                pressure.setdefault(hour, []).append(key.upper())
    return quiet, pressure


def outlook(history, prefs, now):
    quiet, pressure = patterns(history, prefs, now)
    local = time.localtime(now)
    start = int(now) - local.tm_min * 60 - local.tm_sec
    window = risk = None
    for offset in range(25):
        at = start + offset * 3600
        hour = time.localtime(at).tm_hour
        a, b = prefs["quietStart"], prefs["quietEnd"]
        if window is None and hour in quiet and (hour - a) % 24 >= (b - a) % 24:
            window = max(now, at)
        if offset and risk is None and hour in pressure:
            risk = {"at": at, "resources": ", ".join(pressure[hour])}
    return window, risk
