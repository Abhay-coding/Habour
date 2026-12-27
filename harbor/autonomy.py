"""One place to see, steer and pause everything Harbor does on its own."""

import json
import threading
import time

from flask import abort, jsonify, request
from werkzeug.exceptions import HTTPException

from harbor import (
    backup,
    causes,
    chains,
    coordination,
    demand,
    energy,
    habits,
    health,
    learning,
    longevity,
    points,
    predictive,
    prevention,
    protect,
    quiet,
    recovery,
    orchestration,
    repairs,
    resources,
    trends,
    watchdog,
)
from harbor import incidents as incident_plan
from harbor.engine import docker
from harbor.updates import Rejected, Updater

DAY = 86400
# Key, saved field, default, label and description for each switch.
SWITCHES = (
    (
        "care",
        "care",
        True,
        "Self-healing",
        "Retry stalled work and restart Harbor after a crash.",
    ),
    (
        "predictive",
        "predictive",
        True,
        "Smart scheduling",
        "Learn quiet hours and keep heavy work out of busy ones.",
    ),
    (
        "index",
        "dailyIndex",
        False,
        "Daily search refresh",
        "Update the file index once a day while idle.",
    ),
    (
        "cleanup",
        "cleanCache",
        True,
        "Playback cleanup",
        "Remove unused converted copies. Originals are never touched.",
    ),
    (
        "drills",
        "drills",
        True,
        "Recovery drills",
        "Rehearse a restore every week in a temporary folder.",
    ),
    (
        "prevent",
        "prevent",
        False,
        "Prevent failures",
        "Hold Harbor’s own work before a known problem repeats. Restart approved apps that leak memory.",
    ),
    (
        "energy",
        "energy",
        True,
        "Energy saving",
        "Prefer lower-power computers for video work.",
    ),
)
# Low-urgency findings wait for a summary when the phone has one.
SOFT = (
    "predicted-load",
    "unusual-",
    "slow-",
    "leak-",
    "unstable-",
    "excess-",
    "wear-",
    "copies",
)
CRITICAL = (
    "care-storage",
    "care-heat",
    "care-low",
    "disk-health",
    "disk",
    "backup-recheck",
    "update",
    "drill",
    "guard",
)

# Where the owner changes the rule behind each kind of decision.
POLICIES = {
    "Prevention": ("switches", "Automations"),
    "Scheduling": ("switches", "Automations"),
    "Maintenance": ("switches", "Automations"),
    "Playback": ("switches", "Automations"),
    "Resources": ("resources", "Resources"),
    "Devices": ("resources", "Resources"),
    "Protection": ("protection", "Data protection"),
    "Recovery": ("recovery", "Recovery"),
    "Update": ("updates", "Updates"),
    "Repair": ("repairs", "Repairs"),
}


def critical(key):
    return key in CRITICAL


def soft(key):
    return key.startswith(SOFT)


def switches(q):
    return [
        dict(key=key, label=label, text=text, on=bool(q.state.get(field, default)))
        for key, field, default, label, text in SWITCHES
    ]


def switch(q, key, enabled):
    """Apply one automation choice with the same effects from every screen."""
    row = next((s for s in SWITCHES if s[0] == key), None)
    if not row or type(enabled) is not bool:
        abort(400, "Unknown automation.")
    with q.lock:
        q.state[row[1]] = enabled
        if key in ("care", "predictive") and not enabled:
            q.demand = None
        if key in ("prevent", "predictive") and not enabled:
            incident_plan.cancel(q, time.time())
        if key == "predictive":
            q.plan_at = q.idle_at = q.window_end = None
            if not enabled:
                q.state.get("learning", {}).pop("pending", None)
                q.reserve_until = 0
            q.cleanup_wait = None
        if key == "index" and not enabled:
            for job in q.jobs:
                if job.get("routine") and job["state"] in (
                    "Running",
                    "Queued",
                    "Waiting",
                ):
                    q.control(job["id"], "cancel")
        if key == "prevent" and not enabled:
            q.hold_until = 0
        q.save(row[3] + (" turned on" if enabled else " turned off"))


