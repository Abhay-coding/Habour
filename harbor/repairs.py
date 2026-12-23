"""Persistent memory of automatic repairs and whether they lasted."""

import json
import math
from statistics import median

from harbor import learning, trends

DAY = 86400
KEEP = 365 * DAY
RETURNED = 7 * DAY  # The same problem within a week means the repair was temporary.
OBSERVE = (300, 900, 3600)
# A lesson can only make Harbor more careful. It never adds attempts or permission.
CAUTIOUS = 0.34
ALONE = "Recovered without a restart"
BY_HARBOR = ("Restarted the app", "Restarted while idle")
RESTART_LIMIT = 3
RESTART_WINDOW = 600
WAITING = "Waiting for the server restart limit to clear"


def tables(db):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS restart_attempts(at REAL NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS repairs(id INTEGER PRIMARY KEY, at INTEGER,"
            " name TEXT, problem TEXT, conditions TEXT, action TEXT, attempts INTEGER,"
            " outcome TEXT, ended INTEGER, returned INTEGER)"
        )
        # Preserve old records for the dashboard. They cannot identify a container.
        columns = {row[1] for row in db.execute("PRAGMA table_info(repairs)")}
        if "target" not in columns:
            db.execute("ALTER TABLE repairs ADD COLUMN target TEXT")
        if "excluded" not in columns:
            db.execute("ALTER TABLE repairs ADD COLUMN excluded INTEGER DEFAULT 0")


def invalidate_refresh(q, target):
    """A later intervention makes the earlier memory comparison inconclusive."""
    for key, row in q.state.get("fixes", {}).items():
        if key.startswith("leak:") and row.get("check") and row.get("target") == target:
            row["intervened"] = True


def reserve_restart(q, target, now, *, preventive=False):
    """Commit the attempt before Docker runs, even if its reply is lost."""
    with q.lock, q.db:
        if q.state.get("paused"):
            return "Automation is paused"
        if target not in q.state["rules"]:
            return "Recovery is no longer approved"
        # A clock correction must neither free slots nor lock them indefinitely.
        q.db.execute("UPDATE restart_attempts SET at=? WHERE at>?", (now, now))
        q.db.execute(
            "DELETE FROM restart_attempts WHERE at<=?", (now - RESTART_WINDOW,)
        )
        used = q.db.execute("SELECT count(*) FROM restart_attempts").fetchone()[0]
        # Keep the last slot for a failure rather than idle maintenance.
        if used >= RESTART_LIMIT - int(preventive):
            return WAITING
        q.db.execute("INSERT INTO restart_attempts(at) VALUES (?)", (now,))
        invalidate_refresh(q, target)
    return None


def restart_budget(q, now):
    """Expose only the current window and apps actually waiting for a slot."""
    with q.lock:
        used, first = q.db.execute(
            "SELECT count(*), min(at) FROM restart_attempts WHERE at>?",
            (now - RESTART_WINDOW,),
        ).fetchone()
        return {
            "used": used,
            "limit": RESTART_LIMIT,
            "minutes": RESTART_WINDOW // 60,
            "availableAt": math.ceil(min(first, now) + RESTART_WINDOW)
            if used >= RESTART_LIMIT
            else None,
            "waiting": [
                rule.get("name", "App")
                for rule in q.state["rules"].values()
                if rule.get("status") == WAITING
            ],
        }


def kind(diagnosis):
    """Group a diagnosis without details that differ on every failure."""
    if "out-of-memory" in diagnosis:
        return "Out of memory"
    if "health check" in diagnosis:
        return "Failed health check"
    if "Unexpected exit" in diagnosis:
        return "Unexpected exit"
    return diagnosis[:80] or "Unknown"


def begin(q, now, name, problem, action, conditions=(), attempts=0, *, target=None):
    """Open one record and mark an earlier repair of the same problem as temporary."""
    with q.lock, q.db:
        q.db.execute(
            "UPDATE repairs SET returned=?, excluded=MAX(excluded, ?) "
            "WHERE name=? AND problem=? AND returned IS NULL"
            " AND target IS ? AND outcome='Verified' AND ended<=? AND ended>=?",
            (
                int(now),
                int(bool(q.state.get("learningPaused"))),
                name,
                problem,
                target,
                now,
                now - RETURNED,
            ),
        )
        row = q.db.execute(
            "INSERT INTO repairs(at,name,problem,conditions,action,attempts,outcome,target)"
            " VALUES (?,?,?,?,?,?,'Checking',?)",
            (
                int(now),
                name,
                problem,
                json.dumps(sorted(conditions)),
                action,
                attempts,
                target,
            ),
        ).lastrowid
        q.db.execute("DELETE FROM repairs WHERE at<?", (now - KEEP,))
        return row


def finish(q, key, now, outcome, attempts=None, action=None):
    """Close a record once. An outcome is written only after it was observed."""
    with q.lock, q.db:
        q.db.execute(
            "UPDATE repairs SET outcome=?, ended=?, attempts=COALESCE(?,attempts),"
            " action=COALESCE(?,action) WHERE id=? AND outcome='Checking'",
            (outcome, int(now), attempts, action, key),
        )


def rows(q, now, days=90, *, scoped=False):
    with q.lock:
        extra = ",target,excluded" if scoped else ""
        cursor = q.db.execute(
            f"SELECT id,at,name,problem,conditions,action,attempts,outcome,ended,returned{extra}"
            " FROM repairs WHERE at>? AND at<=? ORDER BY at DESC, id DESC",
            (now - days * DAY, now),
        )
        names = [c[0] for c in cursor.description]
        return [dict(zip(names, row), conditions=json.loads(row[4])) for row in cursor]


def follow(q, target, rule, now):
    """Mirror one app's recovery report into the memory."""
    report = rule.get("report")
    if not report or not report.get("diagnosis"):
        return
    name = rule.get("name", target)
    if not report.get("memory"):
        if report.get("resolved"):
            return
        report["memory"] = begin(
            q,
            report["started"],
            name,
            kind(report["diagnosis"]),
            "Watched only",
            trends.conditions(q, now),
            target=target,
        )
    if report.get("closed"):
        return
    if not report.get("excluded") and any(
        report.get(k)
        for k in ("learningOff", "owner", "interrupted", "paused", "blocker")
    ):
        with q.lock, q.db:
            q.db.execute(
                "UPDATE repairs SET excluded=1 WHERE id=?", (report["memory"],)
            )
        report["excluded"] = True
    action = (
        "Fixed by you"
        if report.get("owner")
        else "Restarted the app"
        if report["attempts"]
        else "Restored processor priority"
        if report.get("priorityRestored")
        else ALONE
    )
    if report.get("resolved"):
        report["closed"] = True
        finish(
            q,
            report["memory"],
            report["resolved"],
            "Verified",
            report["attempts"],
            action,
        )
    elif report.get("paused") or rule.get("status") in (
        "Retry limit reached",
        "Hourly restart limit reached",
    ):
        report["closed"] = True
        tried = report["attempts"] > 0
        finish(
            q,
            report["memory"],
            now,
            "Failed" if tried else "Held",
            report["attempts"],
            "Restarted the app" if tried else "Left for you to review",
        )


def abandon(q, now):
    """A record nobody finished within a day has an unknown outcome."""
    with q.lock, q.db:
        q.db.execute(
            "UPDATE repairs SET outcome='Unknown', ended=? WHERE outcome='Checking' AND at<?",
            (int(now), now - 2 * DAY),
        )


def lessons(q, now, rules=None):
    """Only identified, eligible repairs may change an active app's retry plan."""
    groups = {}
    if rules is not None:
        if q.state.get("learningPaused"):
            return []
        targets = {}
        for target, rule in rules.items():
            name = rule.get("name", target)
            targets[name] = target if name not in targets else None
    for row in rows(q, now, 90, scoped=rules is not None):
        if rules is not None and (
            not row["target"]
            or targets.get(row["name"]) != row["target"]
            or row["excluded"]
            or learning.skipped(q.state.get("learning", {}), row["at"])
        ):
            continue
        if row["outcome"] not in ("Verified", "Failed"):
            continue
        groups.setdefault((row["name"], row["problem"], row["action"]), []).append(row)
    result = []
    for (name, problem, action), items in groups.items():
        lasted = sum(r["outcome"] == "Verified" and not r["returned"] for r in items)
        gaps = [r["returned"] - r["ended"] for r in items if r["returned"]]
        result.append(
            dict(
                name=name,
                problem=problem,
                action=action,
                tries=len(items),
                lasted=lasted,
                mature=sum(
                    r["outcome"] == "Verified"
                    and not r["returned"]
                    and r["ended"] <= now - RETURNED
                    for r in items
                ),
                temporary=len(gaps),
                failed=sum(r["outcome"] == "Failed" for r in items),
                returns=round(median(gaps) / 3600, 1) if gaps else None,
                last=items[0]["at"],
            )
        )
    return sorted(result, key=lambda r: (-r["tries"], r["name"]))


def advice(q, name, diagnosis, now, known=None):
    """Turn past outcomes into a stricter plan for the next restart."""
    problem = kind(diagnosis)
    found = [
        r
        for r in (lessons(q, now) if known is None else known)
        if r["name"] == name and r["problem"] == problem
    ]
    restart = next((r for r in found if r["action"] == "Restarted the app"), None)
    if (
        restart
        and restart["tries"] >= 3
        and restart["lasted"] / restart["tries"] < CAUTIOUS
    ):
        return dict(
            limit=1,
            text=f"Restarting helped {restart['lasted']} of {restart['tries']} times, so Harbor tries once.",
        )
    return {}


def totals(q, now, days=30):
    chosen = [r for r in rows(q, now, days) if r["action"] in BY_HARBOR]
    done = [r for r in chosen if r["outcome"] in ("Verified", "Failed")]
    good = sum(r["outcome"] == "Verified" and not r["returned"] for r in done)
    times = [r["ended"] - r["at"] for r in done if r["outcome"] == "Verified"]
    return dict(
        tries=len(done),
        successful=good,
        temporary=sum(bool(r["returned"]) for r in done),
        unsuccessful=sum(r["outcome"] == "Failed" for r in done),
        checking=sum(r["outcome"] == "Checking" for r in chosen),
        rate=round(100 * good / len(done)) if len(done) >= 3 else None,
        minutes=round(median(times) / 60, 1) if times else None,
    )
