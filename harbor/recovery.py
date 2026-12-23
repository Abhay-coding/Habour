"""Recovery is scoped to one immutable container ID, never a service name alone."""

import json
import time
from statistics import median

from werkzeug.exceptions import HTTPException

from harbor.engine import docker

BACKOFF = (60, 120, 240)
STABLE = 300
MAX_CHECK_GAP = 180
WINDOW = 3600
COOLING = "Hourly restart limit reached"
EXHAUSTED = "Retry limit reached"
OOM = "Docker reported an out-of-memory kill. Check memory limits and host load."


def inspect(target):
    fields = (
        "{{json .State}}\n{{json .Mounts}}\n{{json .HostConfig.RestartPolicy.Name}}"
    )
    state, mounts, policy = map(
        json.loads,
        docker("inspect", "--format", fields, target, timeout=8).splitlines(),
    )
    return state, mounts, policy


def reliable_crash(target, state, policy):
    # Only act on positively observed failures. Missing event history is ambiguous.
    if policy not in ("", "no") or state.get("ExitCode") in (None, 0, 130, 137, 143):
        return False
    events = docker(
        "events",
        "--since",
        state["StartedAt"],
        "--until",
        str(int(time.time())),
        "--filter",
        "container=" + target,
        "--format",
        "{{.Action}}",
        timeout=8,
    ).splitlines()
    return bool(
        events
        and events[-1] == "die"
        and "start" in events
        and not any(
            action.startswith(("kill", "stop", "pause", "restart")) for action in events
        )
    )


def classification(target):
    state, mounts, policy = inspect(target)
    if state["Status"] == "running":
        status = state.get("Health", {}).get("Status", "healthy")
        flag = {"healthy": "healthy", "unhealthy": "failure"}.get(status, "starting")
    elif state["Status"] == "exited" and reliable_crash(target, state, policy):
        flag = "failure"
    else:
        flag = "held"
    diagnosis = ""
    if state.get("OOMKilled"):
        diagnosis = OOM
    elif flag == "failure" and state["Status"] == "running":
        diagnosis = "Docker health check failed. Check app logs and upstream services."
    elif flag == "failure":
        diagnosis = f"Unexpected exit (code {state['ExitCode']}). Check the app configuration and logs."
    elif flag == "held":
        diagnosis = "Stopped, paused or exit cause unconfirmed. Review before starting manually."
    return flag, mounts, diagnosis


def needed(engine, project, container):
    """Services this one needs, directly or through others."""
    folder = engine.active(project)
    services = json.loads((folder / "compose.json").read_text("utf8"))["services"]
    return upstream(services, container["service"])


def upstream(services, service):
    """Check prerequisites before their consumers, visiting each service once."""
    seen, ordered, stack = set(), [], [(service, False)]
    while stack:
        name, visited = stack.pop()
        if visited:
            if name != service:
                ordered.append(name)
        elif name not in seen:
            seen.add(name)
            stack.append((name, True))
            for dep in (services.get(name) or {}).get("depends_on", []):
                stack.append((dep, False))
    return ordered


def check_dependencies(engine, library, project, container, instances, mounts):
    try:
        library.check()
    except (OSError, HTTPException):
        return "Library drive unavailable · reconnect the original drive"
    current = engine.active(project)
    if not current or current.name != container["project"]:
        return "Active configuration changed"
    doc = json.loads((current / "compose.json").read_text())
    spec = doc["services"].get(container["service"])
    if not spec:
        return "Service missing from configuration"
    for dep in upstream(doc["services"], container["service"]):
        items = [i for i in instances if i["service"] == dep]
        if (
            dep not in doc["services"]
            or not items
            or any(classification(item["id"])[0] != "healthy" for item in items)
        ):
            return f"Dependency {dep} is missing or unhealthy"
    actual = {m["Name"] for m in mounts if m["Type"] == "volume"}
    expected = {current.name + "_" + s.split(":")[0] for s in spec.get("volumes", [])}
    if not expected <= actual:
        return "Expected data volume is not mounted"
    for name in expected:
        docker("volume", "inspect", name, timeout=8)
    return ""


