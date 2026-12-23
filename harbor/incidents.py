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
        and row.get("session") == q.session
        and not row.get("outcome")
        and enabled(q)
        and row["target"] in q.state["rules"]
        and row.get("peers", {}).keys() <= q.state["rules"].keys()
        and row["at"] <= now < row["end"] <= row["at"] + 2 * SLOT
    )


def candidates(q, inventory, now, start, needs=None):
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
    events = defaultdict(list)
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
            events[target].append(f)
            for reason in signals.intersection(f["conditions"]):
                dates[target, reason].add(past.date())
    matches = []
    for (target, reason), days in dates.items():
        if len(days) < 3:
            continue
        # Only count later failures along a current, direct Compose dependency.
        # Simultaneous observations cannot establish which service failed first.
        peers = {}
        for peer, deps in (needs or {}).items():
            if peer == target or peer not in live or target not in deps:
                continue
            paired = {
                datetime.fromtimestamp(root["at"]).date()
                for root in events[target]
                if reason in root["conditions"]
                and any(0 < event["at"] - root["at"] <= 600 for event in events[peer])
            }
            if len(paired) >= 3:
                peers[peer] = live[peer]
        matches.append((len(peers), len(days), target, reason, live[target], peers))
    return sorted(matches, key=lambda match: match[:4], reverse=True)


def quarter(at):
    local = datetime.fromtimestamp(at)
    return local.hour * 4 + local.minute // 15


def cooldowns(model, now):
    """Only recent, applied failures in the same daily window count."""
    return {
        (item["target"], item["condition"], item["slot"]): item
        for item in model.get("incidentHistory", [])
        if 0 < item.get("until", 0) - now <= 7 * DAY
    }


def learn(model, row, now):
    if not row.get("applied") or row["outcome"] not in (
        "Failure observed",
        "Stayed running",
    ):
        return
    start = row["end"] - SLOT
    if now < start:
        return  # A failure before the forecast window is not a match.
    key = (row["target"], row["condition"], quarter(start))
    history = []
    prior = None
    for item in model.get("incidentHistory", []):
        if not 0 <= now - item["at"] <= 14 * DAY:
            continue
        if (item["target"], item["condition"], item["slot"]) == key:
            prior = item
        else:
            history.append(item)
    if row["outcome"] == "Failure observed":
        day = datetime.fromtimestamp(start).date().isoformat()
        current = {
            "at": int(now),
            "name": row["name"],
            "target": key[0],
            "condition": key[1],
            "slot": key[2],
            "day": day,
        }
        if prior and not prior.get("until") and prior["day"] != day:
            current["until"] = int(now + 7 * DAY)
        history.append(current)
    model["incidentHistory"] = history[-336:]


def resting(q, now):
    holds = cooldowns(q.state.get("learning", {}), now)
    return [
        {
            "name": item["name"],
            "pressure": trends.CONDITIONS[item["condition"]],
            "until": item["until"],
            "time": f"{item['slot'] // 4:02d}:{item['slot'] % 4 * 15:02d}",
        }
        for item in holds.values()
        if item["target"] in q.state["rules"]
    ]


def plan(q, inventory, now, needs=None):
    if not enabled(q):
        return False
    model = q.state.setdefault("learning", {})
    row = model.get("incident")
    if row and 0 <= now - row["at"] < 3600:
        return active(q, now)
    if (
        not inventory
        or not inventory["online"]
        or q.hold_until > now
        or not any(
            j.get("background")
            and j["approved"]
            and j["priority"] < 3
            and (
                j["state"] == "Queued"
                or (j["state"] == "Running" and j["kind"] == "index")
            )
            for j in q.jobs
        )
    ):
        return False
    start = (
        learning.hour_start(now) + (datetime.fromtimestamp(now).minute // 15 + 1) * SLOT
    )
    resting_keys = cooldowns(model, now)
    matches = [
        match
        for match in candidates(q, inventory, now, start, needs)
        if (match[2], match[3], quarter(start)) not in resting_keys
    ]
    if not matches:
        return False
    _, days, target, reason, name, peers = matches[0]
    model["incident"] = {
        "target": target,
        "name": name,
        "condition": reason,
        "days": days,
        "peers": peers,
        "at": int(now),
        "end": start + SLOT,
        "last": now,
        "samples": 1,
        "session": q.session,
    }
    q.explain(
        "Prevention",
        f"Giving {name} more headroom",
        f"On {days} days {trends.CONDITIONS[reason]} when this app failed around this time. Watching background work.",
        now=now,
    )
    q.save()
    return True


def defer(q, now):
    """Called by the scheduler only when this hold changes a job decision."""
    if not active(q, now):
        return False
    q.state["learning"]["incident"]["applied"] = True
    return True


def finish(q, row, result, now):
    row["outcome"] = result
    row["finished"] = int(now)
    learn(q.state["learning"], row, now)
    q.save()


def cancel(q, now, target=None):
    row = q.state.get("learning", {}).get("incident")
    if row and not row.get("outcome") and (
        target is None or row["target"] == target or target in row.get("peers", {})
    ):
        finish(q, row, "Interrupted", now)


def observe(q, inventory, now, needs=None):
    """An unobserved interval cannot count as a healthy one."""
    row = q.state.get("learning", {}).get("incident")
    if not row or row.get("outcome"):
        return
    peers = row.get("peers", {})
    if not enabled(q) or not {row["target"], *peers} <= q.state["rules"].keys():
        return cancel(q, now)
    if (
        row.get("session") != q.session
        or not 0 <= now - row["last"] <= 180
        or not inventory
        or not inventory["online"]
    ):
        return finish(q, row, "Unknown", now)
    if any(row["target"] not in (needs or {}).get(peer, ()) for peer in peers):
        return finish(q, row, "Unknown", now)
    live = {c["id"]: c for p in inventory["projects"] for c in p["containers"]}
    watched = [row["target"], *peers]
    if any(key not in live for key in watched):
        return finish(q, row, "Unknown", now)
    for key in watched:
        item = live[key]
        if trends.failing(item):
            if now > row["end"]:
                return finish(q, row, "Unknown", now)
            row["failedName"] = item["name"]
            return finish(q, row, "Failure observed", now)
        if item["state"] != "running" or "starting" in item.get("status", ""):
            return finish(q, row, "Unknown", now)
    if now > row["last"]:
        row["samples"] += 1
        row["last"] = now
    if now >= row["end"]:
        finish(
            q, row, "Stayed running" if row.get("applied") else "No work delayed", now
        )


def summary(q, now):
    row = q.state.get("learning", {}).get("incident")
    if not row or not 0 <= now - row["at"] < DAY:
        return None
    days, reason = row["days"], trends.CONDITIONS[row["condition"]]
    detail = f"On {days} days this app failed around this time while {reason}."
    if row.get("peers"):
        names = ", ".join(sorted(row["peers"].values()))
        detail += f" These apps failed within 10 minutes afterward on at least three days each: {names}."
    if row.get("failedName"):
        detail += f" Failure observed in {row['failedName']}."
    return {
        "name": row["name"],
        "end": row["end"],
        "status": row.get("outcome")
        or (
            "Delaying background work"
            if row.get("applied") and active(q, now)
            else "Monitoring"
        ),
        "samples": row.get("samples", 0),
        "applied": bool(row.get("applied")),
        "detail": detail,
    }