def pause(q, enabled):
    if type(enabled) is not bool:
        abort(400)
    with q.lock:
        if bool(q.state.get("paused")) == enabled:
            return
        if enabled:
            q.state["paused"] = int(time.time())
            incident_plan.cancel(q, time.time())
            q.demand = None
            q.reserve_until = q.hold_until = q.draining = 0
            q.close_window()
            q.pool.expire(time.time())
        else:
            q.state["paused"] = None
        text = "Automation paused" if enabled else "Automation resumed"
        q.save(text)
        q.explain(
            "Owner",
            text,
            "Harbor will watch and warn, but not act."
            if enabled
            else "Live safety checks run before any waiting work starts.",
            "Info",
        )


def timeline(q, base, limit=60, now=None):
    now = time.time() if now is None else now
    with q.lock:
        rows = [
            dict(zip(("at", "area", "title", "why", "result", "action"), row))
            for row in q.db.execute(
                "SELECT at,area,title,why,result,action FROM journal"
                " ORDER BY at DESC, id DESC LIMIT ?",
                (limit,),
            )
        ]
    for row in rows:
        row["policy"] = POLICIES.get(row["area"], (None, None))[0]
    for item in watchdog.history(base):
        title = item["text"].removeprefix("Watchdog · ")
        rows.append(
            dict(
                at=item["at"],
                area="Watchdog",
                title=title[:1].upper() + title[1:],
                why="On Windows, Harbor checks its own dashboard every ten seconds.",
                result="Failed" if "limit" in title or "failed" in title else "Done",
            )
        )
    return sorted(rows, key=lambda r: -r["at"])[:limit]


def crashes_recovered(base, now, days):
    return sum(
        "dashboard verified" in item["text"] and now - item["at"] < days * DAY
        for item in watchdog.history(base)
    )


def reliability(month, view):
    """Start at 100 and subtract observed problems. Unknowns never cost points."""
    if month["online"] is None:
        return dict(score=None, reasons=["Needs about an hour of readings"])
    losses = []

    def lose(points_lost, text):
        if points_lost >= 1:
            losses.append((round(points_lost), text))

    lose(min(25, (100 - month["online"]) / 2), f"Online {month['online']}% of the time")
    lose(min(20, month["crashes"] * 5), f"Harbor crashed {month['crashes']} times")
    lose(
        min(15, month["interruptions"] * 2),
        f"Power or sleep interrupted Harbor {month['interruptions']} times",
    )
    open_failures = max(0, month["failures"] - month["recovered"])
    lose(
        min(10, open_failures * 2),
        f"{open_failures} app failures without a verified automatic recovery",
    )
    lose(min(20, 10 * len(view["services"])), "An app is becoming less stable")
    lose(min(10, 5 * len(view["signals"])), "Resource use is outside its usual range")
    lose(min(20, 5 * len(view["gaps"])), "Some recovery points are missing or old")
    if view["drill"] and view["drill"]["result"] == "Failed":
        lose(15, "The last recovery drill failed")
    losses.sort(reverse=True)
    return dict(
        score=max(0, 100 - sum(v for v, _ in losses)),
        reasons=[f"{text} · −{value}" for value, text in losses],
    )


def autonomy(month):
    handled = month["auto"] + month["manual"]
    if handled < 5:
        return dict(
            score=None, reasons=[f"Learning · {handled} of 5 recorded actions so far"]
        )
    return dict(
        score=round(100 * month["auto"] / handled),
        reasons=[
            f"{month['auto']} handled automatically · {month['manual']} by you, in 30 days"
        ],
    )


def schedule(q, base, updater, now):
    """List recurring care with its next time and the reason it waits."""
    with q.lock:
        state = q.state
        paused = bool(state.get("paused"))
        plan = q.maintenance_plan(now)
        window = plan.get("window")
        index = state.get("dailyIndex", False)
        latest = max(state["indexed"], state.get("lastDailyIndex", 0))
        rows = [
            dict(
                key="index",
                name="Search refresh",
                on=index,
                due=latest + DAY if index else None,
                status=q.index_status if index else "Off",
                seconds=coordination.estimate(state.get("durations", {}), "index"),
            ),
            dict(
                key="cleanup",
                name="Playback cleanup",
                on=state.get("cleanCache", True),
                due=q.next_cleanup or None,
                status=plan["status"] if state.get("cleanCache", True) else "Off",
            ),
        ]
        drills = state.get("drills", True)
        drilling = q.drilling
    report = points.last_drill(base)
    rows.append(
        dict(
            key="drills",
            name="Recovery drill",
            on=drills,
            due=points.drill_due(base, now) or None,
            status="Running"
            if drilling
            else "Off"
            if not drills
            else "Last " + report["result"].lower()
            if report
            else "Waiting for the first idle window",
        )
    )
    check = backup.schedule_status(base, now)
    configured = backup.status(base)["status"] != "Not configured"
    rows.append(
        dict(
            key="backup",
            name="Backup check",
            on=configured,
            due=check.get("due") or None,
            status=check["status"] if configured else "Backup not set up",
        )
    )
    update = updater.view()
    rows.append(
        dict(
            key="update",
            name="Harbor update",
            on=update["policy"] != "manual",
            due=None,
            status=update["stage"]
            or update["waiting"]
            or (update["available"] or {}).get("version")
            or ("Up to date" if update["checked"] else "Not checked"),
        )
    )
    for row in rows:
        if paused and row["on"]:
            row["status"] = "Paused"
            row["due"] = None
        elif row["due"] and row["due"] <= now:
            # Overdue work starts in the next idle window rather than at once.
            row["due"] = int(window) if window and window > now else None
            row["soon"] = True
    return rows