def interrupt(rule):
    rule.pop("dependencyCheck", None)
    report = rule.get("report")
    if report and not report.get("resolved"):
        report["interrupted"] = True
    # A manual stop or an unverifiable interval breaks continuity in both directions.
    for key in ("healthy_since", "verified_at", "due", "resume_at"):
        rule.pop(key, None)


def decide(rule, flag, now, lesson=None, observe=STABLE):
    """Past outcomes may only add delay or remove attempts, never the reverse."""
    lesson = lesson or {}
    limit = min(len(BACKOFF), lesson.get("limit", len(BACKOFF)))
    recent = [at for at in rule.get("restarts", []) if at > now - WINDOW]
    rule["restarts"] = recent
    rule.pop("resume_at", None)
    if flag == "healthy":
        rule.pop("due", None)
        previous = rule.get("verified_at")
        if previous is None or not 0 <= now - previous <= MAX_CHECK_GAP:
            rule["healthy_since"] = now
        rule["verified_at"] = now
        rule.setdefault("healthy_since", now)
        if now - rule["healthy_since"] >= observe:
            rule["attempts"] = 0
        return "Healthy" if not rule["attempts"] else "Verifying stability"
    rule.pop("healthy_since", None)
    rule.pop("verified_at", None)
    if flag != "failure":
        interrupt(rule)
        if flag == "held":
            return "Stopped or paused · manual start required"
        return "Waiting for a health check"
    if rule["attempts"] >= limit:
        return EXHAUSTED
    wait = BACKOFF[rule["attempts"]] * max(1, lesson.get("wait", 1))
    due = rule.setdefault("due", now + wait)
    if len(recent) >= len(BACKOFF):
        rule["resume_at"] = max(due, min(recent) + WINDOW)
        return COOLING
    return "restart" if now >= due else f"Retry in {int(due - now)}s"


REPEATED = "Repeated failure · automatic restarts paused"
DAY = 86400


def incident(rule, diagnosis, now, learned_since=0):
    """Count distinct outages, never monitor polls or individual retry attempts."""
    report = rule.get("report")
    history = rule["history"] = [
        item
        for item in rule.get("history", [])
        if now - 7 * DAY < item["resolved"] <= now
    ]
    if report and report.get("resolved"):
        report = None
    if diagnosis and report is None:
        report = rule["report"] = dict(started=int(now), attempts=0)
    if report:
        if not 0 <= now - report.get("checked", now) <= MAX_CHECK_GAP:
            report["interrupted"] = True
        if (
            diagnosis
            and diagnosis != report.get("diagnosis")
            and not report.get("paused")
        ):
            if report.get("diagnosis"):
                report["interrupted"] = True
                # An exit needs its own retry schedule, not the health-check wait.
                if report.pop("waitPlan", None) and not report["attempts"]:
                    rule.pop("due", None)
            report["diagnosis"] = diagnosis
            week = [item for item in history if item["diagnosis"] == diagnosis]
            report["weekRepairs"] = sum(
                item["attempts"] > 0
                and item.get("started", item["resolved"]) > learned_since
                and not item.get("learningOff")
                for item in week
            )
            matches = [item for item in week if item["resolved"] > now - DAY]
            report["occurrences"] = 1 + len(matches)
            report["priorRepairs"] = sum(item["attempts"] > 0 for item in matches)
        report["checked"] = int(now)
    return report


def choose_strategy(rule, report, learned_since):
    """Count consecutive verified restart repairs followed by the same failure."""
    if report.get("strategy") or report.get("attempts") or report.get("learningOff"):
        return
    next_start = report["started"]
    gaps = []
    for row in reversed(rule["history"]):
        if row["diagnosis"] != report["diagnosis"]:
            continue
        if (
            not row.get("verifiedRestart")
            or row.get("started", 0) <= learned_since
            or not 0 < next_start - row["resolved"] <= 7 * DAY
        ):
            break
        gaps.append(next_start - row["resolved"])
        next_start = row["started"]
        if len(gaps) == 3:
            break
    if len(gaps) >= 2:
        report["strategy"] = {"returns": len(gaps), "seconds": int(median(gaps))}
        report["limit"] = 1
        if len(gaps) == 3:
            report["paused"] = True


