"""Local hourly patterns from Harbor's rolling five-minute host readings."""

import time
from collections import defaultdict
from statistics import median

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


DAY = 86400
ERRORS = ("reads", "writes", "media", "reallocated")


def valid(value):
    return type(value) is int and 0 <= value < 2**63


def counters(report, prior):
    # Compare only identified drives. Device slots can be reused after replacement.
    result = {}
    for disk in report["disks"].values():
        if (
            not isinstance(disk, dict)
            or not isinstance(disk.get("id"), str)
            or not disk["id"]
        ):
            continue
        uid = disk["id"]
        old = prior.get(uid, {})
        row = {k: disk[k] for k in ERRORS if valid(disk.get(k))}
        if not row:
            if old:
                result[uid] = old
            continue
        if any(k in old and row[k] > old[k] for k in row):
            row["rise"] = report["at"]
        elif "rise" in old:
            row["rise"] = old["rise"]
        result[uid] = row
    return result


def trend(text, warning=False):
    return {"text": text, "warning": warning}


def drive_trend(report, saved, now):
    risks, wear = [], []
    observed = False
    for name, disk in report.get("disks", {}).items():
        if not isinstance(disk, dict):
            continue
        uid = disk.get("id")
        rise = saved.get(uid, {}).get("rise") if isinstance(uid, str) else None
        reasons = []
        if rise is not None and 0 <= now - rise < 7 * DAY:
            reasons.append("error count increased")
        if valid(disk.get("pending")) and disk["pending"]:
            reasons.append("pending sectors")
        if valid(disk.get("wear")) and disk["wear"] <= 255:
            wear.append(disk["wear"])
            if disk["wear"] >= 90:
                reasons.append(f"{disk['wear']}% wear")
        observed |= any(valid(disk.get(k)) for k in (*ERRORS, "pending"))
        if reasons:
            risks.append(f"{name} · {', '.join(reasons)}")
    if risks:
        return trend("; ".join(risks) + ". Check drives and verify backups.", True)
    if wear:
        return trend(f"Highest reported wear · {max(wear)}%")
    return trend(
        "Monitoring reported counters" if observed else "Drive counters unavailable"
    )


def battery_trend(history, now):
    days = defaultdict(list)
    design = cycles = last = None
    for m in history:
        b = m.get("batteryHealth")
        if not b or not 0 <= now - m["at"] < 14 * DAY:
            continue
        if design != b["design"] or (
            cycles and b.get("cycles") and b["cycles"] < cycles
        ):
            days.clear()
        design, cycles, last = b["design"], b.get("cycles"), m["at"]
        days[int(last // DAY)].append(b["health"])
    if last is None or now - last > DAY:
        return trend("Battery capacity unavailable")
    daily = [median(values) for values in days.values()]
    span = max(days) - min(days)
    if len(days) < 6 or span < 7:
        return trend(
            f"{round(daily[-1])}% of design capacity · learning over at least a week"
        )
    start, end = round(median(daily[:3])), round(median(daily[-3:]))
    return trend(
        f"Battery capacity · {start}% to {end}% of design over {span} days",
        start - end >= 5,
    )