def forget(q):
    """Start learning again. Old readings stay for the charts but teach nothing."""
    with q.lock:
        q.state["learning"] = {"reset": time.time()}
        if q.state.get("learningPaused"):
            q.state["learningPaused"] = int(time.time())
        with q.db:
            q.db.execute("DELETE FROM habits")
        q.known = {}
        q.pace.reset()
        q.demand = None
        q.plan_at = q.idle_at = q.window_end = None
        q.reserve_until = 0
        q.save("Usage predictions reset")


def confidence(feedback, days):
    """Describe how far predictions can be trusted, from checked results only."""
    checked = feedback["hits"] + feedback["misses"]
    if checked < 5:
        return dict(
            level="Not enough data",
            score=None,
            text=f"{checked} of 5 predictions checked. {days} days observed.",
        )
    score = feedback["accuracy"]
    level = (
        "High" if checked >= 15 and score >= 80 else "Medium" if score >= 60 else "Low"
    )
    return dict(
        level=level,
        score=score,
        text=f"{feedback['hits']} of {checked} checked predictions came true in 14 days.",
    )


def adjusted(q, feedback, now):
    """Say what learning changed in Harbor's behaviour, with the evidence."""
    rows = []
    if feedback["muted"]:
        rows.append(
            f"Stopped reserving time for {feedback['muted']} pattern"
            f"{'s' * (feedback['muted'] != 1)} that did not happen twice in a row."
        )
    if q.reserve_until > now:
        rows.append(
            "Keeps the server free now for an activity that is usual at this time."
        )
    if q.ahead:
        rows.append(q.ahead + ", so background work runs gently.")
    if q.warm:
        rows.append("Runs background work gently because idle temperatures rose.")
    for w in q.pool.workers.values():
        pace = w.get("pace")
        if pace and not 0.8 <= pace <= 1.25:
            rows.append(
                f"Expects {w['name']} to be {'slower' if pace > 1 else 'faster'} than first estimated."
            )
    for name in sorted(
        {
            r["name"]
            for r in repairs.lessons(q, now, q.state["rules"])
            if r["tries"] >= 3
            and r["lasted"] / r["tries"] < repairs.CAUTIOUS
            and r["action"] == "Restarted the app"
        }
    ):
        rows.append(f"Restarts {name} less often because restarts rarely helped.")
    return rows


def handled(q, now, days=30, limit=30):
    """List automatic actions with an outcome Harbor checked."""
    rows = []
    for r in repairs.rows(q, now, days):
        if r["action"] not in repairs.BY_HARBOR:
            continue
        done = r["outcome"] == "Verified"
        rows.append(
            dict(
                at=r["at"],
                title=f"{r['name']} · {r['problem'].lower()}",
                why="You approved automatic recovery for this app."
                + (
                    " Conditions: " + ", ".join(r["conditions"]) + "."
                    if r["conditions"]
                    else ""
                ),
                action=r["action"]
                + (f" {r['attempts']} times" if r["attempts"] > 1 else ""),
                outcome="It worked, but the problem came back later"
                if r["returned"]
                else "Stable again"
                if done
                else "Did not help"
                if r["outcome"] == "Failed"
                else "Still checking"
                if r["outcome"] == "Checking"
                else "Result unknown",
                ok=False
                if r["returned"] or r["outcome"] == "Failed"
                else True
                if done
                else None,
                policy="repairs",
            )
        )
    with q.lock:
        journal = q.db.execute(
            "SELECT at,area,title,why,result,action FROM journal WHERE at>? AND at<=?"
            " AND result IN ('Done','Failed') AND area NOT IN ('Owner','Prevention')"
            " ORDER BY at DESC, id DESC LIMIT ?",
            (now - days * DAY, now, limit),
        ).fetchall()
    for at, area, title, why, result, action in journal:
        rows.append(
            dict(
                at=at,
                title=title,
                why=why,
                action=action or title,
                outcome="Done" if result == "Done" else "Failed",
                ok=result == "Done",
                policy=POLICIES.get(area, (None, None))[0],
            )
        )
    return sorted(rows, key=lambda r: -r["at"])[:limit]