def strategy_status(rule):
    report = rule.get("report") or {}
    if report.get("resolved"):
        return None
    plan = report.get("strategy")
    if not plan and not report.get("lesson"):
        return None
    return {
        "name": rule.get("name", "App"),
        "status": "Review needed"
        if report.get("paused") or rule.get("alert")
        else "Checking stability"
        if rule.get("healthy_since")
        else "One restart at most",
        "returns": plan["returns"] if plan else None,
        "seconds": plan["seconds"] if plan else None,
        "lesson": report.get("lesson"),
    }


def plan_wait(rule, report, now, learned_since):
    """Allow one extra check for a running app with a consistent recovery pattern."""
    if (
        report["attempts"]
        or report.get("owner")
        or report.get("interrupted")
        or "due" in rule
        or "waitPlan" in report
        or "health check failed" not in report["diagnosis"].lower()
    ):
        return
    recent = [
        row
        for row in rule["history"]
        if row["diagnosis"] == report["diagnosis"]
        and row.get("started", row["resolved"]) > learned_since
    ][-3:]
    if len(recent) != 3:
        return
    # Two recent self-recoveries after a temporary restart favor waiting first.
    if recent[0].get("verifiedRestart") and recent[0].get("started", 0) > learned_since:
        recent = recent[1:]
    samples = [row.get("selfSeconds") for row in recent]
    if not all(type(s) is int and 0 < s <= MAX_CHECK_GAP for s in samples):
        return
    typical = round(median(samples))
    # Add one poll, capped at three minutes total. The deadline never slides.
    wait = min(180, typical + BACKOFF[0])
    rule["due"] = now + wait
    report["waitPlan"] = {"typical": typical, "until": rule["due"]}


def pending_wait(rule, now):
    report = rule.get("report") or {}
    plan = report.get("waitPlan")
    if (
        not isinstance(plan, dict)
        or type(plan.get("until")) not in (int, float)
        or type(plan.get("typical")) is not int
        or report.get("resolved")
        or report.get("attempts")
        or plan["until"] != rule.get("due")
        or now >= plan["until"]
    ):
        return None
    return {
        "name": rule.get("name", "App"),
        "typical": plan["typical"],
        "until": plan["until"],
    }


def verification(rule, now):
    """Show only health confirmed by consecutive checks, never elapsed wall time."""
    report = rule.get("report") or {}
    if report.get("resolved") or not report.get("attempts") or not report.get("watch"):
        return None
    last = rule.get("verified_at")
    fresh = last is not None and 0 <= now - last <= MAX_CHECK_GAP
    elapsed = max(0, last - rule.get("healthy_since", last)) if fresh else 0
    status = rule.get("status", "Checking recovery")
    if last is not None and not fresh:
        status = "Waiting for a fresh health check"
    return dict(
        name=rule.get("name", "App"),
        seconds=int(elapsed),
        target=report["watch"],
        repeats=report.get("watchRepeats", 0),
        status=status,
    )


def hold_dependency(rule, service):
    rule["waited"] = True
    rule["dependencyName"] = service
    rule.pop("dependencyCheck", None)


def dependency_sample(rule, now):
    """Ignore damaged or stale observations after loading a saved rule."""
    sample = rule.get("dependencyCheck")
    if not isinstance(sample, dict):
        return None
    since = sample.get("since")
    if type(since) in (int, float) and 0 <= now - since <= MAX_CHECK_GAP:
        return sample
    return None


def dependency_ready(rule, instances, now):
    """Require two clean observations of the same stack after an outage."""
    if not rule.get("waited"):
        return True
    members = sorted(item["id"] for item in instances)
    sample = dependency_sample(rule, now)
    if not sample or sample.get("members") != members:
        sample = rule["dependencyCheck"] = {"members": members, "since": now}
    if now - sample["since"] < BACKOFF[0]:
        rule["status"] = "Dependency is back · checking the app again"
        return False
    clear_dependency(rule)
    return True


def clear_dependency(rule):
    for key in ("waited", "dependencyName", "dependencyCheck"):
        rule.pop(key, None)


def dependency_status(rule, now):
    if not rule.get("waited"):
        return None
    sample = dependency_sample(rule, now)
    return {
        "name": rule.get("name", "App"),
        "service": rule.get("dependencyName", "Upstream service"),
        "recheck": int(sample["since"] + BACKOFF[0]) if sample else None,
        "status": rule.get("status", "Waiting for dependencies"),
    }


