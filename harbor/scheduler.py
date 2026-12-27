"""Single-host queue, resumable library indexing and capacity history."""

import copy
import json
import math
import os
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time

import psutil
from flask import abort
from werkzeug.exceptions import HTTPException

from harbor.background import HIDDEN
from harbor import (
    care,
    causes,
    coordination,
    demand,
    energy,
    habits,
    incidents,
    indexing,
    learning,
    maintenance,
    playback,
    points,
    predictive,
    protect,
    quiet,
    orchestration,
    repairs,
    resources,
    trends,
)
from harbor.engine import write
from harbor.storage import linked
from harbor.workers import REMOTE, Pool, release

DEFAULTS = dict(
    focus=False,
    autoIndex=False,
    autoMedia=False,
    quietStart=0,
    quietEnd=0,
    cpu=75,
    ram=85,
    gpu=80,
    temperature=85,
    processes="",
)
DAY = 86400
DONE = ("Ready", "Cancelled", "Failed")


def forecast(samples):
    result = {
        "days": None,
        "disk": "Insufficient history",
        "cpu": "Insufficient history",
        "ram": "Insufficient history",
        "gpu": "Insufficient history",
    }
    if len(samples) < 12 or samples[-1]["at"] - samples[0]["at"] < 6 * 3600:
        return result
    current = samples[-1]
    same = [s for s in samples if s["capacity"] == current["capacity"]]
    if len(same) >= 12 and same[-1]["at"] - same[0]["at"] >= 6 * 3600:
        times = [(s["at"] - same[0]["at"]) / DAY for s in same]
        mean = sum(times) / len(times)
        slope = sum(
            (t - mean) * (s["taken"] - same[0]["taken"]) for t, s in zip(times, same)
        ) / sum((t - mean) ** 2 for t in times)
        free = current["capacity"] - current["taken"]
        if free <= 0:
            result["days"] = 0
        elif slope >= 1024**2:
            result["days"] = math.ceil(free / slope)
        result["disk"] = (
            "Full"
            if free <= 0
            else "Stable or declining use"
            if slope < 1024**2
            else f"About {math.ceil(free / slope)} days left"
        )
    for key in ("cpu", "ram", "gpu"):
        vals = [s for s in samples if s.get(key) is not None]
        if len(vals) < 12 or vals[-1]["at"] - vals[0]["at"] < 6 * 3600:
            continue
        hours = {}
        for s in vals:
            if s[key] >= 80:
                hours.setdefault(time.localtime(s["at"]).tm_hour, set()).add(
                    time.strftime("%Y-%j", time.localtime(s["at"]))
                )
        peak = max(hours, key=lambda h: len(hours[h]), default=None)
        result[key] = (
            f"Recurring pressure near {peak:02}:00"
            if peak is not None and len(hours[peak]) >= 2
            else f"{round(100 * sum(s[key] >= 80 for s in vals) / len(vals))}% of samples at 80%+"
        )
    return result


def blocked(p, m, now, interactive=False):
    if not m or now - m["at"] > 20:
        return "Waiting for fresh host metrics"
    if p["focus"]:
        return "Work or gaming mode is on"
    if m.get("busy"):
        return "A protected application is active"
    if m.get("battery"):
        return "Waiting for AC power"
    if (m.get("temp") or 0) >= p["temperature"]:
        return "Cooling down"
    if m["capacity"] - m["taken"] < 512 * 1024**2:
        return "Less than 512 MB of free storage"
    if m["ram"] >= p["ram"]:
        return "Memory pressure"
    if (m.get("gpu") or 0) >= p["gpu"]:
        return "GPU reserved for foreground work"
    if m["cpu"] >= p["cpu"]:
        return "CPU reserved for foreground work"
    a, b = p["quietStart"], p["quietEnd"]
    if not interactive and (time.localtime(now).tm_hour - a) % 24 < (b - a) % 24:
        return "Quiet hours"
    return ""


def settings(d):
    if not isinstance(d, dict) or set(d) != set(DEFAULTS):
        abort(400, "Missing compute preferences.")
    for key in ("focus", "autoIndex", "autoMedia"):
        if type(d[key]) != bool:
            abort(400)
    for key in ("cpu", "gpu", "ram", "temperature", "quietStart", "quietEnd"):
        x = d[key]
        lo, hi = (0, 23) if key.startswith("quiet") else (10, 100)
        if type(x) != int or not lo <= x <= hi:
            abort(400, "Invalid limit or quiet hour.")
    if not isinstance(d["processes"], str) or len(d["processes"]) > 512:
        abort(400)
    return d


