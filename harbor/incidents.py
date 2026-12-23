"""Short, local predictions for the next quarter hour of background work."""

from collections import defaultdict
from datetime import datetime

from harbor import learning, trends

SLOT = 900
DAY = 86400


def enabled(q):
    return (
        q.state.get("prevent")
        and q.state.get("predictive", True)
        and not q.suspended()
        and not q.state.get("learningPaused")
    )


def active(q, now):
    row = q.state.get("learning", {}).get("incident")
    return bool(
        row
        and enabled(q)
        and row["target"] in q.state["rules"]
        and row["at"] <= now < row["end"] <= row["at"] + 2 * SLOT
    )


def candidates(q, inventory, now, start):
    """Count distinct local dates, never retries or a previous container."""
    live = {
        c["id"]: c["name"]
        for p in inventory["projects"]
        for c in p["containers"]
        if c["state"] == "running"
        and not trends.failing(c)
        and "starting" not in c.get("status", "")
        and c["id"] in q.state["rules"]
    }
    m = q.metrics
    if (
        not live
        or not m
        or not 0 <= now - m["at"] <= 20
        or m.get("offline")
        or m.get("unreadable")
    ):
        return []
    early = dict(m, ram=m["ram"] + 10, cpu=m["cpu"] + 10, temp=(m.get("temp") or 0) + 6)
    signals = trends.pressure(early, q.state["prefs"]) - {"storage"}
    dates = defaultdict(set)
    window = datetime.fromtimestamp(start)
    for f in q.state.get("failures", []):
        target, at = f.get("target"), f["at"]
        if (
            target not in live
            or not 0 < now - at <= 14 * DAY
            or learning.skipped(q.state.get("learning", {}), at)
        ):
            continue
        past = datetime.fromtimestamp(at)
        if (past.hour, past.minute // 15) == (
            window.hour,
            window.minute // 15,
        ) and past.date() < window.date():
            for reason in signals.intersection(f["conditions"]):
                dates[target, reason].add(past.date())
    return sorted(
        (
            (len(days), target, reason, live[target])
            for (target, reason), days in dates.items()
            if len(days) >= 3
        ),
        reverse=True,
    )


def plan(q, inventory, now):
    if not enabled(q):
        return False
    model = q.state.setdefault("learning", {})
    row = model.get("incident")
    if row and now - row["at"] < 3600:
        return active(q, now)
    if (
        not inventory
        or not inventory["online"]
        or q.hold_until > now
        or not any(
            j.get("background")
            and j["approved"]
            and j["priority"] < 3
            and j["state"] in ("Running", "Queued")
            for j in q.jobs
        )
    ):
        return False
    start = (
        learning.hour_start(now) + (datetime.fromtimestamp(now).minute // 15 + 1) * SLOT
    )
    matches = candidates(q, inventory, now, start)
    if not matches:
        return False
    days, target, reason, name = matches[0]
    model["incident"] = {
        "target": target,
        "name": name,
        "condition": reason,
        "days": days,
        "at": int(now),
        "end": start + SLOT,
    }
    q.explain(
        "Prevention",
        f"Giving {name} more headroom",
        f"On {days} days {trends.CONDITIONS[reason]} when this app failed in the upcoming time slot. Delaying background work.",
        now=now,
    )
    q.save()
    return True


def summary(q, now):
    row = q.state.get("learning", {}).get("incident")
    if not row or not 0 <= now - row["at"] < DAY:
        return None
    days, reason = row["days"], trends.CONDITIONS[row["condition"]]
    return {
        "name": row["name"],
        "end": row["end"],
        "status": "Delaying background work" if active(q, now) else "Hold ended",
        "detail": f"On {days} days this app failed around this time while {reason}.",
    }