def measures(q, base, rows, now, days=30):
    """Reliability figures from recorded events. Missing evidence stays empty."""
    month = trends.report(rows, now, days)
    oldest = trends.key(now - (days - 1) * DAY)
    chosen = [r for r in rows if r["date"] >= oldest]
    hours = sum(r["stats"]["samples"] for r in chosen if r["stats"]) / 12
    broken = month["failures"] + month["crashes"]
    counted = {
        k: trends.total(chosen, k)
        for k in ("alerts", "unnecessary", "stalls", "missed")
    }
    checks = [c for c in q.state.get("checks", []) if 0 <= now - c["at"] < 90 * DAY]
    drills = [d for d in points.drills(base) if 0 <= now - d["at"] < 90 * DAY]
    tally = repairs.totals(q, now, days)
    used = q.me.cpu_times()
    awake = max(1, now - q.session)
    return dict(
        hours=round(hours),
        betweenFailures=round(hours / broken, 1) if broken and hours >= 24 else None,
        failures=broken,
        recoveryMinutes=tally["minutes"],
        repairRate=tally["rate"],
        manualWeek=round(month["manual"] * 7 * 24 / hours, 1)
        if hours >= 7 * 24
        else None,
        alerts=counted["alerts"],
        falseAlerts=counted["unnecessary"],
        stalls=counted["stalls"],
        missed=counted["missed"],
        backupChecks=dict(passed=sum(c["ok"] for c in checks), total=len(checks)),
        drills=dict(passed=sum(d["ok"] for d in drills), total=len(drills)),
        overhead=round(100 * (used.user + used.system) / awake, 2)
        if awake >= 600
        else None,
        memory=q.me.memory_info().rss // trends.MB,
    )


def waiting(q, updater):
    """Everything that needs the owner's decision, for the dashboard and phones."""
    update = updater.view()  # Before the queue lock: the updater takes both in this order.
    rows = []
    offer = update["available"]
    if offer and update["policy"] == "scheduled" and not update["approved"]:
        rows.append(
            dict(
                kind="update",
                title=f"Install Harbor {offer['version']}",
                text="Installs in the next quiet time after your approval",
                sha256=offer.get("sha256"),
            )
        )
    with q.lock:
        guard = q.state.get("guard")
        jobs = [(j["id"], j["kind"]) for j in q.jobs if j["state"] == "Suggested"]
    if guard:
        rows.insert(
            0,
            dict(
                kind="guard",
                title="Check your files"
                if guard.get("unknown")
                else "Review many file changes",
                text=protect.describe(guard),
            ),
        )
    return rows + [
        dict(
            kind="job",
            id=key,
            title="Refresh the search index" if kind == "index" else "Prepare a video",
            text="Runs when the server has capacity",
        )
        for key, kind in jobs
    ]


def insight(q, now):
    feedback = learning.summary(q.state.get("learning", {}), now)
    habit = habits.summary(q, now)
    return dict(
        **habit,
        confidence=confidence(feedback, habit["days"]),
        adjusted=adjusted(q, feedback, now),
    )


