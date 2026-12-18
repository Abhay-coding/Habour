"""Host protection for local jobs. The scheduler owns the lock and event log."""

import time

import psutil


def power():
    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError, NotImplementedError):
        battery = None
    if not battery or battery.power_plugged is None:
        return None, None
    return not battery.power_plugged, round(battery.percent)


class Care:
    def __init__(self):
        self.issues = {}
        self.stable = None
        self.reason = ""
        self.last = None

    def update(self, m, prefs, now, enabled):
        issues = {}
        if m.get("offline"):
            issues["storage"] = "Library unavailable · reconnect the original drive"
        elif m.get("unreadable"):
            issues["metrics"] = "Host readings unavailable"
        else:
            if m.get("battery"):
                if m.get("charge") is not None and m["charge"] <= 20:
                    issues["low"] = "Low battery · connect the charger"
                else:
                    issues["power"] = "Waiting for AC power"
            if (m.get("temp") or 0) >= prefs["temperature"]:
                issues["heat"] = "Cooling down · check airflow"
            if m["capacity"] - m["taken"] < 512 * 1024**2:
                issues["space"] = "Low storage · free space on the library drive"
            if m["ram"] >= prefs["ram"]:
                issues["memory"] = "Waiting for memory pressure to ease"
        previous = self.reason
        self.issues = issues
        if issues:
            self.stable = None
            self.reason = next(iter(issues.values()))
        elif previous and enabled:
            if self.stable is None or not 0 <= now - self.last <= 20:
                self.stable = now
            self.reason = "Checking stability" if now - self.stable < 60 else ""
        else:
            self.reason = ""
        self.last = now
        if self.reason != previous:
            return "Server care · " + (self.reason or "Checks passed · hold released")

    def view(self, m, enabled):
        fresh = self.last is not None and 0 <= time.time() - self.last <= 20
        return dict(
            enabled=enabled,
            status=self.reason or "Monitoring"
            if fresh
            else "Waiting for fresh readings",
            issues=list(self.issues.values()) if fresh else [],
            temperature=m.get("temp") if fresh else None,
            charge=m.get("charge") if fresh else None,
            battery=m.get("battery") if fresh else None,
        )
