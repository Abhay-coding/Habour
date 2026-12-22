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
        self.hot = False
        self.limit = ""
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
            temp = m.get("temp")
            if temp is not None:
                if temp >= prefs["temperature"]:
                    self.hot = True
                elif temp <= prefs["temperature"] - 5:
                    self.hot = False
            if self.hot:
                issues["heat"] = (
                    "Waiting for a temperature reading after overheating"
                    if temp is None
                    else "Cooling down · check airflow"
                )
            if m["capacity"] - m["taken"] < 512 * 1024**2:
                issues["space"] = "Low storage · free space on the library drive"
            if m["ram"] >= prefs["ram"]:
                issues["memory"] = "Waiting for memory pressure to ease"
        self.limit = resource_limit(m, prefs)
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

    def view(self, m, enabled, prefs=None):
        fresh = self.last is not None and 0 <= time.time() - self.last <= 20
        return dict(
            enabled=enabled,
            checkingBattery=fresh and m.get("checkingBattery", False),
            batteryHealth=m.get("batteryHealth") if fresh else None,
            threads=threads(m, prefs) if prefs else 1 if self.limit else 2,
            limit=self.limit if fresh else "",
            batch=16 if self.limit else 64,
            status=self.reason or "Monitoring"
            if fresh
            else "Waiting for fresh readings",
            issues=list(self.issues.values()) if fresh else [],
            temperature=m.get("temp") if fresh else None,
            charge=m.get("charge") if fresh else None,
            battery=m.get("battery") if fresh else None,
        )


def threads(m, prefs):
    """Use spare capacity only when the host is cool, plugged in and mostly idle."""
    if resource_limit(m, prefs):
        return 1
    temp = m.get("temp")
    if (
        (m.get("cores") or 0) >= 8
        and m.get("cpu", 100) < 25
        and m.get("ram", 100) < 60
        and not m.get("battery")
        and temp is not None
        and temp <= prefs["temperature"] - 20
    ):
        return 4
    return 2


def yield_to_foreground(pid):
    """Let interactive programs run first. Failure only loses this courtesy."""
    try:
        process = psutil.Process(pid)
        process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if psutil.WINDOWS else 10)
        if psutil.WINDOWS:
            process.ionice(psutil.IOPRIO_LOW)
        elif psutil.LINUX:
            process.ionice(psutil.IOPRIO_CLASS_IDLE)
    except (psutil.Error, OSError):
        pass


def resource_limit(m, prefs):
    temp = m.get("temp")
    if temp is not None and temp >= prefs["temperature"] - 10:
        return "Approaching heat limit"
    if m.get("cpu", 0) >= prefs["cpu"] * 0.8:
        return "Reserving CPU"
    if m.get("ram", 0) >= prefs["ram"] * 0.85:
        return "Reserving memory"
    if temp is None and (m.get("battery") is not None or m.get("batteryHealth")):
        return "Laptop temperature unavailable"
    if (m.get("cores") or 4) <= 2:
        return "Low core count"
    return ""