def extended(q, base, engine, rows, history, now, gaps_report):
    """The slower-changing sections of the full dashboard."""
    apps = resources.apps(q, now)
    limit = q.state["prefs"]["temperature"]
    hardware = q.maintenance_plan(now, history).get("trends") or dict(
        disk=predictive.trend("Smart scheduling is off")
    )
    chosen = q.state.get("background", {})
    names = {i["id"]: i for i in apps}
    return dict(
        learned=insight(q, now),
        handled=handled(q, now),
        causes=q.causes,
        repairs=dict(
            strategies=[
                plan
                for rule in q.state["rules"].values()
                if (plan := recovery.strategy_status(rule))
            ],
            chains=chains.summary(q.state["rules"], now, q.state.get("paused")),
            pressure=causes.pressure_status(q.state["rules"]),
            priorityChecks=resources.priority_checks(q, now),
            forecast=incident_plan.summary(q, now),
            cooldowns=incident_plan.resting(q, now),
            memoryChecks=prevention.memory_checks(q, now),
            budget=repairs.restart_budget(q, now),
            coordination=orchestration.summary(q.state, now),
            dependencies=[
                hold
                for rule in q.state["rules"].values()
                if (hold := recovery.dependency_status(rule, now))
            ],
            waiting=[
                wait
                for rule in q.state["rules"].values()
                if (wait := recovery.pending_wait(rule, now))
            ],
            watching=[
                progress
                for rule in q.state["rules"].values()
                if (progress := recovery.verification(rule, now))
            ],
            totals=repairs.totals(q, now),
            lessons=repairs.lessons(q, now)[:12],
            observe=q.state.get("observe", 300),
            choices=list(repairs.OBSERVE),
        ),
        longevity=longevity.overview(rows, history, hardware, now, limit),
        energy=energy.overview(q, rows, apps, now),
        resources=dict(
            host=resources.allocation(q, now),
            ahead=q.ahead,
            demand=demand.current(q, now),
            demandResult=demand.feedback(q, now),
            indexing=q.pace.summary(q),
            apps=[
                dict(
                    i,
                    background=i["id"] in chosen and not chosen[i["id"]].get("remove"),
                    lowered=bool(chosen.get(i["id"], {}).get("since")),
                )
                for i in apps
            ],
            other=[
                dict(id=k, name=v["name"], background=True)
                for k, v in chosen.items()
                if k not in names and not v.get("remove")
            ],
            unused=resources.unused(apps, now),
            devices=q.pool.listing(),
        ),
        protection=dict(
            readiness=protect.readiness(q, base, engine, gaps_report, now),
            guard=q.state.get("guard"),
            copies=protect.growth(rows, q.metrics.get("capacity")),
            paths=q.state.get("drillPaths", []),
        ),
        measures=measures(q, base, rows, now),
    )


def overview(q, base, engine, updater, now=None, brief=False):
    now = time.time() if now is None else now
    history = q.history()
    rows = trends.daily(q)
    month = trends.report(rows, now, 30)
    month["auto"] += crashes_recovered(base, now, 30)
    with q.lock:
        failures = list(q.state.get("failures", []))
        prefs = q.state["prefs"]
        paused = q.state.get("paused")
        jobs = {f["name"]: f for f in q.state.get("fixes", {}).values() if "name" in f}
        gave_up = sorted(
            name
            for name, f in jobs.items()
            if f.get("strikes", 0) >= prevention.STRIKES
        )
    unstable = trends.unstable(failures, now)
    leaks = trends.service_leaks(q, now)
    services = [
        dict(
            name=name,
            text=f"Failed {row['week']} times this week. Usually {row['usual']:g} per week.",
        )
        for name, row in unstable.items()
    ] + [
        dict(
            name=leak["name"],
            text=f"Memory grew steadily from {leak['start'] // trends.MB} MB to {leak['end'] // trends.MB} MB.",
        )
        for leak in leaks.values()
    ]
    signals = findings(history, now)
    drill = points.last_drill(base)
    gaps = points.gaps(base, engine, backup.status(base), now)
    context = dict(services=services, signals=signals, gaps=gaps, drill=drill)
    result = dict(
        at=int(now),
        paused=paused,
        reliability=reliability(month, context),
        autonomy=autonomy(month),
        prevented=month["prevented"],
        resolved=month["recovered"] + crashes_recovered(base, now, 30),
        savedWh=month["savedWh"],
        switches=switches(q),
        schedule=schedule(q, base, updater, now),
        timeline=timeline(q, base, 5 if brief else 60, now),
    )
    if brief:
        result["update"] = {
            k: v
            for k, v in updater.view().items()
            if k in ("version", "policy", "available", "blocked", "support", "waiting")
        }
        result["pending"] = waiting(q, updater)
        with q.lock:
            feedback = learning.summary(q.state.get("learning", {}), now)
            result.update(
                learningPaused=q.state.get("learningPaused"),
                profile=q.state.get("profile", "balanced"),
                profiles=[
                    dict(key=k, label=v["label"]) for k, v in energy.PROFILES.items()
                ],
                causes=[
                    {k: c[k] for k in ("title", "confidence", "why", "action")}
                    for c in q.causes[:3]
                ],
                confidence=confidence(feedback, len(rows)),
                energyWeek=energy.period(rows, energy.settings(q.state), now, 7),
                currency=energy.settings(q.state)["currency"],
                hardware=q.wear,
            )
        return result
    saved = points.points(base)
    result["pending"] = waiting(q, updater)
    result.update(extended(q, base, engine, rows, history, now, backup.status(base)))
    result.update(
        reports=[trends.report(rows, now, d) for d in (7, 30, 90)],
        services=services,
        signals=signals,
        patterns=[x["text"] for x in trends.links(failures, history, prefs)],
        gaveUp=gave_up,
        gaps=gaps,
        drill=drill,
        point=dict(at=saved[0]["at"], count=len(saved)) if saved else None,
        recovered=q.recovered,
        update=updater.view(),
    )
    return result


