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
    return flag, mounts


def check_dependencies(engine, library, project, container, instances, mounts):
    library.check()
    current = engine.active(project)
    if not current or current.name != container["project"]:
        return False
    doc = json.loads((current / "compose.json").read_text())
    spec = doc["services"].get(container["service"])
    if not spec:
        return False
    for dep in spec.get("depends_on", []):
        item = next((i for i in instances if i["service"] == dep), None)
        if not item or classification(item["id"])[0] != "healthy":
            return False
    actual = {m["Name"] for m in mounts if m["Type"] == "volume"}
    expected = {current.name + "_" + s.split(":")[0] for s in spec.get("volumes", [])}
    if not expected <= actual:
        return False
    for name in expected:
        docker("volume", "inspect", name, timeout=8)
    return True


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


def recover(engine, library, rules, inventory, record, now=None):
    clock = time.time if now is None else lambda: now
    checked = clock()
    active = {c["id"]: (p, c) for p in inventory["projects"] for c in p["containers"]}
    problems = {}
    restarted = False
    # Give the longest waiting service first chance at this pass.
    for target, rule in sorted(
        rules.items(), key=lambda item: item[1].get("due", checked)
    ):
        if target not in active:
            interrupt(rule)
            rule["status"] = "Container unavailable"
            continue
        project, container = active[target]
        name = container["name"]
        try:
            flag, mounts = classification(target)
            status = decide(rule, flag, clock())
            if status == "restart":
                if restarted:
                    rule["status"] = "Waiting for the next recovery check"
                    continue
                if not check_dependencies(
                    engine,
                    library,
                    project["name"],
                    container,
                    project["containers"],
                    mounts,
                ):
                    rule["status"] = "Waiting for dependencies or volumes"
                    continue
                if classification(target)[0] != "failure":
                    interrupt(rule)
                    rule["status"] = "State changed · rechecking"
                    continue
                restarted = True
                rule["restarts"].append(clock())
                rule["attempts"] += 1
                rule.pop("due", None)
                rule["status"] = "Checking recovery"
                record(
                    f"{name} · recovery attempt {rule['attempts']} of {len(BACKOFF)}"
                )
                try:
                    docker("restart", target, timeout=45)
                    flag = classification(target)[0]
                except HTTPException:
                    flag = "failure"
                status = decide(rule, flag, clock())
                record(f"{name} · {status}")
            if status == COOLING:
                problems["cooldown-" + target] = (
                    name + " restarted three times in an hour · check the app logs"
                )
            if status == EXHAUSTED:
                problems["recovery-" + target] = name + " reached its recovery limit"
            rule["status"] = status
        except (OSError, HTTPException, ValueError, KeyError):
            interrupt(rule)
            rule["status"] = "Unable to verify health or storage"
    return problems
