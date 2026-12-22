"""Local hourly patterns from Harbor's rolling five-minute host readings."""

import time
from collections import defaultdict
from statistics import median

from harbor import learning

RESOURCES = ("cpu", "ram", "gpu")


def idle(m, prefs):
    return (
        not any(m.get(k) for k in ("busy", "battery", "playing", "focus", "working"))
        and (m.get("temp") or 0) < prefs["temperature"]
        and m["cpu"] < min(35, prefs["cpu"])
        and m["ram"] < min(80, prefs["ram"])
        and (m.get("gpu") or 0) < min(35, prefs["gpu"])
    )


def hourly_profile(dates, weekend, prefs):
    # Fall back to the combined history until a day type has enough coverage.
    comparable = [day for key, day in dates if (key[3] >= 5) == weekend]
    separate = len(comparable) >= 2
    days = (comparable if separate else [day for _, day in dates])[-5:]
    if len(days) < 2:
        return False, [], None

    minimum = max(2, (2 * len(days) + 2) // 3)
    quiet = (
        sum(sum(idle(m, prefs) for m in day) >= 0.75 * len(day) for day in days)
        >= minimum
    )
    pressure = []
    for key in RESOURCES:
        if (
            sum(
                sum(
                    not m.get("working") and (m.get(key) or 0) >= prefs[key]
                    for m in day
                )
                >= 0.5 * len(day)
                for day in days
            )
            >= minimum
        ):
            pressure.append(key.upper())
    for label, keys in (
        ("Playback", ("playing",)),
        ("Focused work", ("focus", "busy")),
    ):
        hits = sum(sum(any(m.get(k) for k in keys) for m in day) >= 3 for day in days)
        if hits >= minimum:
            return (
                False,
                pressure,
                {
                    "name": label,
                    "matches": hits,
                    "days": len(days),
                    "group": ("weekend" if weekend else "weekday")
                    if separate
                    else "all",
                },
            )
    return quiet, pressure, None


def schedule(history, prefs, now, model=None, capture=None):
    return schedule_windows(history, prefs, now, model, capture)[:3]


def schedule_windows(history, prefs, now, model=None, capture=None, known=None, paused=None):
    """Combine two recent weeks with longer weekly habits, when there are any."""
    model, known = model or {}, known or {}
    changes = learning.adjustments(model, now)
    buckets = defaultdict(lambda: defaultdict(dict))
    for m in history:
        if 0 <= now - m["at"] < 14 * DAY and not learning.skipped(
            model, m["at"], paused
        ):
            local = time.localtime(m["at"])
            date = (*local[:3], local.tm_wday)
            buckets[local.tm_hour][date][local.tm_min // 5] = m
    start = max(
        0, learning.hour_start(now)
    )  # Windows cannot convert pre-epoch timestamps.
    window = risk = routine = end = None
    for offset in range(25):
        at = start + offset * 3600
        target = time.localtime(at)
        hour = target.tm_hour
        dates = [
            (date, slots.values())
            for date, slots in sorted(buckets[hour].items())
            if len(slots) >= 6
        ]
        quiet, pressure, activity = hourly_profile(dates, target.tm_wday >= 5, prefs)
        habit = known.get((target.tm_wday, hour))
        if habit and not activity:
            activity = {
                "name": habit["name"],
                "matches": habit["matches"],
                "days": habit["days"],
                "group": time.strftime("%A", target),
            }
        slot = learning.group(at)
        for name in learning.SIGNALS:
            mode = changes.get((slot, name))
            if mode == "muted":
                if activity and activity["name"] == name:
                    activity = None
                if name in pressure:
                    pressure.remove(name)
            elif mode == "learned":
                if name.lower() in RESOURCES:
                    if name not in pressure:
                        pressure.append(name)
                elif not activity:
                    activity = {
                        "name": name,
                        "matches": 2,
                        "days": 2,
                        "group": slot.split("-")[0],
                    }
        if activity or pressure:
            quiet = False
        if capture is not None and offset == 1:
            capture.update(
                at=at, expected=pressure + ([activity["name"]] if activity else [])
            )
        a, b = prefs["quietStart"], prefs["quietEnd"]
        available = quiet and (hour - a) % 24 >= (b - a) % 24
        if window is None and available:
            window = max(now, at)
        elif window is not None and end is None and not available:
            end = at
        if offset and risk is None and pressure:
            risk = {"at": at, "resources": ", ".join(pressure)}
        if activity and routine is None:
            routine = {"at": at, **activity}
    return window, risk, routine, end


def outlook(history, prefs, now):
    return schedule(history, prefs, now)[:2]


def daily_reports(history, now):
    # Summarize observed samples only. Never interpolate across downtime.
    days = defaultdict(list)
    for m in history:
        if 0 <= now - m["at"] < 8 * DAY:
            days[time.strftime("%Y-%m-%d", time.localtime(m["at"]))].append(m)
    result = []
    for date in sorted(days, reverse=True)[:7]:
        rows = days[date]
        result.append(
            {
                "date": date,
                "samples": len(rows),
                "cpu": round(sum(m["cpu"] for m in rows) / len(rows)),
                "ram": max(m["ram"] for m in rows),
                "temp": max(
                    (m["temp"] for m in rows if m.get("temp") is not None), default=None
                ),
                "tracked": sum("limited" in m and "held" in m for m in rows),
                "limits": sum(bool(m.get("limited")) for m in rows),
                "holds": sum(bool(m.get("held")) for m in rows),
            }
        )
    return result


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