def findings(history, now):
    signals = list(trends.unusual(history, now))
    if slow := trends.slower(history, now):
        signals.append(
            f"Saving data takes {slow['after']} ms. It used to take {slow['before']} ms. Check the drive."
        )
    if leak := trends.own_leak(history, now):
        signals.append(
            f"Harbor’s own memory grew from {leak['start'] // trends.MB} MB to {leak['end'] // trends.MB} MB. Restart it when convenient."
        )
    return signals


def sample_services(q, inventory, now):
    """Read memory for managed apps only, at most every five minutes."""
    managed = {
        c["id"]: c["name"]
        for p in inventory["projects"]
        for c in p["containers"]
        if c.get("state") == "running"
    }
    if not managed or now - q.service_sample < 300:
        return
    q.service_sample = now
    rows, moved = [], []
    for line in docker(
        "stats",
        "--no-stream",
        "--no-trunc",
        "--format",
        "{{json .}}",
        *managed,
        timeout=20,
    ).splitlines():
        item = json.loads(line)
        used = resources.size(item["MemUsage"].split("/")[0])
        if item["ID"] in managed and used is not None:
            rows.append(
                (
                    int(now),
                    item["ID"],
                    managed[item["ID"]],
                    used,
                    float(item["CPUPerc"].rstrip("%")),
                )
            )
            moved.append(
                (
                    int(now),
                    item["ID"],
                    resources.both(item.get("NetIO", "")),
                    resources.both(item.get("BlockIO", "")),
                )
            )
    with q.lock, q.db:
        q.db.executemany("INSERT OR REPLACE INTO services VALUES (?,?,?,?,?)", rows)
        q.db.executemany("INSERT OR REPLACE INTO traffic VALUES (?,?,?,?)", moved)
        for table in ("services", "traffic"):
            q.db.execute(f"DELETE FROM {table} WHERE at < ?", (now - 14 * DAY,))


# A trusted phone may steer automation. Rules that shape it stay on the dashboard.
PHONE = (
    "pause",
    "switch",
    "policy",
    "check",
    "approve",
    "install",
    "drill",
    "recovered",
    "allow",
    "learning",
    "profile",
    "reviewed",
)


