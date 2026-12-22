"""Explainable server health. Count only the strongest signal per category."""

import time

from harbor import backup


def overview(queue, base, network, incidents):
    now = time.time()
    report = backup.status(base)
    schedule = backup.schedule_status(base, now)
    with queue.lock:
        view = queue.view()
        view["network"] = network
        view["storage"]["backup"] = {
            k: report.get(k)
            for k in ("status", "verified", "recheck", "checked", "startup")
        }
        view["storage"]["schedule"] = {
            k: schedule.get(k) for k in ("status", "at", "due", "estimate")
        }
        view["health"] = assess(view, queue.metrics, queue.care.issues, incidents, now)
        return view


def assess(view, metrics, issues, incidents, now):
    findings = {}
    unknown = []

    def add(area, loss, message, action, critical=False):
        if area not in findings or loss > findings[area]["loss"]:
            findings[area] = {
                "area": area,
                "loss": loss,
                "message": message,
                "action": action,
                "critical": critical,
            }

    storage = view["storage"]
    trends = view["predictive"].get("trends", {})
    fresh = bool(metrics and 0 <= now - metrics["at"] <= 20)
    if not fresh or metrics.get("unreadable"):
        unknown.append("Current host readings")
    elif metrics.get("offline"):
        add("Storage", 30, "Reconnect the original library drive.", "storage", True)
    else:
        if metrics.get("temp") is None:
            unknown.append("Temperature")
        if metrics.get("disk", 0) >= 90 or "space" in issues:
            add("Storage", 20, "Free space on the library drive.", "storage", True)
        if "heat" in issues:
            add("Host", 25, "Check cooling and airflow.", "care", True)
        if "low" in issues:
            add(
                "Host",
                20,
                "Connect the charger before the battery runs out.",
                "care",
                True,
            )
        if "memory" in issues:
            add("Host", 10, "Review memory use and workload limits.", "care")
    if storage["health"] == "Needs attention" or trends.get("disk", {}).get("warning"):
        add(
            "Storage",
            30,
            "Check drive health and verify an independent backup.",
            "storage",
            True,
        )
    elif storage["health"] != "Healthy":
        unknown.append("Drive health")
    days = view["forecast"]["days"]
    if days is not None and days <= 7:
        add("Storage", 15, "Review large files before the library fills.", "storage")
    if trends.get("battery", {}).get("warning"):
        add("Host", 10, "Review the recent drop in battery capacity.", "predictive")
    backup = storage["backup"]
    if backup.get("recheck") == "Failed":
        add(
            "Backup",
            25,
            "Restore check failed. Inspect the repository and retry.",
            "storage",
            True,
        )
    elif backup["status"] == "Not configured":
        add("Backup", 15, "Set up an independent restic backup.", "storage")
    elif backup["status"] != "Verified":
        add(
            "Backup",
            20,
            "Review the backup job and last verified copy.",
            "storage",
            True,
        )
    elif storage["schedule"]["status"] in (
        "Insufficient temporary space",
        "Scheduler not reporting",
        "Retry scheduled",
        "Failed",
    ):
        add("Backup", 10, "Review the automatic restore check.", "storage")
    if any(
        k == "docker" or k.startswith(("app-", "recovery-", "cooldown-", "cause-"))
        for k in incidents
    ):
        add("Services", 10, "Review managed apps and recovery reports.", "recovery")
    if view["network"].get("outage"):
        add("Network", 10, "Check private connectivity.", "network")
    items = sorted(findings.values(), key=lambda item: -item["loss"])
    score = (
        100 - sum(item["loss"] for item in items)
        if fresh and not metrics.get("unreadable")
        else None
    )
    status = (
        "Needs attention"
        if any(item["critical"] for item in items)
        else "Waiting for readings"
        if score is None
        else "Review suggested"
        if items
        else "Partial coverage"
        if unknown
        else "Healthy"
    )
    return {"score": score, "status": status, "findings": items, "unknown": unknown}
