"""Long-term usage patterns, learned on this server. Old days fade out slowly."""

import time
from collections import defaultdict
from datetime import date, timedelta
from statistics import mean, median

from harbor import learning, predictive

DAY = 86400
KEEP = 400
FULL = 10  # Five-minute readings needed before an hour counts as observed.
HALF_LIFE = 21  # Days until an observation carries half its weight.
LOOKBACK = 70
ACTIVITIES = (("Playback", "play"), ("Focused work", "work"))
FIELDS = ("n", "play", "work", "load", "idle", "cpu", "ram", "temp")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def tables(db):
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS habits(date TEXT, hour INTEGER, n INTEGER,"
            " play INTEGER, work INTEGER, load INTEGER, idle INTEGER, cpu REAL,"
            " ram REAL, temp REAL, PRIMARY KEY(date, hour))"
        )


def fold(rows, prefs):
    """Reduce one hour of readings to counts. Harbor's own jobs are not usage."""
    own = [m for m in rows if not m.get("working")]
    temps = [m["temp"] for m in rows if m.get("temp") is not None]
    return dict(
        n=len(rows),
        play=sum(bool(m.get("playing")) for m in rows),
        work=sum(bool(m.get("focus") or m.get("busy")) for m in rows),
        load=sum(m["cpu"] >= prefs["cpu"] or m["ram"] >= prefs["ram"] for m in own),
        idle=sum(predictive.idle(m, prefs) for m in rows),
        cpu=round(median(m["cpu"] for m in own), 1) if own else None,
        ram=round(median(m["ram"] for m in rows), 1),
        temp=round(median(temps), 1) if temps else None,
    )


