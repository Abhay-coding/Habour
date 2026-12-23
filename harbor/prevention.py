"""Bounded, owner-approved prevention. Every action is checked afterwards."""

import time
from datetime import datetime
from statistics import median

from werkzeug.exceptions import HTTPException

from harbor import incidents, learning, quiet, recovery, repairs, trends
from harbor.engine import docker

DAY = 86400
HOLD = 1800
REST = 3600
FORGET = 14 * DAY
STRIKES = 2
GRACE = 6 * 3600
SAMPLE_WINDOW = 30 * 60
MIN_SPAN = 10 * 60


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
    if (
        not incidents.enabled(q) or not m or m.get("offline") or m.get("unreadable")
        or not 0 <= now - m.get("at", 0) <= 20 or now < q.hold_until
    ):
        return
    # Act slightly before the level at which failures were seen.
    early = dict(m, ram=m["ram"] + 5, cpu=m["cpu"] + 5, temp=(m.get("temp") or 0) + 3)
    building = trends.pressure(early, prefs)
    waiting = [
        j for j in q.jobs
        if j["approved"] and j.get("background") and j["priority"] < 3
        and (j["state"] == "Queued" or j["state"] == "Running" and j["kind"] == "index")
    ]
    if not waiting:
        return  # Nothing of Harbor's own to hold, so nothing to claim.
    model = q.state.get("learning", {})
    if 0 <= now - model.get("incident", {}).get("at", -REST) < REST:
        return
    # A broad load hold must not override the more specific forecast's rest period.
    blocked = {
        (item["name"], item["condition"])
        for item in incidents.cooldowns(model, now).values()
        if item["slot"] in {incidents.quarter(now + offset) for offset in (0, 900, 1800)}
    }
    failures = [
        f for f in q.state.get("failures", [])
        if f.get("target") in q.state["rules"]
        and q.state["rules"][f["target"]].get("name") == f["name"]
        and 0 < now - f["at"] <= FORGET
        and not learning.skipped(model, f["at"])
    ]
    for link in trends.links(failures, history, prefs):
        key = f"load:{link['service']}:{link['condition']}"
        row = remembered(q, key, now)
        if (
            link["condition"] == "storage"
            or (link["service"], link["condition"]) in blocked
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


def started_at(target):
    """Docker keeps the container ID across restarts. Check the running instance."""
    try:
        value = docker("inspect", "--format", "{{.State.StartedAt}}", target, timeout=8)
        stamp = datetime.fromisoformat(value.strip())
        if stamp.tzinfo is not None and stamp.year > 1970:
            return stamp.timestamp()
    except (HTTPException, OSError, ValueError, OverflowError):
        pass
    return None


def current_growth(q, target, leak, started, now):
    """Discard readings from earlier runs without removing chart history."""
    if now - started < DAY:
        return None
    if started <= leak.get("since", now - DAY):
        return leak
    with q.lock:
        samples = q.db.execute(
            "SELECT at,mem FROM services WHERE id=? AND at>=? AND at<=? ORDER BY at",
            (target, started, now),
        ).fetchall()
    if not samples or now - samples[-1][0] >= 1800:
        return None
    growth = trends.rising(samples)
    return {**leak, **growth} if growth else None


def refresh_allowed(q, target, rule):
    return (
        q.state["rules"].get(target) is rule
        and not q.suspended()
        and not rule.get("pressureCheck")
        and q.state.get("prevent")
    )


def refresh_blocker(q, engine, target):
    """Check the active deployment under the engine lock, outside the queue lock."""
    try:
        inventory = engine.overview(False)
        if not inventory["online"]:
            return "Waiting for Docker to reconnect."
        for project in inventory["projects"]:
            for item in project["containers"]:
                if item["id"] != target:
                    continue
                if item["state"] != "running":
                    return "Waiting for the app to be running."
                flag, mounts, _ = recovery.classification(target)
                if flag != "healthy":
                    return "Waiting for the app to be healthy."
                reason = recovery.check_dependencies(
                    engine,
                    q.library,
                    project["name"],
                    item,
                    project["containers"],
                    mounts,
                )
                return reason.rstrip(".") + "." if reason else ""
        return "The approved container is no longer in the active deployment."
    except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError):
        return "Could not verify the app, its dependencies or storage."


