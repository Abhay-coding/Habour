"""Recovery is scoped to one immutable container ID, never a service name alone."""

import json
import time

from werkzeug.exceptions import HTTPException

from harbor.engine import docker

BACKOFF = (60, 120, 240)
STABLE = 300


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


def decide(rule, flag, now):
    if flag == "healthy":
        rule.setdefault("healthy_since", now)
        if now - rule["healthy_since"] >= STABLE:
            rule.update(attempts=0)
            rule.pop("due", None)
        return "Healthy" if not rule["attempts"] else "Verifying stability"
    rule.pop("healthy_since", None)
    if flag == "held":
        return "Stopped or paused · manual start required"
    if flag != "failure":
        return "Waiting for a health check"
    if rule["attempts"] >= len(BACKOFF):
        return "Retry limit reached"
    due = rule.setdefault("due", now + BACKOFF[rule["attempts"]])
    return "restart" if now >= due else f"Retry in {int(due - now)}s"


def recover(engine, library, rules, inventory, record, now=None):
    now = now or time.time()
    active = {c["id"]: (p, c) for p in inventory["projects"] for c in p["containers"]}
    problems = {}
    for target, rule in rules.items():
        if target not in active:
            rule["status"] = "Container unavailable"
            continue
        project, container = active[target]
        name = container["name"]
        try:
            flag, mounts = classification(target)
            status = decide(rule, flag, now)
            if status == "restart":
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
                    rule["status"] = "State changed · rechecking"
                    continue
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
                status = decide(rule, flag, now)
                record(f"{name} · {status}")
            if status == "Retry limit reached":
                problems["recovery-" + target] = name + " reached its recovery limit"
            rule["status"] = status
        except (OSError, HTTPException, ValueError, KeyError):
            rule["status"] = "Unable to verify health or storage"
    return problems
