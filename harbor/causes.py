"""Trace related problems to one likely cause. Read-only: this module never acts."""

import json

from werkzeug.exceptions import HTTPException

from harbor import trends

LEVELS = ("Confirmed", "Likely", "Possible")


def dependencies(engine, inventory):
    """Map each managed container to the containers it needs, from Compose files."""
    needs = {}
    for project in inventory["projects"]:
        by_service = {}
        for c in project["containers"]:
            by_service.setdefault(c["service"], []).append(c["id"])
        try:
            folder = engine.active(project["name"])
            services = json.loads((folder / "compose.json").read_text("utf8"))[
                "services"
            ]
        except (OSError, ValueError, KeyError, TypeError, HTTPException):
            continue
        for c in project["containers"]:
            wanted = (services.get(c["service"]) or {}).get("depends_on") or []
            needs[c["id"]] = [i for s in wanted for i in by_service.get(s, [])]
    return needs


def roots(target, bad, needs):
    """Trace through healthy intermediaries without revisiting shared subtrees."""
    pending, seen, downstream = [target], set(), {}
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        for dep in needs.get(node, ()):
            downstream.setdefault(dep, set()).add(node)
            pending.append(dep)
    # A failing app with a failed prerequisite is a symptom, not a root.
    failed = seen & bad
    pending = list(failed)
    symptoms = set()
    while pending:
        for app in downstream.get(pending.pop(), ()):
            if app not in symptoms:
                symptoms.add(app)
                pending.append(app)
    return failed - symptoms or {target}


def finding(key, title, level, why, symptoms, action, alternatives=()):
    return dict(
        key=key,
        title=title,
        confidence=level,
        why=why,
        symptoms=sorted(symptoms),
        action=action,
        other=list(alternatives),
    )


def trace(
    inventory,
    needs,
    metrics,
    issues,
    prefs,
    *,
    network=False,
    failures=(),
    history=(),
    reports=None,
):
    """Group what is failing now under its most likely cause.

    A cause is Confirmed only when it was observed directly. Things that merely
    happen together stay Likely or Possible.
    """
    containers = {c["id"]: c for p in inventory["projects"] for c in p["containers"]}
    failing = {i for i, c in containers.items() if trends.failing(c)}
    # A dependency that was stopped is a cause, although it is not itself a failure.
    stopped = {i for i, c in containers.items() if c.get("state") != "running"}
    bad = failing | stopped
    names = {i: c["name"] for i, c in containers.items()}
    affected = {names[i] for i in failing}
    found = []
    if metrics.get("offline"):
        found.append(
            finding(
                "storage",
                "The library drive is not available",
                "Confirmed",
                "Harbor cannot read the original drive.",
                affected,
                "Reconnect the same drive. Harbor continues when it is back.",
            )
        )
        return found
    if inventory.get("enabled") and not inventory["online"]:
        found.append(
            finding(
                "docker",
                "Docker is not responding",
                "Confirmed",
                "Every managed app depends on Docker, so their state is unknown.",
                {p["name"] for p in inventory["projects"]},
                "Start Docker, or check why it stopped. Do not restart single apps.",
            )
        )
        return found
    reports = reports or {}
    killed = {i for i in failing if "out-of-memory" in reports.get(i, "")}
    pressure = trends.pressure(metrics, prefs) if metrics.get("capacity") else set()
    left = set(failing)
    host = None
    if killed:
        host = finding(
            "memory",
            "An app ran out of memory",
            "Confirmed",
            "Docker recorded an out-of-memory stop.",
            {names[i] for i in killed},
            "Raise the app's memory limit or close other apps before restarting it.",
        )
        left -= killed
    elif "space" in issues or "storage" in pressure:
        host = finding(
            "space",
            "Storage is nearly full",
            "Likely",
            "Less than 1 GB is free. Apps often fail when they cannot save data.",
            affected,
            "Free some space first. Restarting will not help until then.",
        )
    elif failing and "heat" in issues:
        host = finding(
            "heat",
            "The server is too hot",
            "Likely" if len(failing) > 1 else "Possible",
            "Harbor measured a temperature above your limit while apps failed.",
            affected,
            "Improve airflow and let it cool. Harbor already reduced its own work.",
        )
    elif failing and "memory" in pressure:
        host = finding(
            "memory",
            "Memory is nearly full",
            "Likely" if len(failing) > 1 else "Possible",
            f"Memory use is {round(metrics['ram'])}% while apps are failing.",
            affected,
            "Close or limit an app that uses a lot of memory.",
        )
    if host:
        found.append(host)
        if host["confidence"] != "Possible":
            left -= {i for i in left if names[i] in host["symptoms"]}
    groups = {}
    for target in left:
        for root in roots(target, bad, needs):
            groups.setdefault(root, set()).add(target)
    links = {
        x["service"]: x["text"]
        for x in trends.links(list(failures), list(history), prefs)
    }
    for root, members in sorted(groups.items(), key=lambda g: names[g[0]]):
        others = {names[m] for m in members if m != root}
        name = names[root]
        gone = root in stopped and root not in failing
        if others:
            found.append(
                finding(
                    "app-" + name,
                    f"{name} is " + ("stopped" if gone else "failing"),
                    "Confirmed"
                    if gone or containers[root].get("state") != "running"
                    else "Likely",
                    f"{', '.join(sorted(others))} need{'s' * (len(others) == 1)} {name}, which is "
                    + (
                        "not running."
                        if containers[root].get("state") != "running"
                        else "unhealthy."
                    ),
                    others,
                    f"Fix {name} first. Apps that need it usually recover afterwards.",
                )
            )
        else:
            reason = reports.get(root) or "Nothing Harbor can measure explains it yet."
            found.append(
                finding(
                    "app-" + name,
                    f"{name} is failing",
                    "Likely" if reports.get(root) else "Possible",
                    links.get(name) or reason,
                    set(),
                    "Read the app logs. Undo the last change to this app if it was recent.",
                )
            )
    if network:
        found.append(
            finding(
                "network",
                "Private access is interrupted",
                "Confirmed",
                "The private address stopped answering. Local apps are not affected.",
                set(),
                "Check the internet connection, then the private access service.",
            )
        )
    return found


