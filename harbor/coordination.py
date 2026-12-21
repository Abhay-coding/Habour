"""Local maintenance timing and cross-process exclusion."""

import math
import sqlite3
import time
from statistics import median


class Slot:
    """A dedicated SQLite writer lock, released by the OS after process exit."""

    def __init__(self, home):
        self.path = home / "maintenance.sqlite"
        self.db = None

    def acquire(self):
        if self.db is not None:
            return True
        db = sqlite3.connect(self.path, timeout=0, check_same_thread=False)
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            db.close()
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return False
            raise
        self.db = db
        return True

    def release(self):
        if self.db is not None:
            self.db.close()
            self.db = None


def remember(history, kind, seconds, units=1):
    rates = history.setdefault(kind, [])
    rates.append(max(1, seconds) / max(1, units))
    del rates[:-5]


def estimate(history, kind, units=1):
    rates = history.get(kind, [])
    if rates:
        return max(1, math.ceil(median(rates) * max(1, units)))
    if kind == "verify":
        return 900
    if kind == "index":
        return 300
    return max(1, math.ceil(units * (0.1 if kind == "remux" else 2)))


def fits(now, end, seconds):
    return end is None or now + seconds + max(120, math.ceil(seconds * 0.2)) <= end


def deadline(plan, prefs, now):
    boundaries = []
    if plan["enabled"]:
        if plan.get("idleEnd") and plan["window"] <= now:
            boundaries.append(plan["idleEnd"])
        for signal in (plan.get("risk"), plan.get("routine")):
            if signal and signal["at"] + 3600 > now:
                boundaries.append(signal["at"] - 1800)
    if prefs["quietStart"] != prefs["quietEnd"]:
        local = time.localtime(now)
        start = int(now) - local.tm_min * 60 - local.tm_sec
        for offset in range(26):
            at = start + offset * 3600
            if time.localtime(at).tm_hour == prefs["quietStart"]:
                boundaries.append(at)
                break
    return min(boundaries, default=None)
