"""Bounded, owner-approved prevention. Every action is checked afterwards."""

import time

from werkzeug.exceptions import HTTPException

from harbor import quiet, repairs, trends
from harbor.engine import docker

DAY = 86400
HOLD = 1800
REST = 3600
FORGET = 14 * DAY
STRIKES = 2


def remembered(q, key, now):
    """Return the record for one fix. Old results expire so conditions can change."""
    memory = q.state.setdefault("fixes", {})
    for name, row in list(memory.items()):
        if now - row["at"] > FORGET and not row.get("check"):
            del memory[name]
    return memory.get(key, {})


def given_up(q, key, now):
    return remembered(q, key, now).get("strikes", 0) >= STRIKES


def strike(q, key, now, worked):
    row = q.state["fixes"][key]
    row.pop("check", None)
    row.update(at=int(now), strikes=0 if worked else row.get("strikes", 0) + 1)
    return row["strikes"] >= STRIKES


def ease_load(q, now, history):
    """Hold Harbor's own background work before a known failure pattern repeats."""
    prefs = q.state["prefs"]
    m = q.metrics
    if not m or m.get("offline") or m.get("unreadable") or now < q.hold_until:
        return
    # Act slightly before the level at which failures were seen.
    early = dict(m, ram=m["ram"] + 5, cpu=m["cpu"] + 5, temp=(m.get("temp") or 0) + 3)
    building = trends.pressure(early, prefs)
    waiting = [
        j for j in q.jobs if j["approved"] and j["state"] in ("Running", "Queued")
    ]
    if not waiting:
        return  # Nothing of Harbor's own to hold, so nothing to claim.
    for link in trends.links(q.state.get("failures", []), history, prefs):
        key = f"load:{link['service']}:{link['condition']}"
        row = remembered(q, key, now)
        if (
            link["condition"] == "storage"
            or link["condition"] not in building
            or given_up(q, key, now)
            or now - row.get("at", 0) < REST
        ):
            continue
        q.hold_until = now + HOLD
        q.state["fixes"][key] = dict(
            row, at=int(now), check=int(now + HOLD), name=link["service"]
        )
        q.explain(
            "Prevention",
            f"Paused background work to protect {link['service']}",
            link["text"] + " The same condition is building now.",
            now=now,
        )
        q.save()
        return


def settle_load(q, now):
    """Compare the outcome with the failure log once the hold ends."""
    for key, row in list(q.state.get("fixes", {}).items()):
        if not key.startswith("load:") or not row.get("check") or now < row["check"]:
            continue
        failed = any(
            f["name"] == row["name"] and row["at"] <= f["at"] <= row["check"]
            for f in q.state.get("failures", [])
        )
        stopped = strike(q, key, now, not failed)
        if failed:
            q.explain(
                "Prevention",
                f"{row['name']} still failed",
                "Holding background work did not help."
                + (" Harbor will not try this again for two weeks." if stopped else ""),
                "Failed",
                now=now,
            )
        else:
            quiet.bump(q.state, now, prevented=1)
            q.explain(
                "Prevention",
                f"{row['name']} stayed healthy",
                "Background work resumed after a 30-minute hold.",
                "Info",
                now=now,
            )
        q.save()


def refresh_service(q, engine, leaks, now, ready):
    """Restart one approved service whose memory keeps growing, during idle time."""
    for target, leak in leaks.items():
        key = "leak:" + leak["name"]
        rule = q.state["rules"].get(target)
        row = remembered(q, key, now)
        if row.get("check"):
            continue
        if (
            not ready
            or not rule
            or rule.get("report") and not rule["report"].get("resolved")
            or given_up(q, key, now)
            or now - row.get("at", 0) < 7 * DAY
            or len([at for at in rule.get("restarts", []) if at > now - REST]) >= 1
        ):
            continue
        if not engine.lock.acquire(blocking=False):
            return
        try:
            item = engine.resolve(target, False)
            if item["state"] != "running":
                return
            with q.lock:
                # The owner can withdraw approval or pause at any moment.
                if q.state["rules"].get(target) is not rule or q.state.get("paused"):
                    return
                # The monitor may have started before another app was restarted.
                if repairs.reserve_restart(q, target, max(now, time.time()), preventive=True):
                    return
                rule.setdefault("restarts", []).append(now)
                q.state["fixes"][key] = dict(
                    row,
                    at=int(now),
                    check=int(now + DAY),
                    name=leak["name"],
                    level=leak["end"],
                    target=target,
                    memory=repairs.begin(
                        q, now, leak["name"], "Growing memory", "Restarted while idle",
                        trends.conditions(q, now), 1,
                    ),
                )
                q.save()
            docker("restart", target, timeout=45)
            q.explain(
                "Prevention",
                f"Restarted {leak['name']} while idle",
                f"Its memory grew steadily from {leak['start'] // trends.MB} MB to {leak['end'] // trends.MB} MB.",
                now=now,
            )
        except HTTPException:
            q.explain(
                "Prevention",
                f"Could not restart {leak['name']}",
                "Docker did not confirm the restart. Check the app.",
                "Failed",
                now=now,
            )
        finally:
            engine.lock.release()
        return


def settle_refresh(q, now):
    for key, row in list(q.state.get("fixes", {}).items()):
        if not key.startswith("leak:") or not row.get("check") or now < row["check"]:
            continue
        with q.lock:
            latest = q.db.execute(
                "SELECT mem FROM services WHERE id=? AND at>? ORDER BY at DESC LIMIT 1",
                (row["target"], now - 3600),
            ).fetchone()
        worked = bool(latest and latest[0] < 0.7 * row["level"])
        if row.get("memory"):
            # Without a reading the result is unknown, not a success or a failure.
            result = "Verified" if worked else "Failed" if latest else "Unknown"
            repairs.finish(q, row.pop("memory"), now, result)
        stopped = strike(q, key, now, worked)
        if worked:
            quiet.bump(q.state, now, prevented=1)
        q.explain(
            "Prevention",
            f"{row['name']} memory "
            + ("is back to normal" if worked else "grew back after a restart"),
            "Checked one day after the restart."
            + (
                " Harbor will not restart it for this reason again for two weeks."
                if stopped
                else ""
            ),
            "Info" if worked else "Failed",
            now=now,
        )
        q.save()


def run(q, engine, history, leaks, ready, now=None):
    now = time.time() if now is None else now
    with q.lock:
        settle_load(q, now)
        settle_refresh(q, now)
        if q.state.get("paused") or not q.state.get("prevent"):
            q.hold_until = 0
            return
        ease_load(q, now, history)
    refresh_service(q, engine, leaks, now, ready)