def refresh_service(q, engine, leaks, now, ready):
    """Restart one approved service whose memory keeps growing, during idle time."""
    with q.lock:
        q.refresh_holds = {}
    for target, leak in leaks.items():
        key = "leak:" + leak["name"]
        rule = q.state["rules"].get(target)
        row = remembered(q, key, now)
        if row.get("check"):
            continue
        if (
            not ready
            or not rule
            or rule.get("report")
            and not rule["report"].get("resolved")
            or given_up(q, key, now)
            or now - row.get("at", 0) < 7 * DAY
            or len([at for at in rule.get("restarts", []) if at > now - REST]) >= 1
        ):
            continue
        if not engine.lock.acquire(blocking=False):
            return
        try:
            with q.lock:
                if not refresh_allowed(q, target, rule):
                    return
            blocker = refresh_blocker(q, engine, target)
            before = None if blocker else started_at(target)
            growth = current_growth(q, target, leak, before, now) if before else None
            with q.lock:
                # Policy may change while Docker and storage are being checked.
                if not refresh_allowed(q, target, rule):
                    return
                if not growth:
                    q.refresh_holds[target] = {
                        "name": leak["name"],
                        "status": "Deferred",
                        "detail": blocker
                        or "Waiting for Docker to confirm the app start time."
                        if not before
                        else "Waiting for a day of sustained growth since the app last started.",
                    }
                    continue
                leak = growth
                # The monitor may have started before another app was restarted.
                if repairs.reserve_restart(
                    q, target, max(now, time.time()), preventive=True
                ):
                    return
                rule.setdefault("restarts", []).append(now)
                q.state["fixes"][key] = {
                    "strikes": row.get("strikes", 0),
                    "confirmed": False,
                    "at": int(now),
                    "check": int(now + DAY),
                    "name": leak["name"],
                    "level": leak["end"],
                    "target": target,
                    "memory": repairs.begin(
                        q,
                        now,
                        leak["name"],
                        "Growing memory",
                        "Restarted while idle",
                        trends.conditions(q, now),
                        1,
                        target=target,
                    ),
                }
                q.save()
            docker("restart", target, timeout=45)
            after = started_at(target)
            with q.lock:
                confirmed = after is not None and after > before
                q.state["fixes"][key].update(confirmed=confirmed, startedAt=after)
                q.save()
            if not confirmed:
                q.explain(
                    "Prevention",
                    f"Could not confirm a new run of {leak['name']}",
                    "Docker did not report a newer start time.",
                    "Info",
                    now=now,
                )
                return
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


def memory_result(q, row, now, inventory, current):
    """Compare a recent sustained level to the pre-restart memory baseline."""
    if row.get("intervened"):
        return "Unknown", "Another action changed the app before verification."
    if not row.get("confirmed"):
        return "Unknown", "Docker restart confirmation was unavailable."
    if not row.get("startedAt"):
        return "Unknown", "The original check did not record a Docker start time."
    if current is not None and current != row["startedAt"]:
        return "Unknown", "The app restarted again before verification."
    if now >= row["check"] + GRACE:
        return (
            "Unknown",
            "The six-hour verification window ended without enough evidence.",
        )
    if not inventory or not inventory.get("online"):
        return "Checking", "Waiting for Docker to reconnect."
    item = next(
        (
            c
            for project in inventory["projects"]
            for c in project["containers"]
            if c["id"] == row["target"]
        ),
        None,
    )
    if (
        not item
        or item["state"] != "running"
        or trends.failing(item)
        or "starting" in item.get("status", "")
    ):
        return (
            "Checking",
            "Waiting for the original container to be running and healthy.",
        )
    if current is None:
        return "Checking", "Waiting for Docker to confirm the app start time."
    samples = q.db.execute(
        "SELECT at,mem FROM services WHERE id=? AND at>=? AND at<=? ORDER BY at",
        (row["target"], max(row["at"] + 1, current, now - SAMPLE_WINDOW), now),
    ).fetchall()
    if (
        len(samples) < 3
        or any(not value or value < 0 for _, value in samples)
        or samples[-1][0] - samples[0][0] < MIN_SPAN
        or now - samples[-1][0] > MIN_SPAN
    ):
        return (
            "Checking",
            "Waiting for three fresh readings spanning at least ten minutes.",
        )
    typical = median(value for _, value in samples)
    threshold = row["level"] * 0.7
    if (typical < threshold) != (samples[-1][1] < threshold):
        return "Checking", "The latest reading and recent median disagree."
    return (
        "Verified" if typical < threshold else "Failed",
        (
            f"Median memory was {round(typical / trends.MB)} MB across {len(samples)} readings, "
            f"compared with {round(row['level'] / trends.MB)} MB before the restart."
        ),
    )