def holds(found, inventory):
    """Name apps whose restart cannot help until the cause is fixed."""
    waiting = {}
    ids = {c["name"]: c["id"] for p in inventory["projects"] for c in p["containers"]}
    for item in found:
        if item["confidence"] == "Possible" or item["key"] not in (
            "space",
            "heat",
            "memory",
        ):
            continue
        if item["key"] == "memory" and item["confidence"] == "Confirmed":
            continue  # Recovery already keeps an app stopped by its own memory limit.
        for name in item["symptoms"]:
            if name in ids:
                waiting[ids[name]] = item["title"]
    return waiting


def pressure_holds(rules, found, inventory, metrics, prefs, issues, now):
    """A shrinking outage is not proof that the host has recovered."""
    waiting = holds(found, inventory)
    affected = {
        c["id"]: c
        for p in inventory["projects"]
        for c in p["containers"]
        if trends.failing(c)
    }
    for cause in found:
        if cause["key"] not in ("memory", "heat") or cause["confidence"] != "Likely":
            continue
        for target, item in affected.items():
            if target not in rules or item["name"] not in cause["symptoms"]:
                continue
            check = rules[target].setdefault(
                "pressureCheck", {"since": now, "signals": []}
            )
            if cause["key"] not in check["signals"]:
                check["signals"].append(cause["key"])
    for target, rule in rules.items():
        check = rule.get("pressureCheck")
        if not check:
            continue
        at = metrics.get("at")
        clear = (
            inventory["online"]
            and not metrics.get("offline")
            and not metrics.get("unreadable")
            and at is not None
            and 0 <= now - at <= 20
        )
        if "memory" in check["signals"]:
            clear = (
                clear
                and "memory" not in issues
                and metrics.get("ram") is not None
                and metrics["ram"] < min(90, prefs["ram"]) - 3
            )
        if "heat" in check["signals"]:
            clear = (
                clear
                and "heat" not in issues
                and metrics.get("temp") is not None
                and metrics["temp"] <= prefs["temperature"] - 5
            )
        if not clear or target in waiting:
            check.pop("first", None)
        else:
            if not 0 <= at - check.get("first", at) <= 180:
                check.pop("first", None)
            if at - check.setdefault("first", at) >= 60:
                rule.pop("pressureCheck")
                continue
        waiting.setdefault(target, "Checking that server pressure has eased")
    return waiting


def pressure_status(rules):
    return [
        {
            "name": rule.get("name", "App"),
            "signals": ", ".join(check["signals"]),
            "confirming": "first" in check,
        }
        for rule in rules.values()
        if (check := rule.get("pressureCheck"))
    ]


def easing(q, now):
    """Do not add background load in the first ten minutes of a shared outage."""
    return (
        q.state.get("prevent")
        and not q.suspended()
        and any(
            0 <= now - check["since"] < 600
            for rule in q.state["rules"].values()
            if (check := rule.get("pressureCheck"))
        )
    )


def problems(found):
    """Replace several alerts with one when they share a cause."""
    alerts, covered, main = {}, set(), set()
    for item in found:
        if item["key"] in ("storage", "docker"):
            continue  # These already have their own alert.
        app = item["key"].startswith("app-")
        if item["confidence"] != "Possible" and len(item["symptoms"]) + app > 1:
            alerts["cause-" + item["key"]] = (
                f"{item['title']} · affects {', '.join(item['symptoms'])}"
            )
            covered.update(item["symptoms"])
            if app:
                main.add(item["key"].removeprefix("app-"))
    return alerts, covered, main
