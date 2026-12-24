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
        choices.append(dict(signal=name, hits=hits, days=len(days), start=start))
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


def update(q, history, now):
    """Keep one short reservation in memory. Live controls take over after expiry."""
    if not enabled(q, now):
        q.demand = None
        return
    if current(q, now):
        return
    # A second signal cannot extend the first delay or immediately replace it.
    if q.demand_applied_at is not None and 0 <= now - q.demand_applied_at < 1800:
        q.demand = None
        return
    row = forecast(history, q.state.get("learning", {}), q.state["prefs"], now)
    q.demand = dict(row, at=now, end=row["start"] + STEP, applied=False) if row else None


def defer(q, now):
    row = current(q, now)
    if not row:
        return ""
    label = row["signal"] if row["signal"] == "CPU demand" else row["signal"].lower()
    if not row["applied"]:
        row["applied"] = True
        q.demand_applied_at = now
        q.explain(
            "Scheduling", "Held background work for " + label,
            f"This pattern appeared on {row['hits']} of {row['days']} comparable days. "
            "The extra wait lasts at most ten minutes.",
            now=now,
        )
    return "Making room for " + label