def blocked(rule, message, now):
    rule.pop("dependencyCheck", None)
    if message.startswith("Dependency "):
        hold_dependency(rule, message.split()[1])
    rule["status"] = "Waiting · " + message
    report = rule.get("report")
    if report and not report.get("resolved"):
        report["blocker"] = message
    if now - rule.setdefault("blockedSince", now) >= STABLE:
        rule["alert"] = (
            message + ". Check storage, dependencies and the active app version."
        )


def stable(rule, report, now, record, name, observe=STABLE):
    if now - rule["healthy_since"] < observe:
        return "Verifying stability"
    report["resolved"] = int(now)
    clear_dependency(rule)
    entry = {k: report[k] for k in ("diagnosis", "attempts", "resolved", "started")}
    if report.get("learningOff"):
        entry["learningOff"] = True
    if report["attempts"] and not any(
        report.get(k)
        for k in (
            "owner",
            "blocker",
            "interrupted",
            "paused",
            "learningOff",
            "closed",
            "priorityRestored",
        )
    ):
        entry["verifiedRestart"] = True
    if not any(
        report.get(k)
        for k in (
            "attempts",
            "owner",
            "blocker",
            "interrupted",
            "paused",
            "learningOff",
        )
    ):
        elapsed = int(rule["healthy_since"] - report["started"])
        if 0 < elapsed <= MAX_CHECK_GAP:
            entry["selfSeconds"] = elapsed
    rule["history"].append(entry)
    rule["history"] = rule["history"][-72:]
    rule.pop("alert", None)
    if "selfSeconds" in entry and report.get("waitPlan"):
        record(
            f"{name} · recovered without a restart after {entry['selfSeconds']} seconds and stayed healthy for {round(observe / 60)} minutes"
        )
    else:
        record(
            f"{name} · stable for {round(observe / 60)} minutes after {report['attempts']} recovery attempts"
        )
    return "Healthy"