def open_index(path):
    """Open the search index and history, or start afresh if the file is damaged.

    Everything in it can be collected again, so it must never keep Harbor offline.
    The damaged file is kept.
    """
    kept = None
    while True:
        db = sqlite3.connect(path, check_same_thread=False)
        try:
            if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("damaged")
            db.execute(
                "CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, size INTEGER, stamp INTEGER, scan TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS samples(at INTEGER PRIMARY KEY, data TEXT)"
            )
            for module in (trends, habits, repairs, resources):
                module.tables(db)
            return db, kept
        except sqlite3.DatabaseError as error:
            db.close()
            code = getattr(error, "sqlite_errorcode", sqlite3.SQLITE_CORRUPT) & 0xFF
            # A locked file or a full drive is not damage.
            if kept or code not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                raise
            kept = f"index.damaged-{int(time.time())}-{secrets.token_hex(3)}.sqlite"
            # An old journal would be replayed into the new file. Move it first.
            for end in ("-journal", "-wal", "-shm", ""):
                old = path.with_name(path.name + end)
                if old.exists():
                    old.rename(path.with_name(kept + end))


class Scheduler:
    def __init__(self, base, library):
        self.library = library
        self.lock = threading.RLock()
        self.file = base / "compute.json"
        self.slot = coordination.Slot(base)
        self.window_end = self.idle_at = self.plan_at = None
        self.timing = {}
        self.index_status = "Waiting for the next check"
        self.cache = base / "renditions"
        if linked(self.cache) or os.path.ismount(self.cache):
            raise ValueError("Use a direct folder for the playback cache")
        self.cache.mkdir(exist_ok=True, mode=0o700)
        self.db, damaged = open_index(base / "index.sqlite")
        self.readings = None
        self.known = {}  # Weekly habits, refreshed by the monitor.
        self.ahead = ""
        self.warm = False
        self.causes = []
        self.wear = []
        self.crowded = ""
        self.state = points.load(
            base,
            "compute.json",
            lambda: dict(
                prefs=DEFAULTS.copy(), jobs=[], events=[], rules={}, indexed=0
            ),
        )
        self.holds = points.held(self.state)
        self.session = int(time.time())
        self.hold_until = self.draining = 0
        self.service_sample = 0
        self.refresh_holds = {}
        self.commit = None
        self.drilling = False
        self.updating = self.restarting = 0
        self.beat = lambda: None
        self.me = psutil.Process()
        self.last = 0
        self.metrics = {}
        self.disk_report = {}
        self.next_disk_check = self.next_cleanup = 0
        self.cleanup_wait = None
        self.reserve_until = 0
        self.pace = indexing.Pace()
        self.demand = None
        self.demand_applied_at = None
        self.care = care.Care()
        self.hardware = None
        self.state.setdefault("care", True)
        self.cooldown = 0
        self.playing = 0
        self.child = None
        self.scanner = None
        self.process = None
        self.pool = Pool(self)
        for partial in self.cache.glob("*.part.mp4"):
            partial.unlink(missing_ok=True)
        for job in self.jobs:
            job.pop("eligible", None)
            if job["state"] in REMOTE:
                release(job, "Server restarted · returning to local queue")
            if job["state"] == "Running":
                job.update(state="Queued", reason="Resuming after restart")
        if damaged:
            self.state["indexed"] = 0
            self.explain(
                "Recovery",
                "Started a new search and history file",
                "The old one was damaged. Your files and settings were not affected.",
                action="Kept the damaged file as " + damaged,
            )
            self.save("Search and history file was damaged · started a new one")

    @property
    def jobs(self):
        return self.state["jobs"]

    @property
    def recovered(self):
        return self.state.get("recovered")

    def note_recovery(self, details):
        with self.lock:
            self.state["recovered"] = details
            lost = details.get("kept") is None
            self.explain(
                "Recovery",
                "Restored missing settings" if lost else "Restored damaged settings",
                "Harbor used its last good recovery point"
                + ("." if lost else " and kept the damaged file."),
            )
            self.save()

    def suspended(self):
        """Focus mode and the automation pause both stop shared work."""
        return bool(self.state["prefs"]["focus"] or self.state.get("paused"))

    def updates_first(self, now):
        """New work waits while an update drains jobs or holds the server."""
        return max(self.draining, self.updating) > now

    def close_window(self):
        """Withdraw permission for a backup check that has not started."""
        path = self.file.with_name("backup-window.json")
        try:
            if path.exists():
                write(path, dict(at=int(time.time()), ready=False))
        except OSError:
            pass  # The check also reads the saved pause itself.

    def calm(self, now):
        """Check less often when nothing is running, to save power."""
        return (
            not self.child
            and self.playing <= now
            and not any(
                j["state"] in ("Running", "Queued", "Waiting", *REMOTE)
                for j in self.jobs
            )
        )

    def explain(self, area, title, why="", result="Done", now=None, action="", outcome=""):
        """Add one decision: what happened, why, what was done and how it ended."""
        now = time.time() if now is None else now
        with self.lock:
            if result == "Done":
                quiet.bump(self.state, now, auto=1)
            with self.db:
                self.db.execute(
                    "INSERT INTO journal(at,area,title,why,result,action,outcome)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (int(now), area, title[:200], why[:500], result, action, outcome),
                )
                self.db.execute(
                    "DELETE FROM journal WHERE at < ? OR id <= (SELECT MAX(id) FROM journal) - 2000",
                    (int(now) - 90 * DAY,),
                )

    def save(self, message=None):
        if message:
            self.state["events"] = [
                dict(at=int(time.time()), text=message),
                *self.state["events"][:39],
            ]
        holds = points.held(self.state)
        if holds == self.holds:
            write(self.file, self.state)
            return
        # A new hold is written first and a finished one last. A power cut in
        # between can only keep a hold for longer.
        path = self.file.with_name(points.HOLDS)
        added = any(holds.get(k) and not self.holds.get(k) for k in ("guard", "paused"))
        if added:
            write(path, holds)
        write(self.file, self.state)
        if not added:
            write(path, holds)
        self.holds = holds

    @staticmethod
    def capacity_days(history):
        return forecast(history)["days"]

    def history(self):
        """Return two weeks of readings. Parsing them again is costly on old laptops."""
        with self.lock:
            stamp = self.db.execute(
                "SELECT COUNT(*),MIN(at),MAX(at) FROM samples"
            ).fetchone()
            if self.readings is None or self.readings[0] != stamp:
                rows = self.db.execute("SELECT data FROM samples ORDER BY at")
                self.readings = stamp, [json.loads(row[0]) for row in rows]
            return list(self.readings[1])

    def maintenance_plan(self, now, history=None, capture=None):
        with self.lock:
            if not self.state.get("predictive", True):
                return dict(
                    enabled=False, status="Off", ready=True, risk=None, window=None
                )
            prefs = self.state["prefs"]
            if history is None:
                history = self.history()
            window, risk, routine, end = predictive.schedule_windows(
                history,
                prefs,
                now,
                self.state.get("learning"),
                capture,
                self.known,
                self.state.get("learningPaused"),
            )
            m = self.metrics
            reason = self.care.reason
            if not m or m["at"] > now or m.get("offline") or m.get("unreadable"):
                reason = "Waiting for fresh host metrics"
            reason = reason or blocked(prefs, m, now)
            if self.playing > now or any(j["state"] == "Running" for j in self.jobs):
                reason = "Waiting for playback or jobs to finish"
            if not reason and not predictive.idle(m, prefs):
                reason = "Waiting for lower load"
            if not reason and routine and routine["at"] <= now + 1800:
                reason = "Leaving room for " + routine["name"].lower()
            overdue = self.cleanup_wait is not None and now - self.cleanup_wait >= DAY
            if not reason and window and window > now and not overdue:
                reason = "Waiting for the next idle window"
            status = reason or ("Idle now" if window else "Learning · using live load")
            if not self.state.get("cleanCache", True):
                status = "Cache cleanup off"
            elif now < self.next_cleanup:
                status = "Next check scheduled"
            return dict(
                enabled=True,
                status=status,
                ready=not reason,
                window=window,
                idleEnd=end,
                risk=risk,
                routine=routine,
                check=self.next_cleanup,
                trends=maintenance.hardware_trends(self, now, history),
            )

    def view(self, owner=True):
        with self.lock:
            history = self.history()
            jobs = [
                {
                    k: v
                    for k, v in j.items()
                    if k
                    in (
                        "id",
                        "state",
                        "reason",
                        "kind",
                        "count",
                        "priority",
                        "approved",
                        "routine",
                        "at",
                    )
                }
                for j in self.jobs
            ]
            if owner:
                for j, src in zip(jobs, self.jobs):
                    j["estimate"] = self.estimate(src)
                    j["path"] = src.get("path")
                    j["placement"] = src.get("placement", "Local server")
            return dict(
                jobs=jobs,
                indexed=self.state["indexed"],
                forecast=forecast(history),
                samples=len(history),
                **(
                    dict(
                        routines={
                            "feedback": learning.summary(
                                self.state.get("learning", {}), time.time()
                            ),
                            "index": self.state.get("dailyIndex", False),
                            "energy": self.state.get("energy", True),
                            "reserved": self.reserve_until
                            if self.reserve_until > time.time()
                            and self.state["care"]
                            and self.state.get("predictive", True)
                            else None,
                            "reports": predictive.daily_reports(history, time.time()),
                            "lastIndex": self.state["indexed"],
                            "indexStatus": self.index_status,
                            "indexSeconds": coordination.estimate(
                                self.state.get("durations", {}), "index"
                            ),
                            "windowEnd": self.window_end
                            if self.window_end and self.window_end > time.time()
                            else None,
                        },
                        predictive=self.maintenance_plan(time.time(), history),
                        storage=dict(
                            health=maintenance.disk_state(
                                self.disk_report, time.time()
                            ),
                            checked=self.disk_report.get("at"),
                            cleanup=self.state.get("cleanCache", True),
                            last=self.state.get("lastCleanup"),
                        ),
                        care=self.care.view(
                            self.metrics, self.state["care"], self.state["prefs"]
                        ),
                        prefs=self.state["prefs"],
                        rules=copy.deepcopy(self.state["rules"]),
                        events=self.state["events"],
                    )
                    if owner
                    else {}
                ),
            )

    def job(self, key):
        for j in self.jobs:
            if j["id"] == key:
                return j
        abort(404, "Job not found.")

    def estimate(self, job):
        return coordination.estimate(
            self.state.get("durations", {}), job["kind"], job.get("duration") or 1
        )

    def record_completion(self, job):
        elapsed = self.timing.pop(job["id"], 0)
        coordination.remember(
            self.state.setdefault("durations", {}),
            job["kind"],
            elapsed,
            job.get("duration") or 1,
        )

    def refresh_if_idle(self, now):
        # Called by the monitor under the queue lock, never by a dashboard read.
        if self.state.get("paused"):
            self.index_status = "Automation is paused"
            return
        if self.updates_first(now):
            self.index_status = "Waiting for a Harbor update"
            return
        if not (
            self.state.get("dailyIndex")
            and self.state["care"]
            and self.state.get("predictive", True)
        ):
            return
        latest = max(self.state["indexed"], self.state.get("lastDailyIndex", 0))
        if now - latest < DAY:
            self.index_status = "Already scheduled or completed in the past 24 hours"
            return
        if now < self.reserve_until or not coordination.fits(
            now, self.window_end, self.estimate({"kind": "index"})
        ):
            self.index_status = "Waiting for a longer idle window"
            return
        if (
            any(
                j["state"] not in DONE
                and (j["kind"] == "index" or j["state"] not in ("Paused", "Suggested"))
                for j in self.jobs
            )
            or sum(j["state"] not in DONE for j in self.jobs) >= 16
        ):
            self.index_status = "Waiting for queued work to finish"
            return
        self.index_status = "Daily refresh queued"
        self.state["lastDailyIndex"] = int(now)
        self.enqueue("index", routine=True)
        self.explain(
            "Maintenance",
            "Started the daily search refresh",
            "The server is idle and there is enough time to finish.",
            "Info",
            now,
        )

    def enqueue(self, kind, **kw):
        with self.lock:
            for old in self.jobs:
                if (
                    old["kind"] == kind
                    and old.get("key") == kw.get("key")
                    and old["state"] not in ("Failed", "Cancelled")
                ):
                    if (
                        old["state"] != "Ready"
                        or kind != "index"
                        and self.output(old).exists()
                    ):
                        return old
            if sum(j["state"] not in DONE for j in self.jobs) >= 16:
                abort(409, "Queue full. Finish or cancel another job.")
            auto = self.state["prefs"]["autoIndex" if kind == "index" else "autoMedia"]
            if kind == "index" and kw.get("routine"):
                auto = True
            job = dict(
                id=secrets.token_hex(10),
                kind=kind,
                at=int(time.time()),
                approved=auto,
                background=auto,
                state="Queued" if auto else "Suggested",
                reason="Waiting for capacity" if auto else "Approval required",
                count=0,
                priority=1 if kind == "index" else 2,
                **kw,
            )
            self.jobs.insert(0, job)
            for old in self.jobs[32:].copy():
                if old["state"] in DONE:
                    if old["kind"] != "index":
                        try:
                            self.output(old).unlink(missing_ok=True)
                        except PermissionError:
                            continue
                    self.jobs.remove(old)
            self.save(
                "Daily index refresh queued"
                if kw.get("routine")
                else kind + " · " + job["state"]
            )
            return job

    def output(self, j):
        return self.cache / (j["id"] + ".mp4")

    def control(self, key, action):
        with self.lock:
            job = self.job(key)
            if job["state"] in DONE:
                abort(409, "Job already finished.")
            if action == "prioritize":
                job["priority"] = 3 if job["priority"] != 3 else 1
            elif action in ("pause", "cancel"):
                if job.get("routine") and action == "cancel":
                    self.state["dailyIndex"] = False
                job.pop("eligible", None)
                if job["state"] in REMOTE:
                    release(job, "Stopped remotely")
                if self.child and job["id"] == self.process:
                    self.stop_child()
                job.update(
                    state="Paused" if action == "pause" else "Cancelled",
                    reason="By owner",
                )
                if job["kind"] == "index":
                    self.scanner = None
                    if action == "cancel":
                        with self.db:
                            self.db.execute("DROP TABLE IF EXISTS staging")
            elif action == "resume":
                if job["state"] in ("Running", *REMOTE):
                    abort(409)
                job["background"] = False
                job.pop("routine", None)
                job.update(approved=True, state="Queued", reason="Waiting for capacity")
            else:
                abort(400)
            if action == "cancel":
                self.timing.pop(key, None)
            if not self.child and not any(j["state"] == "Running" for j in self.jobs):
                self.slot.release()
            self.save(job["kind"] + " · " + action)

    def sample(self, m, now):
        m = dict(m, at=now)
        m["battery"], m["charge"] = care.power()
        if self.hardware:
            self.hardware.enrich(m)
        protected = {
            s.strip().lower()
            for s in self.state["prefs"]["processes"].split(",")
            if s.strip()
        }
        m["busy"] = bool(
            protected
            and any(
                (p.info["name"] or "").lower() in protected
                for p in psutil.process_iter(["name"])
            )
        )
        with self.lock:
            self.observe(m, now)
            if now - self.last >= 300:
                m = dict(
                    m,
                    playing=self.playing > now,
                    limited=bool(self.care.limit),
                    held=bool(self.care.reason),
                    focus=self.state["prefs"]["focus"],
                    working=any(j["state"] == "Running" for j in self.jobs),
                    rss=self.me.memory_info().rss,
                    session=self.session,
                    commit=self.commit,
                )
                self.last = now
                self.readings = None
                started = time.perf_counter()
                with self.db:
                    self.db.execute(
                        "INSERT OR REPLACE INTO samples VALUES (?,?)",
                        (now, json.dumps(m)),
                    )
                    self.db.execute("DELETE FROM samples WHERE at<?", (now - 14 * DAY,))
                self.commit = round(1000 * (time.perf_counter() - started), 1)

    def observe(self, m, now):
        with self.lock:
            self.metrics = m
            demand.observe(self, now)
            if m.get("offline"):
                self.scanner = None
            event = self.care.update(m, self.state["prefs"], now, self.state["care"])
            if (
                self.state["care"]
                and self.state.get("predictive", True)
                and self.reserve_until > now
                and not self.care.limit
            ):
                self.care.limit = "Reserving capacity for a busy hour"
            if self.state["care"] and self.state.get("predictive", True):
                # Slow Harbor's own work before the server runs short.
                self.care.limit = (
                    self.care.limit
                    or self.ahead
                    or ("Running warmer than usual" if self.warm else "")
                )
            if event:
                held = bool(self.care.reason)
                self.explain(
                    "Protection",
                    "Paused background work" if held else "Resumed background work",
                    self.care.reason or "Host readings stayed safe for one minute.",
                    now=now,
                )
                self.save(event)

    def index(self, j, batch):
        # Publish only completed scans. A cancelled refresh leaves search intact.
        alarm = None
        with self.db:
            if self.scanner is None:
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS staging(path TEXT PRIMARY KEY, size INTEGER, stamp INTEGER, scan TEXT)"
                )
                first = self.db.execute("SELECT scan FROM staging LIMIT 1").fetchone()
                if first and first[0] != j["id"]:
                    self.db.execute("DELETE FROM staging")
                self.unreadable = []
                self.scanner = self.library.items(
                    self.library.root, True, self.unreadable
                )
                self.remaining = self.db.execute(
                    "SELECT COUNT(*) FROM staging"
                ).fetchone()[0]
                self.cursor = 0
                j["count"] = self.remaining
            deadline = time.perf_counter() + indexing.MAX_SECONDS
            for i in range(batch):
                if i >= indexing.NORMAL and time.perf_counter() >= deadline:
                    return
                f = next(self.scanner, None)
                if f is None and not self.remaining:
                    self.scanner = None
                    # A drive that vanished during the scan is not a deletion.
                    self.library.check()
                    for hidden in self.unreadable:
                        # Neither is a folder that could not be opened this time.
                        name = hidden.relative_to(self.library.root).as_posix()
                        self.db.execute(
                            "INSERT OR IGNORE INTO staging SELECT path,size,stamp,? FROM files"
                            " WHERE path=? OR substr(path,1,?)=?",
                            (j["id"], name, len(name) + 1, name + "/"),
                        )
                    found = protect.compare(self.db)
                    lost = found["changed"] + found["missing"]
                    if j["at"] > self.state.get("guardReviewed", 0) and protect.bulk(
                        lost, found["total"]
                    ):
                        alarm = found
                    self.db.execute("DELETE FROM files")
                    self.db.execute("INSERT INTO files SELECT * FROM staging")
                    self.db.execute("DROP TABLE staging")
                    break
                if f is not None:
                    try:
                        if not f.is_file():
                            continue
                        stat = f.stat()
                    except FileNotFoundError:
                        continue
                    entry = (
                        f.relative_to(self.library.root).as_posix(),
                        stat.st_size,
                        stat.st_mtime_ns,
                    )
                if self.remaining:
                    saved = self.db.execute(
                        "SELECT rowid,path,size,stamp FROM staging WHERE rowid > ? ORDER BY rowid LIMIT 1",
                        (self.cursor,),
                    ).fetchone()
                    if f is None or not saved or saved[1:] != entry:
                        self.db.execute("DELETE FROM staging")
                        self.scanner = None
                        self.timing.pop(j["id"], None)
                        j.update(count=0, reason="Library changed · restarting scan")
                        return
                    self.cursor = saved[0]
                    self.remaining -= 1
                    j["reason"] = (
                        "Checking saved index"
                        if self.remaining
                        else "Resumed verified index"
                    )
                else:
                    self.db.execute(
                        "INSERT INTO staging VALUES (?,?,?,?)", (*entry, j["id"])
                    )
                    j["count"] += 1
            else:
                return
        if alarm:
            protect.raise_alarm(
                self, time.time(), alarm["changed"], alarm["missing"], alarm["total"]
            )
        self.state["indexed"] = j["at"]
        self.record_completion(j)
        self.index_status = "Library catalog refreshed"
        j.update(state="Ready", reason=self.index_status)
        if j.get("routine"):
            self.explain(
                "Maintenance", "Refreshed the search index", f"{j['count']} files checked."
            )
        self.save("Library index ready")

    def search(self, q):
        if not q:
            abort(400)
        with self.lock:
            return [
                dict(path=row[0], size=row[1])
                for row in self.db.execute(
                    "SELECT path,size FROM files WHERE instr(lower(path),lower(?)) ORDER BY path LIMIT 50",
                    (q,),
                )
            ]

    def stop_child(self, keep=False):
        if self.child:
            if self.child.poll() is None:
                self.child.kill()
            self.child.wait()
            if not keep:
                self.timing.pop(self.process, None)
                self.output(self.job(self.process)).with_suffix(".part.mp4").unlink(
                    missing_ok=True
                )
            self.child = None
            self.process = None

    def threads(self):
        """The power profile can only lower what live readings allow."""
        most = energy.profile(self.state)["threads"]
        allowed = 1 if self.care.limit else care.threads(self.metrics, self.state["prefs"])
        return min(allowed, most or allowed)

    def media(self, j):
        path = self.library.path(j["path"])
        if playback.signature(path) != j["stamp"]:
            raise ValueError("Source changed")
        output = self.output(j)
        temp = output.with_suffix(".part.mp4")
        if not self.child:
            if shutil.disk_usage(self.cache).free < j["reserve"] + 512 * 1024**2:
                j.update(state="Waiting", reason="Free space needed for playback cache")
                return
            self.child = subprocess.Popen(
                playback.command(
                    path,
                    j["recipe"],
                    temp,
                    threads=self.threads(),
                ),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **HIDDEN,
            )
            care.yield_to_foreground(self.child.pid)
            self.process = j["id"]
            self.started = self.progress_at = time.time()
            self.progress_size = 0
        elif self.child.poll() != None:
            ok = self.child.returncode == 0
            self.stop_child(keep=ok)
            if not ok:
                raise ValueError("Media conversion failed")
            temp.replace(output)
            j.update(state="Ready", reason="Ready to play")
            self.record_completion(j)
            self.save("Video ready")
        elif (
            time.time() - self.started > 7200
            or shutil.disk_usage(self.cache).free < 512 * 1024**2
        ):
            raise ValueError("Conversion time or storage limit reached")
        elif self.state["care"]:
            size = temp.stat().st_size if temp.exists() else 0
            if size != self.progress_size:
                self.progress_size, self.progress_at = size, time.time()
            elif time.time() - self.progress_at >= 600:
                self.stop_child()
                if j.get("retried"):
                    j.update(
                        state="Failed",
                        reason="Conversion stalled twice · check media tools",
                    )
                    self.save("Server care · conversion stalled again, retries stopped")
                else:
                    j.update(
                        state="Waiting",
                        retried=True,
                        reason="Conversion stalled · retry scheduled",
                    )
                    self.cooldown = time.time() + 60
                    self.save(
                        "Server care · stalled conversion stopped, retry in one minute"
                    )

    def tick(self, now):
        with self.lock:
            try:
                self._tick(now)
            finally:
                if not self.child and not any(
                    j["state"] == "Running" for j in self.jobs
                ):
                    self.slot.release()

    def _tick(self, now):
        self.pool.expire(now)
        self.pool.distribute(now)
        candidates = sorted(
            (
                j
                for j in self.jobs
                if j["approved"] and j["state"] in ("Running", "Queued", "Waiting")
            ),
            key=lambda j: (-j["priority"], j["at"]),
        )
        changed = False
        active = None
        for j in candidates:
            old = (j["state"], j["reason"])
            media = j["kind"] != "index"
            flexible = (
                j.get("background")
                and j["priority"] < 3
                and self.state.get("predictive", True)
            )
            reason = (
                "Automation is paused"
                if self.state.get("paused")
                else self.care.reason
                or blocked(self.state["prefs"], self.metrics, now, media and not flexible)
            )
            if (
                not reason
                and j.get("background")
                and j["priority"] < 3
                and not (media and old[0] == "Running")
            ):
                if orchestration.holding(self.state, now):
                    reason = "Waiting for apps to recover"
                elif causes.easing(self, now):
                    reason = "Waiting for shared server pressure to ease"
            if (
                not reason and self.hold_until > now and j["priority"] < 3
                and j.get("background") and not (media and old[0] == "Running")
                and incidents.enabled(self)
            ):
                reason = "Easing load to protect an app"
            if not reason and self.updates_first(now) and old[0] != "Running":
                reason = "Waiting for a Harbor update"
            if j.get("routine") and not reason:
                if not (
                    self.state.get("dailyIndex")
                    and self.state["care"]
                    and self.state.get("predictive", True)
                ):
                    reason = "Daily refresh disabled"
                elif now < self.reserve_until or not predictive.idle(
                    self.metrics, self.state["prefs"]
                ):
                    reason = "Daily refresh waiting for idle time"
            if (
                reason
                and not j.get("routine")
                and reason not in ("Quiet hours", "Checking stability", "Waiting for apps to recover")
            ):
                self.cooldown = now + 15
            if not reason and flexible and (not media or not self.child):
                if self.plan_at is None or not 0 <= now - self.plan_at < 90:
                    plan = self.maintenance_plan(now)
                    self.window_end = coordination.deadline(
                        plan, self.state["prefs"], now
                    )
                    self.idle_at = plan["window"]
                    self.plan_at = now
                if now < self.reserve_until:
                    reason = "Capacity reserved for a busy hour"
                elif old[0] != "Running" and not predictive.idle(
                    self.metrics, self.state["prefs"]
                ):
                    reason = "Waiting for lower load"
                else:
                    if self.idle_at and now < self.idle_at and now - j["at"] < DAY:
                        reason = "Waiting for the next idle window"
                    elif (
                        old[0] != "Running"
                        and now - j["at"] < DAY
                        and energy.waits(self.state, now)
                    ):
                        reason = "Waiting for your cheaper electricity hours"
                    elif not coordination.fits(
                        now,
                        self.window_end,
                        max(1, self.estimate(j) - self.timing.get(j["id"], 0)),
                    ):
                        reason = "Waiting for a longer idle window"
            if (not media or flexible) and self.playing > now:
                reason = "Video playback is active"
            if not reason and now < self.cooldown:
                reason = "Waiting for stable load"
            if self.child and self.process != j["id"]:
                reason = "Preparing video"
            if active and not reason:
                reason = "Higher priority work"
            if (
                not reason
                and flexible
                and not (media and old[0] == "Running")
                and incidents.defer(self, now)
            ):
                reason = "Waiting for a predicted app failure window to pass"
            if not reason and flexible and not (media and old[0] == "Running"):
                reason = demand.defer(self, now)
            if not reason and not self.slot.acquire():
                reason = "Backup verification in progress"
            if reason:
                if self.child and self.process == j["id"]:
                    self.stop_child()
                    reason += " · conversion will restart"
                if not media and (
                    self.metrics.get("battery")
                    or self.playing > now
                    or reason == "Quiet hours"
                ):
                    self.scanner = None
                if old[0] == "Running" and reason == "Video playback is active":
                    quiet.bump(self.state, now, playbackHolds=1)
                    self.explain(
                        "Playback",
                        "Paused background work for a video",
                        "Playback has priority over maintenance.",
                        now=now,
                    )
                j.update(state="Waiting", reason=reason)
            else:
                active = j
                if old[0] == "Running":
                    elapsed = min(5, max(0, now - getattr(self, "last_tick", now)))
                    self.timing[j["id"]] = self.timing.get(j["id"], 0) + elapsed
                self.last_tick = now
                j.pop("eligible", None)
                j.update(state="Running", reason="Processing locally")
                try:
                    self.library.check()
                except (HTTPException, OSError):
                    self.observe(dict(at=now, offline=True), now)
                    if self.child:
                        self.stop_child()
                    j.update(state="Waiting", reason=self.care.reason)
                    self.save()
                    return
                try:
                    if media:
                        self.media(j)
                        if j["state"] == "Waiting":
                            active = None
                    else:
                        if old[0] != "Running" or self.scanner is None:
                            self.pace.reset()
                        batch = self.pace.choose(self, j, now)
                        before = j.get("count", 0)
                        started = time.perf_counter()
                        self.index(j, batch)
                        ended = time.perf_counter()
                        if j["state"] == "Running" and self.scanner is not None:
                            self.pace.record(j["count"] - before, ended, ended - started)
                except (HTTPException, OSError, ValueError, sqlite3.Error):
                    if media:
                        self.stop_child()
                    else:
                        self.scanner = None
                    j.update(
                        state="Failed",
                        reason="Check source, storage and media tools.",
                    )
                    self.timing.pop(j["id"], None)
                    self.save(j["kind"] + " failed")
            if j["state"] == "Waiting" and j.get("deferredDay") != quiet.day(now):
                j["deferredDay"] = quiet.day(now)
                quiet.bump(self.state, now, deferred=1)
                changed = True
            changed |= old != (j["state"], j["reason"])
        if changed:
            self.save()
