"""Recovery is scoped to one immutable container ID, never a service name alone."""

import json
import time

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
    for dep in spec.get("depends_on", []):
        item = next((i for i in instances if i["service"] == dep), None)
        if not item or classification(item["id"])[0] != "healthy":
            return f"Dependency {dep} is missing or unhealthy"
    actual = {m["Name"] for m in mounts if m["Type"] == "volume"}
    expected = {current.name + "_" + s.split(":")[0] for s in spec.get("volumes", [])}
    if not expected <= actual:
        return "Expected data volume is not mounted"
    for name in expected:
        docker("volume", "inspect", name, timeout=8)
    return ""


def interrupt(rule):
    # A manual stop or an unverifiable interval breaks continuity in both directions.
    for key in ("healthy_since", "verified_at", "due", "resume_at"):
        rule.pop(key, None)


def decide(rule, flag, now):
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
        if now - rule["healthy_since"] >= STABLE:
            rule["attempts"] = 0
        return "Healthy" if not rule["attempts"] else "Verifying stability"
    rule.pop("healthy_since", None)
    rule.pop("verified_at", None)
    if flag != "failure":
        interrupt(rule)
        if flag == "held":
            return "Stopped or paused · manual start required"
        return "Waiting for a health check"
    if rule["attempts"] >= len(BACKOFF):
        return EXHAUSTED
    due = rule.setdefault("due", now + BACKOFF[rule["attempts"]])
    if len(recent) >= len(BACKOFF):
        rule["resume_at"] = max(due, min(recent) + WINDOW)
        return COOLING
    return "restart" if now >= due else f"Retry in {int(due - now)}s"


REPEATED = "Repeated failure · automatic restarts paused"
DAY = 86400


def incident(rule, diagnosis, now):
    """Count distinct outages, never monitor polls or individual retry attempts."""
    report = rule.get("report")
    history = rule["history"] = [
        item for item in rule.get("history", []) if now - DAY < item["resolved"] <= now
    ]
    if report and report.get("resolved"):
        report = None
    if diagnosis and report is None:
        report = rule["report"] = dict(started=int(now), attempts=0)
    if report:
        if (
            diagnosis
            and diagnosis != report.get("diagnosis")
            and not report.get("paused")
        ):
            report["diagnosis"] = diagnosis
            matches = [item for item in history if item["diagnosis"] == diagnosis]
            report["occurrences"] = 1 + len(matches)
            report["priorRepairs"] = sum(item["attempts"] > 0 for item in matches)
        report["checked"] = int(now)
    return report


def blocked(rule, message, now):
    rule["status"] = "Waiting · " + message
    report = rule.get("report")
    if report and not report.get("resolved"):
        report["blocker"] = message
    if now - rule.setdefault("blockedSince", now) >= STABLE:
        rule["alert"] = (
            message + ". Check storage, dependencies and the active app version."
        )


def stable(rule, report, now, record, name):
    if now - rule["healthy_since"] < STABLE:
        return "Verifying stability"
    report["resolved"] = int(now)
    rule["history"].append(
        {k: report[k] for k in ("diagnosis", "attempts", "resolved")}
    )
    rule["history"] = rule["history"][-72:]
    rule.pop("alert", None)
    record(
        f"{name} · stable for five minutes after {report['attempts']} recovery attempts"
    )
    return "Healthy"


def recover(engine, library, rules, inventory, record, now=None):
    clock = time.time if now is None else lambda: now
    checked = clock()
    active = {c["id"]: (p, c) for p in inventory["projects"] for c in p["containers"]}
    restarted = False
    for target, rule in sorted(
        rules.items(), key=lambda item: item[1].get("due", checked)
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

        def prerequisites(mounts):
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
            report = incident(rule, diagnosis, clock())
            if flag == "failure" and report.get("priorRepairs", 0) >= 2:
                report["paused"] = True
            if flag == "failure" and report.get("paused"):
                interrupt(rule)
                rule["status"] = REPEATED
                rule["alert"] = (
                    "The same failure returned after two recoveries. " + diagnosis
                )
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
            status = decide(rule, flag, clock())
            if status == "restart":
                if restarted:
                    rule["status"] = "Waiting for the next recovery check"
                    continue
                blocker = prerequisites(mounts)
                if blocker:
                    blocked(rule, blocker, clock())
                    continue
                latest, _, reason = classification(target)
                if latest != "failure" or reason != diagnosis:
                    interrupt(rule)
                    rule["status"] = "State changed · rechecking"
                    continue
                restarted = True
                rule["restarts"].append(clock())
                rule["attempts"] += 1
                report["attempts"] += 1
                report["lastAttempt"] = int(clock())
                rule.pop("due", None)
                rule["status"] = "Checking recovery"
                record(
                    f"{name} · recovery attempt {rule['attempts']} of {len(BACKOFF)}"
                )
                try:
                    docker("restart", target, timeout=45)
                    flag, mounts, diagnosis = classification(target)
                    if diagnosis:
                        incident(rule, diagnosis, clock())
                except HTTPException:
                    flag = "failure"
                    report["blocker"] = "Docker could not confirm the restart"
                if flag == "healthy":
                    blocker = prerequisites(mounts)
                    if blocker:
                        interrupt(rule)
                        blocked(rule, blocker, clock())
                        continue
                status = decide(rule, flag, clock())
                record(f"{name} · {status}")
            if flag == "starting" and report:
                blocked(rule, "Health check pending · review the startup logs", clock())
                continue
            rule.pop("blockedSince", None)
            if flag == "healthy":
                if report:
                    status = stable(rule, report, clock(), record, name)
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