class Autopilot:
    """Runs from the server monitor. A closed dashboard changes nothing."""

    def __init__(self, app, q, base, engine, library):
        self.app, self.q, self.base = app, q, base
        self.engine, self.library = engine, library
        self.updater = Updater(base, q, app)
        self.thread = None
        self.retry = 0
        self.leaks = {}
        self.rolled = 0
        self.signals = []
        self.excess = []
        self.copies = None
        self.studied = None
        self.watcher = protect.Watcher()
        self.balancer = resources.Balancer()

    def study(self, history, now, ready):
        """Refresh slow-changing knowledge. Everything here is read-only."""
        q = self.q
        today = {}
        worn = [
            d["wear"]
            for d in (q.disk_report.get("disks") or {}).values()
            if isinstance(d, dict) and type(d.get("wear")) in (int, float)
        ]
        if worn:
            today["wear"] = max(worn)
        # Measuring recovery copies reads many names, so it waits for idle time.
        if ready and self.copies != trends.key(now):
            today["copies"] = protect.footprint(self.base)
            self.copies = trends.key(now)
        trends.roll(q, history, now, today)
        hour = int(now // 3600)
        if self.studied != hour:
            self.studied = hour
            if not q.state.get("learningPaused"):
                habits.roll(q, history, now)
                q.known = habits.patterns(habits.load(q), now)
            repairs.abandon(q, now)
            self.note_missed(now)
            rows, limit = trends.daily(q), q.state["prefs"]["temperature"]
            found = [
                longevity.cooling(rows, now, limit),
                longevity.heat(rows, now),
                longevity.storage(rows, now),
            ]
            q.wear = [
                {k: i[k] for k in ("key", "name", "status", "text", "advice")}
                for i in found
                if i["status"] in (longevity.WATCH, longevity.ACT)
            ]
            q.warm = any(i["key"] == "cooling" for i in q.wear)
            copies = protect.growth(rows, q.metrics.get("capacity"))
            q.crowded = copies["text"] if copies["warning"] else ""
        q.ahead = resources.ahead(history, q.state["prefs"], now)
        self.excess = [i for i in resources.apps(q, now) if i["excess"]]

    def note_missed(self, now):
        """Count care that found no idle window in time, once a day for each kind."""
        q, late = self.q, 0
        due = points.drill_due(self.base, now)
        late += bool(q.state.get("drills", True) and due and now - due > 3 * DAY)
        latest = max(q.state["indexed"], q.state.get("lastDailyIndex", 0))
        late += bool(q.state.get("dailyIndex") and latest and now - latest > 3 * DAY)
        with q.lock:
            row = quiet.bump(q.state, now)
            if late > row.get("missed", 0):
                row["missed"] = late
                q.save()

    def before(self, now, ready, problems):
        """Work that does not need Docker."""
        q = self.q
        if now - self.rolled >= 300 or self.rolled > now:
            history = q.history()
            self.study(history, now, ready)
            self.signals = findings(history, now)
            self.leaks = trends.service_leaks(q, now)
            self.rolled = now
        for index, text in enumerate(self.signals):
            problems[f"unusual-{index}"] = text
        with q.lock:
            for name, row in trends.unstable(q.state.get("failures", []), now).items():
                problems["unstable-" + name] = (
                    f"{name} is becoming less stable · {row['week']} failures this week"
                )
        for target, leak in self.leaks.items():
            problems["leak-" + target] = f"{leak['name']} memory keeps growing"
        for item in self.excess:
            problems["excess-" + item["id"]] = f"{item['name']} · {item['excess']}"
        for item in q.wear:
            problems["wear-" + item["key"]] = f"{item['name']} · {item['text']}"
        if q.crowded:
            problems["copies"] = q.crowded
        self.watcher.step(q, now)
        protect.note_check(q, backup.status(self.base), now)
        if q.state.get("guard"):
            problems["guard"] = (
                "Settings were damaged"
                if q.state["guard"].get("unknown")
                else "Many files changed at once"
            ) + " · folder sync and cleanup are paused until you review"
        report = points.last_drill(self.base)
        if report and report["result"] == "Failed":
            failed = next(s for s in report["steps"] if s["ok"] is False)
            problems["drill"] = (
                f"Recovery drill failed · {failed['name']}: {failed['text']}"
            )
        if text := self.updater.problem():
            problems["update"] = text
        if q.recovered:
            problems["settings"] = (
                "Settings were restored after file damage. Sign in again on other devices"
            )
        # Keep the last good copy current once this session has proved healthy.
        if now - q.session >= 300 and not q.metrics.get("offline"):
            try:
                points.capture(self.base, "Healthy configuration", now)
            except (OSError, ValueError):
                problems["point"] = "Could not save a settings recovery point"
        if self.drill_ready(now, ready):
            self.start_drill(now)
        self.updater.step(now, ready)

    def drill_ready(self, now, ready):
        return (
            ready
            and self.q.state.get("drills", True)
            and not self.q.state.get("paused")
            and points.points(self.base)
            and now >= points.drill_due(self.base, now)
            and not now < self.retry <= now + 3600
        )

    def start_drill(self, now):
        if self.thread and self.thread.is_alive():
            return False
        # An update restarts the server, so the two never run together.
        with self.q.lock:
            if self.q.drilling or self.q.updating > now:
                return False
            slot = coordination.Slot(self.base)
            if not slot.acquire():
                return False
            self.q.drilling = True

        def run():
            try:
                report = points.drill(self.base, self.library, self.engine, now)
                failed = [s for s in report["steps"] if s["ok"] is False]
                self.q.explain(
                    "Recovery",
                    "Recovery drill " + report["result"].lower(),
                    " · ".join(s["text"] for s in failed or report["steps"]),
                    "Failed" if failed else "Done",
                )
            except Exception as error:
                # Without a saved report the drill would start again every minute.
                self.retry = now + 3600
                self.app.logger.warning("Recovery drill: %s", type(error).__name__)
            finally:
                self.q.drilling = False
                slot.release()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return True

    def after(self, inventory, now, ready, needs=None):
        """Work that follows a Docker check. The engine lock is already free."""
        q = self.q
        for name in trends.observe_services(q, inventory, now):
            with q.lock:
                quiet.bump(q.state, now, failures=1)
                q.save()
        if inventory["online"]:
            try:
                sample_services(q, inventory, now)
            except (HTTPException, ValueError, KeyError) as error:
                self.app.logger.warning("App readings: %s", type(error).__name__)
        with q.lock:
            recovering = orchestration.busy(q.state, inventory, now, time.time())
        ready = ready and not recovering
        prevention.run(q, self.engine, q.history(), self.leaks, ready, now, inventory, needs)
        self.balancer.step(q, self.engine, inventory, now, recovering=recovering)


def register_autonomy(app, q, base, engine, library, owner, incidents=set):
    pilot = app.extensions["autonomy"] = Autopilot(app, q, base, engine, library)
    updater = pilot.updater

    @app.get("/api/v1/autonomy")
    def autonomy_view():
        owner()
        network = app.config["NETWORK"]
        return jsonify(
            **overview(q, base, engine, updater),
            health=health.overview(q, base, network, incidents())["health"],
        )

    @app.post("/api/v1/autonomy")
    def autonomy_change():
        owner()
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        change(q, pilot, data)
        return jsonify(ok=True)


def change(q, pilot, data):
    """Shared by the dashboard and trusted phones."""
    op, updater = data.get("action"), pilot.updater
    try:
        if op == "pause":
            pause(q, data.get("enabled"))
            if data["enabled"]:
                updater.withdraw()
        elif op == "switch":
            switch(q, data.get("key"), data.get("enabled"))
        elif op == "policy":
            updater.policy(data.get("value"))
            q.save("Update policy · " + data["value"])
        elif op == "check":
            updater.start(updater.check, time.time())
        elif op == "approve":
            if updater.state["policy"] == "manual":
                raise Rejected("Choose the scheduled update policy first")
            updater.approve(data.get("sha256"))
            q.save("Harbor update approved")
        elif op == "install":
            updater.install_now(data.get("sha256"))
        elif op == "drill":
            if q.state.get("paused"):
                abort(409, "Resume automation first.")
            if not points.points(pilot.base):
                points.capture(pilot.base, "Before the first drill", time.time())
            if not pilot.start_drill(time.time()):
                abort(409, "Another maintenance job is running. Try again shortly.")
        elif op == "allow":
            with q.lock:
                if q.job(data.get("id"))["state"] != "Suggested":
                    abort(409, "This job no longer needs approval.")
                q.control(data["id"], "resume")
        elif op == "learning":
            if type(data.get("enabled")) is not bool:
                abort(400)
            with q.lock:
                learning.pause(q.state, not data["enabled"], time.time())
                if not data["enabled"]:
                    incident_plan.cancel(q, time.time())
                    q.demand = None
                    q.reserve_until = 0
                q.save("Learning " + ("resumed" if data["enabled"] else "paused"))
        elif op == "reset-learning":
            if data.get("confirm") is not True:
                abort(400)
            forget(q)
        elif op == "energy":
            energy.change(q, data)
        elif op == "profile":
            if str(data.get("value")) not in energy.PROFILES:
                abort(400, "Choose a power profile.")
            with q.lock:
                q.state["profile"] = data["value"]
                q.save("Power profile · " + energy.PROFILES[data["value"]]["label"])
        elif op == "background":
            resources.approve(q, pilot.engine, data.get("id"), data.get("enabled"))
        elif op == "observe":
            if (
                type(data.get("value")) is not int
                or data["value"] not in repairs.OBSERVE
            ):
                abort(400, "Choose an observation time.")
            with q.lock:
                q.state["observe"] = data["value"]
                q.save("Repair observation time updated")
        elif op == "reviewed":
            protect.reviewed(q, time.time())
        elif op == "paths":
            protect.choose(q, pilot.library, data.get("paths"))
        elif op == "recovered":
            with q.lock:
                q.state.pop("recovered", None)
                q.save("Restored settings reviewed")
        else:
            abort(400)
    except Rejected as error:
        abort(409, str(error))
