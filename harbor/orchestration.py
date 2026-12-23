"""Coordinate approved recoveries without granting extra restart attempts."""

from harbor import trends

LIMIT = 15 * 60
GAP = 180


def priority(state, groups, now):
    """Prefer failed roots with more consumers, then recent single-attempt fixes."""
    reset = state.get("learning", {}).get("reset", 0)
    ranks = {}
    for key, rule in state["rules"].items():
        recent = rule.get("history", [])[-1:]
        proven = False
        if recent and not state.get("learningPaused"):
            last = recent[0]
            proven = (
                last.get("verifiedRestart") is True
                and last.get("attempts") == 1
                and not last.get("learningOff")
                and reset < last.get("started", 0) <= last.get("resolved", 0)
                and 0 <= now - last["resolved"] <= 7 * 86400
            )
        ranks[key] = (-len(groups.get(key, ())), not proven, rule.get("due", now))
    return ranks


def holding(state, now):
    window = state.get("recoveryWindow")
    return bool(window and not window.get("ended") and 0 <= now - window["start"] < LIMIT)


def busy(state, inventory, now, finished):
    """Don't make another change based on the pre-restart snapshot."""
    return holding(state, now) or any(
        c["id"] in state["rules"] and trends.failing(c)
        for p in inventory["projects"] for c in p["containers"]
    ) or any(
        int(now) <= (rule.get("report") or {}).get("lastAttempt", 0) <= finished
        for rule in state["rules"].values()
    )


def begin(state, inventory, ranks, now):
    """Called under the scheduler lock before the first Docker action."""
    rules = state["rules"]
    failed = {
        c["id"] for p in inventory["projects"] for c in p["containers"]
        if c["id"] in rules and trends.failing(c)
    }
    window = state.get("recoveryWindow")
    if window and not window.get("ended"):
        members = set(window["members"]) & rules.keys()
        if not members:
            state.pop("recoveryWindow")
            window = None
    if not window or window.get("ended"):
        if len(failed) < 2:
            return
        window = state["recoveryWindow"] = {"start": now}
        members = set()
    ordered = sorted(rules, key=ranks.get)
    window["members"] = [key for key in ordered if key in failed or key in members]
    window["order"] = [key for key in ordered if key in failed]
    if failed or now < window["start"]:
        window.pop("clear", None)
    if now < window["start"]:
        window["start"] = now - LIMIT


def check(q, now):
    """Require resolved incidents and a second calm check before clearing early."""
    state = q.state
    window = state.get("recoveryWindow")
    if not window or window.get("ended"):
        return
    rules = state["rules"]
    ready = (
        not window["order"]
        and not state.get("paused")
        and not q.care.issues
        and not q.metrics.get("offline")
        and not q.metrics.get("unreadable")
        and abs(now - q.metrics.get("at", -GAP)) <= 20
        and all(0 <= q.metrics.get(k, -1) < state["prefs"][k] for k in ("cpu", "ram"))
        and all(
            rules[key].get("status") == "Healthy"
            and not rules[key].get("alert")
            and (not rules[key].get("report") or rules[key]["report"].get("resolved"))
            for key in window["members"]
        )
    )
    if not ready or not 0 <= now - window.get("last", now) <= GAP:
        window.pop("clear", None)
    window["last"] = now
    if ready and now - window.setdefault("clear", now) >= 60:
        window["ended"] = now


def summary(state, now):
    window = state.get("recoveryWindow")
    if not window or (window.get("ended") and now - window["ended"] > 86400):
        return None
    if window.get("ended"):
        status = "Stability verified"
    elif state.get("paused"):
        status = "Automation paused"
    elif not holding(state, now):
        status = "Extra wait ended · stability still unconfirmed"
    elif "clear" in window:
        status = "Waiting for a second calm check"
    else:
        status = "Background work held for recovery"
    return dict(
        status=status,
        order=[state["rules"][key]["name"] for key in window["order"] if key in state["rules"]],
    )
