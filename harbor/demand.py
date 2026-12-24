"""Short foreground routines between Harbor's hourly forecasts."""

from datetime import datetime

from harbor import learning

STEP = 300
SIGNALS = ("Playback", "Focused work", "CPU demand", "Memory demand")


def readings(row, prefs):
    """A background encode can explain high load, but not a playback session."""
    def pressure(key):
        if row.get("working") or row.get(key) is None:
            return None
        return row[key] >= prefs[key]

    return (
        row.get("playing"),
        bool(row.get("focus") or row.get("busy")) if "focus" in row else None,
        pressure("cpu"),
        pressure("ram"),
    )


def forecast(history, model, prefs, now):
    """Find a quiet-to-busy transition at the next five-minute boundary."""
    start = int(now // STEP + 1) * STEP
    local = datetime.fromtimestamp(start)
    slots = {}
    for row in history:
        at = row["at"]
        if (
            not 0 < now - at <= learning.WINDOW
            or row.get("offline") or row.get("unreadable")
            or learning.skipped(model, at)
        ):
            continue
        slots[int(at // STEP)] = row

    dates = [{} for _ in SIGNALS]
    for slot in sorted(slots):
        past = datetime.fromtimestamp(slot * STEP)
        if (
            past.date() >= local.date()
            or (past.weekday() >= 5) != (local.weekday() >= 5)
            or (past.hour, past.minute) != (local.hour, local.minute)
            or slot - 1 not in slots or slot + 1 not in slots
        ):
            continue
        samples = [slots[i] for i in (slot - 1, slot, slot + 1)]
        if any(not 240 <= b["at"] - a["at"] <= 360 for a, b in zip(samples, samples[1:])):
            continue
        for days, values in zip(dates, zip(*(readings(m, prefs) for m in samples))):
            if None not in values:
                days[past.date()] = values == (False, True, True)

    choices = []
    for name, days in zip(SIGNALS, dates):
        hits = sum(days.values())
        if hits < 3 or hits * 4 < len(days) * 3 or not any(list(days.values())[-2:]):
            continue
        if (local.date() - max(days)).days > 7:
            continue
        previous = prior(model, name, start)
        misses = previous["misses"] if previous else 0
        if misses >= 2:
            if start - previous["at"] < 7 * 86400:
                continue
            misses = 0
        choices.append(dict(signal=name, hits=hits, days=len(days), start=start, misses=misses))
    return max(choices, key=lambda item: item["hits"], default=None)


def enabled(q, now):
    m = q.metrics
    return (
        q.state.get("care") and q.state.get("predictive", True)
        and not q.state.get("learningPaused") and not q.suspended()
        and q.reserve_until <= now and not m.get("offline") and not m.get("unreadable")
        and 0 <= now - m.get("at", -STEP) <= 20
    )


def current(q, now):
    row = q.demand
    if row and row["at"] <= now < row["end"] and enabled(q, now):
        return row
    return None


def prior(model, signal, start):
    """Match the same local five-minute slot, separately for weekends."""
    local = datetime.fromtimestamp(start)
    for result in reversed(model.get("shortResults", [])):
        at = result["at"]
        if not 0 < start - at <= learning.WINDOW or result["signal"] != signal:
            continue
        past = datetime.fromtimestamp(at)
        if (
            past.date() < local.date()
            and (past.weekday() >= 5) == (local.weekday() >= 5)
            and (past.hour, past.minute) == (local.hour, local.minute)
        ):
            return result
    return None


def finish(q, now):
    row = q.demand
    q.demand = None
    if (
        not row.get("applied") or row.get("unknown") or "last" not in row
        or not 0 <= now - row["last"] <= 30 or not enabled(q, now)
    ):
        return
    model = q.state.setdefault("learning", {})
    recent = [
        r for r in model.get("shortResults", [])
        if 0 < row["start"] - r["at"] <= learning.WINDOW
    ]
    misses = 0 if row.get("matched") else row.get("misses", 0) + 1
    recent.append(dict(at=row["start"], signal=row["signal"], misses=misses))
    model["shortResults"] = recent[-672:]
    q.save()


def observe(q, now):
    """Only learn from a delay already in force when the predicted period starts."""
    row = q.demand
    if not row or not row["applied"]:
        return
    if now < row["at"] or now < row.get("last", row["at"]):
        q.demand = None
        return
    if now < row["start"]:
        return
    if now >= row["end"]:
        finish(q, now)
        return
    if row.get("unknown"):
        return
    if not enabled(q, now) or not 0 <= now - row.get("last", row["start"]) <= 30:
        row["unknown"] = True
        return
    row["last"] = now
    sample = dict(
        q.metrics, playing=q.playing > now, focus=q.state["prefs"]["focus"],
        working=any(j["state"] == "Running" for j in q.jobs),
    )
    observed = readings(sample, q.state["prefs"])[SIGNALS.index(row["signal"])]
    if observed is None:
        row["unknown"] = True
    elif observed:
        if now - row.setdefault("first", now) >= 5:
            row["matched"] = True


def feedback(q, now):
    rows = q.state.get("learning", {}).get("shortResults", [])
    if not rows or not 0 <= now - rows[-1]["at"] < 7 * 86400:
        return None
    return rows[-1]


def update(q, history, now):
    """Keep one short reservation in memory. Live controls take over after expiry."""
    if q.demand and now >= q.demand["end"]:
        finish(q, now)
    if not enabled(q, now):
        q.demand = None
        return
    if current(q, now):
        return
    # A second signal cannot extend the first delay or immediately replace it.
    if q.demand_applied_at is not None and 0 <= now - q.demand_applied_at < 1800:
        q.demand = None
        return
    model = q.state.get("learning", {})
    row = forecast(history, model, q.state["prefs"], now)
    q.demand = None
    if not row:
        return
    q.demand = dict(row, at=now, end=row["start"] + STEP, applied=False)


def defer(q, now):
    row = current(q, now)
    if not row or (row.get("misses") and now < row["start"] - 60):
        return ""
    label = row["signal"] if row["signal"] == "CPU demand" else row["signal"].lower()
    if not row["applied"]:
        row["applied"] = True
        if now > row["start"]:
            row["unknown"] = True
        q.demand_applied_at = now
        q.explain(
            "Scheduling", "Held background work for " + label,
            f"This pattern appeared on {row['hits']} of {row['days']} comparable days. "
            "The extra wait lasts at most ten minutes.",
            now=now,
        )
    return "Making room for " + label
