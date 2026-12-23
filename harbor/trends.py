"""Long-term reliability from local readings. Nothing leaves this server."""

import json
import time
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

DAY = 86400
EXPECTED = 288  # Five-minute readings in one day.
KEEP = 400
MB = 1024**2
CONDITIONS = {
    "memory": "memory was nearly full",
    "temperature": "the server was hot",
    "storage": "storage was low or missing",
    "cpu": "the processor was busy",
}


def tables(db):
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS daily(date TEXT PRIMARY KEY, stats TEXT, counts TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS services(at INTEGER, id TEXT, name TEXT, mem INTEGER, cpu REAL, PRIMARY KEY(at, id))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, at INTEGER, area TEXT, title TEXT, why TEXT, result TEXT)"
        )
        # Added in v0.2.18. Older versions name their columns and keep working.
        present = {row[1] for row in db.execute("PRAGMA table_info(journal)")}
        for column in ("action", "outcome"):
            if column not in present:
                db.execute(f"ALTER TABLE journal ADD COLUMN {column} TEXT")


def key(at):
    return date.fromtimestamp(at).isoformat()


def middle(rows, name):
    values = [m[name] for m in rows if m.get(name) is not None]
    return round(median(values), 1) if values else None


def summarize(rows, limit=85):
    temps = [m["temp"] for m in rows if m.get("temp") is not None]
    slots = list({m["at"] // 300: m for m in rows}.values())
    calm = [m["temp"] for m in slots if m.get("temp") is not None and m["cpu"] < 15]
    charge = [m for m in slots if m.get("charge") is not None]
    drawn = [m["watts"] for m in slots if m.get("watts")]
    sizes = [m for m in slots if m.get("capacity")]
    health = [m["batteryHealth"]["health"] for m in slots if m.get("batteryHealth")]
    return dict(
        # Averages describe energy better than the median used for typical load.
        load=round(sum(m["cpu"] for m in slots) / len(slots), 1),
        idleTemp=round(median(calm), 1) if len(calm) >= 12 else None,
        tempSlots=sum(m.get("temp") is not None for m in slots),
        hot=sum((m.get("temp") or 0) >= limit for m in slots),
        high=sum(m["cpu"] >= 80 for m in slots),
        away=sum(bool(m.get("battery")) for m in slots),
        chargeSlots=len(charge),
        full=sum(not m.get("battery") and m["charge"] >= 95 for m in charge),
        health=round(median(health), 1) if health else None,
        watts=round(sum(drawn) / len(drawn), 1) if drawn else None,
        wattSlots=len(drawn),
        taken=sizes[-1]["taken"] if sizes else None,
        capacity=sizes[-1]["capacity"] if sizes else None,
        # Slots make a clock change or a repeated reading count once.
        samples=len({m["at"] // 300 for m in rows}),
        first=min(m["at"] for m in rows),
        cpu=middle([m for m in rows if not m.get("working")], "cpu"),
        ram=middle(rows, "ram"),
        temp=max(temps, default=None),
        rss=middle(rows, "rss"),
        commit=middle(rows, "commit"),
    )


def roll(q, history, now, today=None):
    """Fold readings and counters into daily rows. Safe to repeat."""
    limit = q.state["prefs"]["temperature"]
    groups = defaultdict(list)
    for m in history:
        if m["at"] <= now:
            groups[key(m["at"])].append(m)
    with q.lock:
        saved = {
            row[0]: (row[1], row[2])
            for row in q.db.execute("SELECT date,stats,counts FROM daily")
        }
        counts = q.state.get("careDays", {})
        with q.db:
            for day in groups.keys() | counts.keys():
                stats, tally = saved.get(day, ("null", "{}"))
                if day in groups:
                    fresh = summarize(groups[day], limit)
                    # The oldest day loses readings as they expire. Keep its best row.
                    old = json.loads(stats)
                    if not old or fresh["samples"] >= old["samples"]:
                        # Values measured once a day are kept until the next one.
                        kept = {k: (old or {}).get(k) for k in ("wear", "copies")}
                        extra = today if today and day == key(now) else {}
                        stats = json.dumps({**kept, **fresh, **extra})
                if day in counts:
                    tally = json.dumps(counts[day])
                if (stats, tally) != saved.get(day):
                    q.db.execute(
                        "INSERT OR REPLACE INTO daily VALUES (?,?,?)",
                        (day, stats, tally),
                    )
            oldest = (date.fromtimestamp(now) - timedelta(days=KEEP)).isoformat()
            q.db.execute("DELETE FROM daily WHERE date < ?", (oldest,))


def daily(q):
    with q.lock:
        return [
            dict(date=row[0], stats=json.loads(row[1]), counts=json.loads(row[2]))
            for row in q.db.execute("SELECT * FROM daily ORDER BY date")
        ]


def rising(points):
    """Require a day of steady growth. A single busy evening is not a leak."""
    if len(points) < 96 or points[-1][0] - points[0][0] < DAY:
        return None
    part = len(points) // 4
    levels = [median(v for _, v in points[i * part : (i + 1) * part]) for i in range(4)]
    if (
        any(b <= a for a, b in zip(levels, levels[1:]))
        or levels[-1] < levels[0] * 1.5
        or levels[-1] - levels[0] < 100 * MB
    ):
        return None
    return dict(start=int(levels[0]), end=int(levels[-1]))


def own_leak(history, now):
    recent = [m for m in history if 0 <= now - m["at"] < 3 * DAY and m.get("rss")]
    if not recent:
        return None
    session = recent[-1].get("session")
    return rising([(m["at"], m["rss"]) for m in recent if m.get("session") == session])


def service_leaks(q, now):
    with q.lock:
        rows = q.db.execute(
            "SELECT id,name,at,mem FROM services WHERE at > ? ORDER BY at",
            (now - 3 * DAY,),
        ).fetchall()
    series = defaultdict(list)
    names = {}
    for target, name, at, mem in rows:
        series[target].append((at, mem))
        names[target] = name
    return {
        target: dict(found, name=names[target], since=points[0][0])
        for target, points in series.items()
        if now - points[-1][0] < 1800 and (found := rising(points))
    }


def unusual(history, now):
    """Compare the last hour with the same hour on earlier days."""
    current = [m for m in history if 0 <= now - m["at"] < 3600 and not m.get("working")]
    if len(current) < 10:
        return []
    hour = time.localtime(now).tm_hour
    days = defaultdict(list)
    for m in history:
        if now - m["at"] >= 12 * 3600 and not m.get("working"):
            local = time.localtime(m["at"])
            if (local.tm_hour - hour) % 24 in (0, 23):
                days[local[:3]].append(m)
    result = []
    for name, label in (("cpu", "Processor"), ("ram", "Memory")):
        usual = [middle(rows, name) for rows in days.values() if len(rows) >= 6]
        if len(usual) < 5:
            continue
        base = median(usual)
        spread = median(abs(v - base) for v in usual)
        level = middle(current, name)
        if level - base >= max(20, 4 * spread):
            result.append(
                f"{label} use is {round(level)}%. Around this time it is usually {round(base)}%."
            )
    return result


def slower(history, now):
    """Detect a lasting rise in the time needed to save one reading."""
    recent, earlier = [], []
    for m in history:
        if m.get("commit") is not None and 0 <= now - m["at"] < 14 * DAY:
            (recent if now - m["at"] < 2 * DAY else earlier).append(m["commit"])
    if len(recent) < 144 or len(earlier) < 576:
        return None
    before, after = median(earlier), median(recent)
    if after >= 100 and after >= before * 3:
        return dict(before=round(before), after=round(after))
    return None


def conditions(q, now):
    """Name the host pressure present in the fifteen minutes before a failure."""
    prefs = q.state["prefs"]
    rows = [m for m in q.history()[-4:] if 0 <= now - m["at"] <= 900]
    if q.metrics and 0 <= now - q.metrics.get("at", 0) <= 60:
        rows.append(q.metrics)
    return sorted({name for m in rows for name in pressure(m, prefs)})


def pressure(m, prefs):
    if m.get("offline"):
        return {"storage"}
    if m.get("unreadable"):
        return set()
    found = set()
    if m["ram"] >= min(90, prefs["ram"]):
        found.add("memory")
    if (m.get("temp") or 0) >= prefs["temperature"] - 5:
        found.add("temperature")
    if m["cpu"] >= prefs["cpu"]:
        found.add("cpu")
    if m.get("capacity") and m["capacity"] - m["taken"] < 1024**3:
        found.add("storage")
    return found


def failing(container):
    status = container.get("status", "")
    if container.get("state") == "running":
        return "unhealthy" in status
    if container.get("state") == "restarting":
        return True
    # Exits caused by a stop request look like 0, 130, 137 or 143.
    return (
        container.get("state") == "exited"
        and status.startswith("Exited (")
        and not status.startswith(
            ("Exited (0)", "Exited (130)", "Exited (137)", "Exited (143)")
        )
    )


def observe_services(q, inventory, now):
    """Record each move from working to failing once, with its context."""
    failures = []
    with q.lock:
        known = q.state.setdefault("serviceHealth", {})
        current = {}
        for project in inventory["projects"]:
            for c in project["containers"]:
                bad = failing(c)
                current[c["id"]] = bad
                if bad and known.get(c["id"]) is False:
                    failures.append((c["id"], c["name"]))
        if failures:
            context = conditions(q, now)
            log = q.state.setdefault("failures", [])
            log.extend(
                {"at": int(now), "name": name, "conditions": context, "target": target}
                for target, name in failures
            )
            q.state["failures"] = [f for f in log if now - f["at"] < 90 * DAY][-300:]
        # An unreachable Docker engine reveals nothing about its services.
        if inventory["online"] and current != known:
            q.state["serviceHealth"] = current
            q.save()
    return [name for _, name in failures]


def links(failures, history, prefs):
    """Associate repeated failures with a host condition that is otherwise rare."""
    exposure = defaultdict(int)
    for m in history:
        for name in pressure(m, prefs):
            exposure[name] += 1
    groups = defaultdict(list)
    for f in failures:
        groups[f["name"]].append(f)
    result = []
    for service, rows in sorted(groups.items()):
        if len(rows) < 3:
            continue
        for name in CONDITIONS:
            hits = sum(name in f["conditions"] for f in rows)
            usual = exposure[name] / len(history) if history else 0
            if hits >= 3 and hits / len(rows) >= max(0.6, 2 * usual):
                result.append(
                    dict(
                        service=service,
                        condition=name,
                        hits=hits,
                        total=len(rows),
                        text=f"{service} failed {hits} of {len(rows)} times while {CONDITIONS[name]}.",
                    )
                )
    return result


def unstable(failures, now):
    """Compare the last week with the three weeks before it."""
    recent, earlier = defaultdict(int), defaultdict(int)
    for f in failures:
        age = now - f["at"]
        if 0 <= age < 7 * DAY:
            recent[f["name"]] += 1
        elif age < 28 * DAY:
            earlier[f["name"]] += 1
    return {
        name: dict(week=count, usual=round(earlier[name] / 3, 1))
        for name, count in recent.items()
        if count >= 3 and count > 2 * earlier[name] / 3
    }


def total(rows, name):
    return sum(row["counts"].get(name, 0) for row in rows)


def report(rows, now, days):
    """Summarize a period. Days before the first reading are never counted as downtime."""
    today = date.fromtimestamp(now)
    oldest = (today - timedelta(days=days - 1)).isoformat()
    chosen = [r for r in rows if oldest <= r["date"] <= today.isoformat()]
    seen = [r for r in rows if r["stats"]]
    online = None
    if seen and chosen:
        first = seen[0]
        expected = 0
        for offset in range(days):
            day = today - timedelta(days=offset)
            if day.isoformat() < first["date"]:
                break
            start = time.mktime((*day.timetuple()[:3], 0, 0, 0, 0, 0, -1))
            if day.isoformat() == first["date"]:
                start = max(start, first["stats"]["first"])
            following = day + timedelta(days=1)
            end = min(now, time.mktime((*following.timetuple()[:3], 0, 0, 0, 0, 0, -1)))
            expected += max(0, (end - start) / 300)
        got = sum(r["stats"]["samples"] for r in chosen if r["stats"])
        # A young server has too few slots for a meaningful percentage.
        if expected >= 12:
            online = min(100, round(100 * got / expected, 1))
    recovered = total(chosen, "recovered")
    return dict(
        days=days,
        recorded=sum(bool(r["stats"]) for r in chosen),
        online=online,
        crashes=total(chosen, "crashes"),
        interruptions=total(chosen, "interruptions"),
        failures=total(chosen, "failures"),
        recovered=recovered,
        recoveryMinutes=round(total(chosen, "seconds") / recovered / 60, 1)
        if recovered
        else None,
        manual=total(chosen, "manual"),
        auto=total(chosen, "auto"),
        prevented=total(chosen, "prevented"),
        savedWh=round(total(chosen, "saved") / 3600, 1),
        cpu=middle([r["stats"] for r in chosen if r["stats"]], "cpu"),
        ram=middle([r["stats"] for r in chosen if r["stats"]], "ram"),
        temp=max(
            (
                r["stats"]["temp"]
                for r in chosen
                if r["stats"] and r["stats"]["temp"] is not None
            ),
            default=None,
        ),
    )
