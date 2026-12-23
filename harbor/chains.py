"""Coordinate approved repairs of a shared dependency and its consumers."""

from harbor import causes, recovery, trends


def groups(inventory, needs):
    items = {
        c["id"]: c for project in inventory["projects"] for c in project["containers"]
    }
    failed = {key for key, app in items.items() if trends.failing(app)}
    bad = failed | {key for key, app in items.items() if app.get("state") != "running"}
    result = {}
    for target in failed:
        for root in causes.roots(target, bad, needs):
            if root != target and root in failed:
                result.setdefault(root, set()).add(target)
    return result


def update(rules, inventory, found, groups, now):
    """Only fully approved groups get a short quiet period. Keep failures visible."""
    items = {c["id"]: c for p in inventory["projects"] for c in p["containers"]}
    quiet = set()
    for root, rule in rules.items():
        group = rule.get("chain")
        members = groups.get(root)
        if members and members <= rules.keys():
            if (
                not group
                or group.get("verified")
                or not set(group["members"]) <= rules.keys()
            ):
                group = rule["chain"] = {"since": now, "members": []}
            group["members"] = sorted(set(group["members"]) | members)
        if not group or group.get("verified"):
            continue
        ids = [root, *group["members"]]
        group["count"] = len(ids)
        group["stable"] = 0
        review = False
        for key in ids:
            peer = rules.get(key)
            item = items.get(key)
            if (
                not peer
                or not item
                or peer.get("alert")
                or peer.get("status", "").startswith("Stopped")
                or peer.get("report", {}).get("paused")
            ):
                review = True
                continue
            if (
                item.get("state") == "running"
                and not trends.failing(item)
                and peer.get("status") == "Healthy"
                and now - peer.get("healthy_since", now) >= recovery.STABLE
                and (not peer.get("report") or peer["report"].get("resolved"))
            ):
                group["stable"] += 1
        if group["stable"] == len(ids):
            group["verified"] = int(now)
            group["status"] = "Stability verified"
        elif review:
            group["status"] = "Needs attention"
        else:
            group["status"] = "Checking recovery"
            if (
                members
                and members <= rules.keys()
                and all(
                    rules[k].get("report")
                    and not rules[k]["report"].get("resolved")
                    and not rules[k].get("status", "").startswith("Stopped")
                    for k in [root, *members]
                )
                and 0 <= now - group["since"] < recovery.STABLE
            ):
                names = {items[key]["name"] for key in members}
                cause = "app-" + items[root]["name"]
                if any(
                    f["key"] == cause and set(f["symptoms"]) == names for f in found
                ):
                    quiet.add("cause-" + cause)
    return quiet


def summary(rules, now, paused):
    result = []
    for rule in rules.values():
        group = rule.get("chain")
        if not group or group.get("verified", now) < now - 86400:
            continue
        if group["status"] == "Needs attention" and now - group["since"] > 86400:
            continue
        status = group["status"]
        if not group.get("verified"):
            if paused:
                status = "Paused"
            elif rule.get("status") == "Waiting for Docker":
                status = "Waiting for Docker"
        result.append(
            {
                "name": rule.get("name", "App"),
                "status": status,
                "stable": group["stable"],
                "count": group["count"],
            }
        )
    return result