def roll(q, history, now):
    """Save finished hours. Safe to repeat, and a partial copy never replaces a fuller one."""
    model, paused = q.state.get("learning", {}), q.state.get("learningPaused")
    hours = defaultdict(dict)
    current = time.localtime(now)[:4]
    with q.lock:
        saved = {
            (d, h): n for d, h, n in q.db.execute("SELECT date,hour,n FROM habits")
        }
    recent = date.fromtimestamp(max(0, now - 2 * DAY)).isoformat() if saved else ""
    for m in history:
        if m["at"] > now or learning.skipped(model, m["at"], paused):
            continue
        local = time.localtime(m["at"])
        day = f"{local.tm_year:04}-{local.tm_mon:02}-{local.tm_mday:02}"
        if local[:4] != current and day >= recent:
            hours[day, local.tm_hour][local.tm_min // 5] = m
    rows = []
    for key, slots in hours.items():
        row = fold(list(slots.values()), q.state["prefs"])
        if row["n"] > saved.get(key, 0):
            rows.append((*key, *(row[f] for f in FIELDS)))
    oldest = (date.fromtimestamp(now) - timedelta(days=KEEP)).isoformat()
    with q.lock, q.db:
        q.db.executemany(
            f"INSERT OR REPLACE INTO habits VALUES ({','.join('?' * 10)})", rows
        )
        q.db.execute("DELETE FROM habits WHERE date < ?", (oldest,))


def load(q):
    with q.lock:
        return [
            dict(zip(("date", "hour", *FIELDS), row))
            for row in q.db.execute("SELECT * FROM habits ORDER BY date,hour")
        ]


def observed(rows, now, days):
    """Return well-observed hours from the period, with their age in days."""
    today = date.fromtimestamp(now)
    found = []
    for row in rows:
        age = (today - date.fromisoformat(row["date"])).days
        if 0 <= age < days and row["n"] >= FULL:
            found.append((age, row))
    return found


def patterns(rows, now):
    """Find activities that return on the same weekday and hour.

    One matching evening proves little, so three dates are needed and every rate is
    pulled towards "no" by one imaginary miss.
    """
    slots = defaultdict(list)
    for age, row in observed(rows, now, LOOKBACK):
        slots[date.fromisoformat(row["date"]).weekday(), row["hour"]].append((age, row))
    found = {}
    for slot, items in slots.items():
        if len(items) < 3:
            continue
        weights = [0.5 ** (age / HALF_LIFE) for age, _ in items]
        for name, field in ACTIVITIES:
            hits = [row[field] >= 3 for _, row in items]
            rate = sum(w for w, hit in zip(weights, hits) if hit) / (sum(weights) + 1)
            # Ignore a habit that already stopped twice in a row.
            newest = sorted(zip((a for a, _ in items), hits))[:2]
            if sum(hits) < 3 or rate < 0.55 or not any(hit for _, hit in newest):
                continue
            found[slot] = dict(
                name=name,
                matches=sum(hits),
                days=len(hits),
                rate=round(rate, 2),
                confidence=confidence(sum(hits), len(hits)),
            )
            break
    return found


def confidence(matches, days):
    share = matches / days if days else 0
    if days >= 6 and share >= 0.8:
        return "High"
    return "Medium" if days >= 4 and share >= 0.7 else "Low"


def spans(hours):
    """Join neighbouring hours into readable ranges."""
    result = []
    for hour in sorted(hours):
        if result and hour == result[-1][1]:
            result[-1][1] = hour + 1
        else:
            result.append([hour, hour + 1])
    return ", ".join(f"{a:02}:00–{b % 24:02}:00" for a, b in result)


def describe(known):
    """Summarize weekly patterns, grouping weekdays with the same hours."""
    days = defaultdict(lambda: defaultdict(list))
    for (weekday, hour), item in known.items():
        days[item["name"]][weekday].append((hour, item))
    result = []
    for name, weekdays in days.items():
        groups = defaultdict(list)
        for weekday, items in sorted(weekdays.items()):
            groups[spans(h for h, _ in items)].append((weekday, items))
        for hours, members in groups.items():
            items = [i for _, rows in members for _, i in rows]
            weakest = min(items, key=lambda i: (i["matches"] / i["days"], i["days"]))
            result.append(
                dict(
                    text=f"{name} · {', '.join(WEEKDAYS[d] for d, _ in members)} {hours}",
                    confidence=weakest["confidence"],
                    basis=f"Seen on {weakest['matches']} of {weakest['days']} matching days",
                )
            )
    return result


def by_day(items, field):
    """Active hours for each day with enough coverage to compare."""
    days = defaultdict(list)
    for _, row in items:
        days[row["date"]].append(row[field] >= 3)
    return [sum(hits) for hits in days.values() if len(hits) >= 18]


def changes(rows, now):
    """Compare two recent weeks with the eight weeks before them."""
    items = observed(rows, now, LOOKBACK)
    recent = [i for i in items if i[0] < 14]
    earlier = [i for i in items if i[0] >= 14]
    result = []
    for name, field in ACTIVITIES:
        a, b = by_day(earlier, field), by_day(recent, field)
        if len(a) < 14 or len(b) < 7:
            continue
        before, after = mean(a), mean(b)
        if abs(after - before) >= 1 and max(before, after) >= 1.5 * min(before, after):
            result.append(
                f"{name} {'rose' if after > before else 'fell'} from "
                f"{before:.1f} to {after:.1f} hours a day in the last two weeks."
            )
        started = []
        for hour in range(24):
            old = [r[field] >= 3 for _, r in earlier if r["hour"] == hour]
            new = [r[field] >= 3 for _, r in recent if r["hour"] == hour]
            if len(old) >= 14 and len(new) >= 7:
                if mean(new) >= 0.6 and mean(old) <= 0.2:
                    started.append(hour)
        if started:
            result.append(f"{name} is now common at {spans(started)}.")
    return result


def months(rows, now):
    """Compare calendar months that were observed for at least half their days."""
    groups = defaultdict(list)
    for age, row in observed(rows, now, KEEP):
        groups[row["date"][:7]].append(row)
    result = []
    for month, items in sorted(groups.items()):
        days = len({r["date"] for r in items})
        if days < 15:
            continue
        temps = [r["temp"] for r in items if r["temp"] is not None]
        loads = [r["cpu"] for r in items if r["cpu"] is not None]
        active = sum(r["play"] >= 3 or r["work"] >= 3 for r in items)
        result.append(
            dict(
                month=month,
                days=days,
                cpu=round(median(loads)) if loads else None,
                ram=round(median(r["ram"] for r in items)),
                temp=round(median(temps)) if temps else None,
                active=round(24 * active / len(items), 1),
            )
        )
    return result


def seasons(rows, now):
    """Describe slow changes. Say nothing until three months can be compared."""
    data = months(rows, now)
    if len(data) < 3:
        return []
    latest, result = data[-1], []
    earlier = data[:-1]
    for key, label, unit, step in (
        ("ram", "Typical memory use", "%", 10),
        ("temp", "Typical temperature", "°C", 6),
        ("active", "Active use", " hours a day", 1.5),
    ):
        values = [m[key] for m in earlier if m[key] is not None]
        if latest[key] is None or len(values) < 2:
            continue
        usual = median(values)
        if abs(latest[key] - usual) >= step:
            result.append(
                f"{label} was {latest[key]:g}{unit} in {latest['month']}. "
                f"Earlier months were usually {usual:g}{unit}."
            )
    # The same third of the month must stand out in each month.
    parts = defaultdict(lambda: defaultdict(list))
    for _, row in observed(rows, now, KEEP):
        third = min(2, (int(row["date"][8:]) - 1) // 10)
        parts[row["date"][:7]][third].append(row["play"] >= 3 or row["work"] >= 3)
    for third, label in enumerate(("first", "middle", "last")):
        full = [p for p in parts.values() if all(len(p[t]) >= 120 for t in range(3))]
        if len(full) >= 3 and all(
            mean(p[third]) >= 0.08
            and mean(p[third]) >= 1.5 * max(mean(p[t]) for t in range(3) if t != third)
            for p in full
        ):
            result.append(
                f"The {label} ten days of each month are usually the busiest."
            )
    return result


def quiet_hours(rows, now):
    """Hours that were idle on most recent days."""
    slots = defaultdict(list)
    for _, row in observed(rows, now, 28):
        slots[row["hour"]].append(row["idle"] >= 0.75 * row["n"])
    return [h for h, v in slots.items() if len(v) >= 7 and mean(v) >= 0.75]


def summary(q, now, rows=None):
    rows = load(q) if rows is None else rows
    known = patterns(rows, now)
    idle = quiet_hours(rows, now)
    days = len({r["date"] for _, r in observed(rows, now, KEEP)})
    return dict(
        paused=q.state.get("learningPaused"),
        days=days,
        patterns=describe(known),
        idle=spans(idle) if idle else "",
        changes=changes(rows, now),
        seasons=seasons(rows, now),
        months=months(rows, now)[-12:],
    )