def settle_refresh(q, now, inventory=None):
    # Do not hold the scheduler lock over Docker I/O. Only inspect due checks
    # that still refer to a running container in the current managed inventory.
    live = (
        {
            item["id"]
            for project in inventory["projects"]
            for item in project["containers"]
            if item["state"] == "running"
        }
        if inventory and inventory.get("online")
        else set()
    )
    with q.lock:
        due = {
            row["target"]
            for key, row in q.state.get("fixes", {}).items()
            if key.startswith("leak:")
            and row.get("check")
            and row.get("confirmed")
            and not row.get("intervened")
            and row.get("target") in live
            and row["check"] <= now < row["check"] + GRACE
        }
    starts = {target: started_at(target) for target in due}
    with q.lock:
        finish_checks(q, now, inventory, starts)


def finish_checks(q, now, inventory, starts):
    for key, row in list(q.state.get("fixes", {}).items()):
        if not key.startswith("leak:") or not row.get("check"):
            continue
        if now < row["check"] and row.get("confirmed") and not row.get("intervened"):
            continue
        result, detail = memory_result(
            q, row, now, inventory, starts.get(row.get("target"))
        )
        if result == "Checking":
            if row.get("detail") != detail:
                row["detail"] = detail
                q.save()
            continue
        row.update(verdict=result, detail=detail)
        if row.get("memory"):
            repairs.finish(q, row.pop("memory"), now, result)
        if result == "Unknown":
            row.pop("check")
            row["at"] = int(now)
            q.explain(
                "Prevention",
                f"Could not verify {row['name']} memory",
                detail,
                "Info",
                now=now,
            )
            q.save()
            continue
        worked = result == "Verified"
        stopped = strike(q, key, now, worked)
        if worked:
            quiet.bump(q.state, now, prevented=1)
        q.explain(
            "Prevention",
            f"{row['name']} memory "
            + (
                "stayed lower after a restart"
                if worked
                else "did not fall enough after a restart"
            ),
            detail
            + (
                " Harbor will not restart it for this reason again for two weeks."
                if stopped
                else ""
            ),
            "Info" if worked else "Failed",
            now=now,
        )
        q.save()


def memory_checks(q, now):
    """Show active and recently settled checks without exposing container IDs."""
    with q.lock:
        checks = list(q.refresh_holds.values())
        for key, row in q.state.get("fixes", {}).items():
            if not key.startswith("leak:") or not row.get("name"):
                continue
            due = row.get("check")
            if not due and (not row.get("verdict") or now - row["at"] > FORGET):
                continue
            checks.append(
                {
                    "name": row["name"],
                    "status": "Scheduled"
                    if due and now < due
                    else "Checking"
                    if due
                    else row["verdict"],
                    "detail": row.get(
                        "detail",
                        "Checking whether memory use stays lower after the restart.",
                    ),
                    "due": due,
                    "deadline": due + GRACE if due else None,
                }
            )
        return checks


def run(q, engine, history, leaks, ready, now=None, inventory=None, needs=None):
    now = time.time() if now is None else now
    settle_refresh(q, now, inventory)
    with q.lock:
        incidents.observe(q, inventory, now, needs)
        settle_load(q, now)
        if q.state.get("paused") or not q.state.get("prevent"):
            q.refresh_holds = {}
            q.hold_until = 0
            return
        if not incidents.plan(q, inventory, now, needs):
            ease_load(q, now, history)
    refresh_service(q, engine, leaks, now, ready)