def recover(
    engine,
    library,
    rules,
    inventory,
    record,
    now=None,
    holds=None,
    advise=None,
    observe=STABLE,
    adaptive=True,
    learned_since=0,
    reserve=None,
    roots=None,
    ranks=None,
):
    """Restart approved apps. `holds` names causes that a restart cannot fix."""
    holds, observe = holds or {}, max(STABLE, observe)
    clock = time.time if now is None else lambda: now
    checked = clock()
    active = {c["id"]: (p, c) for p in inventory["projects"] for c in p["containers"]}
    restarted = None
    for target, rule in sorted(
        rules.items(),
        key=lambda item: (
            item[0] not in (roots or {}),
            ranks[item[0]] if ranks else item[1].get("due", checked),
        ),
    ):
        if target not in active:
            interrupt(rule)
            blocked(
                rule,
                "Original container unavailable · review the replacement before enabling recovery",
                checked,
            )
            continue
        project, container = active[target]
        name = container["name"]

        def prerequisites(mounts, project=project, container=container):
            return check_dependencies(
                engine,
                library,
                project["name"],
                container,
                project["containers"],
                mounts,
            )

        try:
            flag, mounts, diagnosis = classification(target)
            report = incident(rule, diagnosis, clock(), learned_since)
            if report and (
                not adaptive or (learned_since and report["started"] <= learned_since)
            ):
                report["learningOff"] = True
            if flag == "failure":
                choose_strategy(rule, report, learned_since)
            if flag == "failure" and report.get("priorRepairs", 0) >= 2:
                report["paused"] = True
            if flag == "failure" and report.get("paused"):
                interrupt(rule)
                rule["status"] = REPEATED
                rule["alert"] = (
                    "The same failure returned after three verified restarts this week. "
                    + diagnosis
                    if report.get("strategy", {}).get("returns") == 3
                    else "The same failure returned after two recoveries. " + diagnosis
                )
                continue
            if flag == "healthy" and rule.get("pressureCheck") and report:
                interrupt(rule)
                rule["status"] = "App running · checking server pressure"
                continue
            # A running process alone cannot verify a repair with missing dependencies.
            if flag == "healthy" and (
                report or rule.get("blockedSince") is not None or rule.get("alert")
            ):
                blocker = prerequisites(mounts)
                if blocker:
                    interrupt(rule)
                    blocked(rule, blocker, clock())
                    continue
                # Even a brief return of the app must not cancel the second
                # dependency check if the app fails again on the next poll.
                dependency_ready(rule, project["containers"], clock())
            lesson = (
                advise(name, diagnosis)
                if advise and flag == "failure" and not report.get("learningOff")
                else {}
            )
            if flag == "failure" and report and not report.get("learningOff"):
                plan_wait(rule, report, clock(), learned_since)
            if report and lesson.get("text"):
                report["lesson"] = lesson["text"]
            if report and lesson.get("limit") == 1:
                report["limit"] = 1
            if report and report.get("limit") == 1:
                lesson = {**lesson, "limit": 1}
            window = observe
            if report and report.get("attempts"):
                window = report["watch"] = max(observe, report.get("watch", STABLE))
            status = decide(rule, flag, clock(), lesson, window)
            if status == "restart":
                if target in holds:
                    blocked(rule, holds[target], clock())
                    continue
                if restarted:
                    # Give an app time to return by itself after its dependency.
                    if (
                        restarted[1]
                        and restarted[0] == project["name"]
                        and restarted[1] in needed(engine, project["name"], container)
                    ):
                        hold_dependency(rule, restarted[1])
                    rule["status"] = "Waiting for the next recovery check"
                    continue
                blocker = prerequisites(mounts)
                if blocker:
                    blocked(rule, blocker, clock())
                    continue
                if not dependency_ready(rule, project["containers"], clock()):
                    continue
                latest, _, reason = classification(target)
                if latest != "failure" or reason != diagnosis:
                    interrupt(rule)
                    rule["status"] = "State changed · rechecking"
                    continue
                if reserve:
                    reason = reserve(target, clock())
                    if reason:
                        # Keep the original due time so repeated checks stay fair.
                        rule["status"] = reason
                        continue
                restarted = project["name"], container.get("service")
                rule["restarts"].append(clock())
                rule["attempts"] += 1
                report["attempts"] += 1
                # Freeze the minimum for this incident across checks and restarts.
                repeats = (
                    report.get("weekRepairs", 0) if not report.get("learningOff") else 0
                )
                floor = (STABLE, 900, 3600)[min(2, repeats)]
                report["watchRepeats"] = max(report.get("watchRepeats", 0), repeats)
                window = report["watch"] = max(window, floor)
                report["lastAttempt"] = int(clock())
                rule.pop("due", None)
                rule["status"] = "Checking recovery"
                limit = min(len(BACKOFF), lesson.get("limit", len(BACKOFF)))
                record(f"{name} · recovery attempt {rule['attempts']} of {limit}")
                try:
                    docker("restart", target, timeout=45)
                    flag, mounts, diagnosis = classification(target)
                    if diagnosis:
                        incident(rule, diagnosis, clock(), learned_since)
                except HTTPException:
                    flag = "failure"
                    report["blocker"] = "Docker could not confirm the restart"
                if flag == "healthy":
                    blocker = prerequisites(mounts)
                    if blocker:
                        interrupt(rule)
                        blocked(rule, blocker, clock())
                        continue
                status = decide(rule, flag, clock(), lesson, window)
                record(f"{name} · {status}")
            if flag == "starting" and report:
                blocked(rule, "Health check pending · review the startup logs", clock())
                continue
            rule.pop("blockedSince", None)
            if flag == "healthy":
                if report:
                    status = stable(rule, report, clock(), record, name, window)
                elif clock() - rule["healthy_since"] >= STABLE:
                    rule.pop("alert", None)
            if flag == "held" and (
                diagnosis == OOM
                or container.get("state") == "exited"
                and not container.get("status", "").startswith("Exited (0)")
            ):
                rule["alert"] = diagnosis
            if status == COOLING:
                rule["alert"] = "Three restarts in one hour. " + report["diagnosis"]
            if status == EXHAUSTED:
                rule["alert"] = "Recovery limit reached. " + report["diagnosis"]
            rule["status"] = status
        except (OSError, HTTPException, ValueError, KeyError):
            interrupt(rule)
            blocked(rule, "Unable to verify health or storage", clock())
    return {
        ("cooldown-" if rule["status"] == COOLING else "recovery-") + target: rule.get(
            "name", target
        )
        + " · "
        + rule["alert"]
        for target, rule in rules.items()
        if rule.get("alert")
    }
