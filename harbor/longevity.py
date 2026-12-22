"""Slow hardware changes on an old laptop. Observations only, never new settings."""

import sys
from datetime import date
from pathlib import Path
from statistics import median

from harbor import predictive

OK, WATCH, ACT, UNKNOWN = "Good", "Watch", "Act soon", "Not enough data"


def item(key, name, status, text, confidence="", advice=""):
    return dict(
        key=key,
        name=name,
        status=status,
        text=text,
        confidence=confidence,
        advice=advice,
    )


def series(rows, now, key, days=120):
    """Return (age in days, value) pairs, oldest first."""
    today = date.fromtimestamp(now)
    found = []
    for row in rows:
        value = (row["stats"] or {}).get(key)
        age = (today - date.fromisoformat(row["date"])).days
        if value is not None and 0 <= age < days:
            found.append((age, value))
    return found


def slope(points):
    """Median change per day between all pairs, with the middle half as a range."""
    changes = sorted(
        (b - a) / (x - y)
        for i, (x, a) in enumerate(points)
        for y, b in points[i + 1 :]
        if x != y
    )
    if not changes:
        return None
    n = len(changes)
    return changes[n // 4], median(changes), changes[(3 * n) // 4]


def cooling(rows, now, limit):
    idle = series(rows, now, "idleTemp")
    recent = [v for age, v in idle if age < 7]
    earlier = [v for age, v in idle if age >= 30]
    if len(recent) < 3:
        return item(
            "cooling", "Cooling", UNKNOWN, "No regular idle temperature readings yet."
        )
    level = median(recent)
    if len(earlier) >= 10 and level - median(earlier) >= 8:
        return item(
            "cooling",
            "Cooling",
            WATCH,
            f"Idle temperature is {round(level)}°C. A month or more ago it was {round(median(earlier))}°C.",
            "Medium" if len(earlier) >= 30 else "Low",
            "Dust or a tired fan is possible, and so is a warmer room. Clean the vents and check the fan.",
        )
    if level >= max(65, limit - 15):
        return item(
            "cooling",
            "Cooling",
            WATCH,
            f"The laptop is {round(level)}°C while idle, which is high.",
            "Medium",
            "Raise it from soft surfaces and clean the vents.",
        )
    return item(
        "cooling",
        "Cooling",
        OK,
        f"Idle temperature is {round(level)}°C"
        + (
            " and steady."
            if len(earlier) >= 10
            else ". Trends need a month of readings."
        ),
        "Medium" if len(earlier) >= 10 else "Low",
    )


def heat(rows, now):
    seen = [(a, s) for a, s in series(rows, now, "tempSlots", 7) if s >= 12]
    if len(seen) < 3:
        return item(
            "heat", "Heat", UNKNOWN, "Not enough temperature readings this week."
        )
    hot = sum(v for _, v in series(rows, now, "hot", 7)) / 12
    if hot >= 1:
        return item(
            "heat",
            "Heat",
            ACT if hot >= 7 else WATCH,
            f"At or above your temperature limit for {hot:.1f} hours this week.",
            "High",
            "Improve airflow. Harbor already pauses its own work above the limit.",
        )
    return item(
        "heat", "Heat", OK, "Stayed below your temperature limit this week.", "High"
    )


def battery(rows, history, now, limit=None):
    trend = predictive.battery_trend(history, now)
    health = series(rows, now, "health", 400)
    text, status, sure, advice = trend["text"] + ".", OK, "Low", ""
    if not health:
        status = UNKNOWN
    if len(health) >= 30 and health[0][0] - health[-1][0] >= 30:
        change = slope(health[-120:])
        lost = -30 * change[1]
        sure = "Medium"
        if lost >= 0.5:
            text += f" It loses about {lost:.1f}% a month."
    if trend["warning"] or health and health[-1][1] < 50:
        status, sure = WATCH, "Medium"
        advice = "Plan a battery replacement. Stop using it if it swells or gets hot."
    full = series(rows, now, "full", 30)
    known = series(rows, now, "chargeSlots", 30)
    total = sum(v for _, v in known)
    if total >= 14 * 144 and sum(v for _, v in full) / total >= 0.9:
        text += " It stays fully charged almost all the time."
        advice = advice or (
            "A charge limit near 80% usually slows wear. "
            + (f"This laptop reports one set to {limit}%. " if limit else "")
            + "Look for it in the maker's settings. Harbor never changes it."
        )
    return item("battery", "Battery", status, text, sure if health else "", advice)


def storage(rows, now):
    found = [
        (r["date"], r["stats"]["taken"], r["stats"]["capacity"])
        for r in rows
        if r["stats"] and r["stats"].get("capacity")
    ]
    if not found:
        return item("space", "Storage space", UNKNOWN, "No daily storage readings yet.")
    capacity = found[-1][2]
    today = date.fromtimestamp(now)
    points = [
        ((today - date.fromisoformat(d)).days, taken)
        for d, taken, size in found
        if size == capacity
    ]
    points = [p for p in points if 0 <= p[0] < 90]
    if len(points) < 14:
        return item(
            "space",
            "Storage space",
            UNKNOWN,
            f"Learning growth. {len(points)} of 14 days so far.",
        )
    free = capacity - points[-1][1]
    low, usual, high = slope(points)
    if usual <= 1024**2:
        return item("space", "Storage space", OK, "Use is steady or falling.", "Medium")
    days = free / usual
    soonest = free / high
    latest = free / low if low > 1024**2 else None
    sure = "High" if latest and latest <= 2 * soonest else "Medium"
    text = f"Full in about {round(days)} days at the usual pace"
    known = latest and round(soonest) != round(latest)
    text += f", between {round(soonest)} and {round(latest)}." if known else "."
    if days > 365:
        return item(
            "space",
            "Storage space",
            OK,
            "More than a year left at the usual pace.",
            sure,
        )
    return item(
        "space",
        "Storage space",
        ACT if days <= 14 else WATCH if days <= 60 else OK,
        text,
        sure,
        "Review large files and old app backups." if days <= 60 else "",
    )


def drive(rows, trend, now):
    wear = series(rows, now, "wear", 400)
    if trend["warning"]:
        return item(
            "drive",
            "Drive",
            ACT,
            trend["text"],
            "High",
            "Verify an independent backup now and plan a replacement.",
        )
    if len(wear) >= 30 and wear[0][0] - wear[-1][0] >= 60:
        pace = slope(wear[-120:])[1]
        if pace > 0:
            days = (90 - wear[-1][1]) / pace
            return item(
                "drive",
                "Drive",
                WATCH if days < 365 else OK,
                f"{wear[-1][1]}% of rated wear used. About {round(days / 30)} months until 90%.",
                "Medium",
            )
    if "unavailable" in trend["text"]:
        return item(
            "drive", "Drive", UNKNOWN, "This drive does not share its counters."
        )
    return item("drive", "Drive", OK, trend["text"] + ".", "Low")


def stress(rows, now):
    """Name the reasons for wear instead of inventing a precise number."""
    seen = sum(v for _, v in series(rows, now, "samples", 14))
    if seen < 7 * 144:
        return item("stress", "Workload stress", UNKNOWN, "Needs a week of readings.")
    share = {
        k: sum(v for _, v in series(rows, now, k, 14)) / seen
        for k in ("hot", "high", "away")
    }
    reasons = []
    if share["hot"] >= 0.03:
        reasons.append(f"hot {share['hot']:.0%} of the time")
    if share["high"] >= 0.2:
        reasons.append(f"processor above 80% for {share['high']:.0%} of the time")
    if share["away"] >= 0.2:
        reasons.append(f"on battery {share['away']:.0%} of the time")
    if not reasons:
        return item(
            "stress",
            "Workload stress",
            OK,
            "Mostly light work in the last two weeks.",
            "Medium",
        )
    return item(
        "stress",
        "Workload stress",
        WATCH,
        "Last two weeks: " + ", ".join(reasons) + ".",
        "Medium",
        "Move heavy jobs to another computer or choose Energy Saver.",
    )


def charge_limit(root=Path("/sys/class/power_supply")):
    """Read a charging limit the laptop offers. Harbor never writes it."""
    if sys.platform != "linux":
        return None
    for path in sorted(root.glob("BAT*/charge_control_end_threshold")):
        try:
            value = int(path.read_text())
        except (OSError, ValueError):
            continue
        if 0 < value <= 100:
            return value
    return None


def warmer(rows, now):
    """Quiet signal for the scheduler: work gently while cooling looks worse."""
    return cooling(rows, now, 1000)["status"] == WATCH


def overview(rows, history, trends, now, limit):
    items = [
        cooling(rows, now, limit),
        heat(rows, now),
        battery(rows, history, now, charge_limit()),
        storage(rows, now),
        drive(rows, trends["disk"], now),
        stress(rows, now),
    ]
    order = {ACT: 0, WATCH: 1, OK: 2, UNKNOWN: 3}
    return sorted(items, key=lambda i: order[i["status"]])
