"""Evaluate previously recorded busy-hour forecasts on the server clock."""

import time

DAY = 86400
WINDOW = 14 * DAY
SIGNALS = ("Playback", "Focused work", "CPU", "RAM", "GPU")


def skipped(model, at, paused=None):
    """Readings from before a reset or during a learning pause never count."""
    return (
        at <= model.get("reset", 0)
        or bool(paused and at >= paused)
        or any(a <= at < b for a, b in model.get("skip", []))
    )


def pause(state, enabled, now):
    """Stop or restart learning. The gap stays excluded afterwards."""
    model = state.setdefault("learning", {})
    since = state.get("learningPaused")
    if enabled and not since:
        state["learningPaused"] = int(now)
        model.pop("pending", None)
    elif not enabled and since:
        state["learningPaused"] = None
        spans = [s for s in model.get("skip", []) if now - s[1] < 15 * DAY]
        model["skip"] = [*spans, [since, int(now)]]


def hour_start(now):
    local = time.localtime(now)
    return int(now) - local.tm_min * 60 - local.tm_sec


def group(at):
    local = time.localtime(at)
    return f"{'weekend' if local.tm_wday >= 5 else 'weekday'}-{local.tm_hour}"


def observe(history, window):
    start = window["at"]
    slots = {}
    for m in history:
        delta = m["at"] - start
        if 0 <= delta < 3600:
            slots[int(delta // 300)] = m
    # A foreground session is observable during an encode, but host pressure
    # caused by that encode must never be attributed to the user.
    rows = list(slots.values())
    if len(rows) < 10:
        return None
    actual, unknown = [], []
    for name in SIGNALS:
        if name == "Playback":
            values = [m.get("playing", False) for m in rows]
            required = 3
        elif name == "Focused work":
            values = [m.get("focus") or m.get("busy") or False for m in rows]
            required = 3
        else:
            key = name.lower()
            values = [
                m[key] >= window["limits"][key]
                for m in rows
                if not m.get("working") and m.get(key) is not None
            ]
            required = 6
        if sum(values) >= required:
            actual.append(name)
        elif sum(values) + 12 - len(values) >= required:
            unknown.append(name)
    return actual, unknown


def settle(model, history, now):
    """Score each closed window once. Incomplete readings cannot break a streak."""
    pending = model.get("pending", [])
    rows = [r for r in model.get("results", []) if 0 <= now - r["at"] < WINDOW]
    waiting = []
    for item in pending:
        if item["at"] + 3600 > now:
            waiting.append(item)
            continue
        if now - item["at"] >= WINDOW:
            continue
        observed = observe(history, item)
        result = {
            "at": item["at"],
            "expected": item["expected"],
            "reserved": item["reserved"],
        }
        if observed is not None:
            result["actual"], result["unknown"] = observed
        rows.append(result)
    if waiting != pending or len(rows) != len(model.get("results", [])):
        model.update(results=rows, pending=waiting)
        return True
    return False


def record(model, at, expected, prefs, reserved):
    pending = model.setdefault("pending", [])
    if any(item["at"] == at for item in pending + model.get("results", [])):
        return False
    pending.append(
        {
            "at": at,
            "expected": list(expected),
            "reserved": reserved,
            "limits": {k: prefs[k] for k in ("cpu", "ram", "gpu")},
        }
    )
    return True


def adjustments(model, now):
    # Compare distinct local dates so a repeated clock hour cannot count twice.
    states = {}
    for row in model.get("results", []):
        if "actual" not in row or not 0 <= now - row["at"] < WINDOW:
            continue
        date = time.localtime(row["at"])[:3]
        slot = group(row["at"])
        for name in SIGNALS:
            if name in row["unknown"]:
                continue
            key = (slot, name)
            previous = states.get(key, {})
            if previous.get("date") == date:
                continue
            hit = name in row["actual"]
            missed = name in row["expected"] and not hit
            mode = previous.get("mode")
            if missed and previous.get("missed"):
                mode = "muted"
            elif hit and previous.get("hit"):
                mode = "learned"
            elif mode == "learned" and not hit and not missed:
                mode = None
            states[key] = {"date": date, "missed": missed, "hit": hit, "mode": mode}
    return {key: value["mode"] for key, value in states.items() if value["mode"]}


def summary(model, now):
    hits = misses = surprises = skipped = unused = 0
    for row in model.get("results", []):
        if not 0 <= now - row["at"] < WINDOW:
            continue
        if "actual" not in row:
            skipped += 1
            continue
        actual = set(row["actual"])
        expected = set(row["expected"]) - set(row["unknown"])
        hits += len(expected & actual)
        misses += len(expected - actual)
        surprises += len(actual - expected)
        if (
            row["reserved"]
            and expected
            and not actual
            and not set(row["expected"]).intersection(row["unknown"])
        ):
            unused += 1
    return {
        "hits": hits,
        "misses": misses,
        "surprises": surprises,
        "skipped": skipped,
        "unused": unused,
        "accuracy": round(100 * hits / (hits + misses)) if hits + misses else None,
        "muted": sum(mode == "muted" for mode in adjustments(model, now).values()),
    }
