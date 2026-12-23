"""Accelerated reliability runs. Real Harbor code, a virtual clock and a simulated host.

    python -m tests.soak --days 30

Only Docker, the hardware readings and the passage of time are simulated.
"""

import argparse
import contextlib
import json
import random
import sys
import tempfile
import time
import traceback
from collections import defaultdict
from pathlib import Path
from unittest import mock

import psutil

from harbor import (
    admin,
    autonomy,
    maintenance,
    points,
    prevention,
    recovery,
    resources,
    server,
)

HOUR, DAY = 3600, 86400
GB, MB = 1024**3, 1024**2
START = time.mktime((2030, 1, 7, 0, 0, 0, 0, 0, -1))


class World:
    """A small laptop with three apps. Problems are injected by the hour."""

    def __init__(self, folder, days, seed=1):
        self.folder, self.days = Path(folder), days
        self.random = random.Random(seed)
        self.now = START
        self.apps = {
            "d" * 64: dict(name="db", needs=[]),
            "e" * 64: dict(name="photos", needs=["d" * 64]),
            "f" * 64: dict(name="music", needs=[]),
        }
        for app in self.apps.values():
            app.update(
                state="running", status="Up", broken=False, mem=200 * MB, shares=0
            )
        self.docker = self.drive = True
        self.restarts = defaultdict(list)
        self.violations = []
        self.downtime, self.repairs = [], []
        self.failed_at = {}
        self.cost = []
        self.saved = {}
        self.starts = 0
        self.warm = 0
        self.routine = 20
        self.paused = self.focus = False
        self.used = 200 * GB

    # Simulated Docker.

    def container(self, key):
        app = self.apps[key]
        return dict(
            id=key,
            name=app["name"],
            service=app["name"],
            project="stack_v1",
            state=app["state"],
            status=app["status"],
            image="x",
            ports="",
        )

    def overview(self, owner=False):
        rows = [self.container(k) for k in self.apps] if self.docker else []
        bad = any("unhealthy" in r["status"] or r["state"] != "running" for r in rows)
        return dict(
            enabled=True,
            online=self.docker,
            power=False,
            projects=[
                dict(
                    name="stack",
                    status="Needs attention" if bad else "Running",
                    containers=rows,
                    ports=[],
                )
            ],
        )

    def classify(self, key):
        app = self.apps[key]
        if app["state"] == "exited":
            stopped = app["status"].startswith("Exited (0)")
            return (
                ("held", [], "Stopped")
                if stopped
                else ("failure", [], "Unexpected exit (code 1).")
            )
        if "unhealthy" in app["status"]:
            return "failure", [], "Docker health check failed. Check app logs."
        return "healthy", [], ""

    def prerequisites(self, engine, library, project, container, instances, mounts):
        if not self.drive:
            return "Library drive unavailable"
        for need in self.apps[container["id"]]["needs"]:
            if self.classify(need)[0] != "healthy":
                return "Dependency db is missing or unhealthy"
        return ""

    def call(self, *args, **kw):
        if args[0] == "restart":
            return self.restart(args[1])
        if args[0] == "inspect":
            return str(self.apps[args[-1]]["shares"])
        if args[0] == "update":
            self.apps[args[-1]]["shares"] = int(args[2])
            return ""
        if args[0] == "stats":
            return "\n".join(
                json.dumps(
                    dict(
                        ID=k,
                        MemUsage=f"{self.apps[k]['mem'] / MB:.1f}MiB / 8GiB",
                        CPUPerc="1.50%",
                        NetIO=f"{int(self.now - START)}kB / 1kB",
                        BlockIO="1MB / 1MB",
                    )
                )
                for k in args
                if k in self.apps
            )
        raise AssertionError(args)

    def restart(self, key):
        app, q = self.apps[key], self.q
        recent = [at for at in self.restarts[key] if self.now - at < HOUR]
        self.expect(len(recent) < 3, "more than three restarts in an hour")
        self.expect(not self.paused, "restarted an app while paused")
        self.expect(key in q.state["rules"], "restarted an app without approval")
        self.expect(
            app["state"] == "running" or "Exited (0)" not in app["status"],
            "restarted a stopped app",
        )
        self.expect(self.docker and self.drive, "restarted an app without its drive")
        self.restarts[key].append(self.now)
        if not app["broken"]:
            app.update(state="running", status="Up", mem=200 * MB)
            self.settle()
        return ""

    def expect(self, ok, text):
        if not ok:
            self.violations.append(f"day {(self.now - START) / DAY:.2f}: {text}")

    # Events.

    def fail(self, name, status="Exited (1)", broken=False):
        for key, app in self.apps.items():
            if app["name"] == name and app["state"] == "running":
                crashed = status.startswith("Exited")
                app.update(
                    state="exited" if crashed else "running",
                    status=status,
                    broken=broken,
                )
        self.settle()

    def settle(self):
        """Apps fail with their database and recover once it is back."""
        for app in self.apps.values():
            if app["needs"]:
                down = any(self.classify(n)[0] != "healthy" for n in app["needs"])
                app["status"] = "Up (unhealthy)" if down else "Up"

    def track(self):
        for key in self.apps:
            bad = self.docker and self.classify(key)[0] == "failure"
            if bad and key not in self.failed_at:
                self.failed_at[key] = self.now
            elif not bad and self.docker and key in self.failed_at:
                self.downtime.append(self.now - self.failed_at.pop(key))

    def events(self, day):
        """Deterministic timetable. Weekly problems repeat so learning can matter."""
        plan = {
            3: lambda: self.fail("db"),
            9: lambda: setattr(self, "docker", day % 5 != 2),
            10: lambda: setattr(self, "docker", True),
            13: lambda: setattr(self, "drive", day % 6 != 4),
            14: lambda: setattr(self, "drive", True),
            16: lambda: (
                self.fail("music", "Up (unhealthy)", broken=day % 7 == 3)
                if day % 3 == 0
                else None
            ),
            18: lambda: self.owner("pause", day % 9 == 5),
            19: lambda: self.owner("pause", False),
            22: lambda: self.fix() if day % 7 == 4 else None,
        }
        return plan

    def owner(self, action, enabled):
        if action == "pause" and self.paused != enabled:
            self.paused = enabled
            autonomy.pause(self.q, enabled)

    def fix(self):
        for app in self.apps.values():
            if app["broken"]:
                app.update(broken=False, state="running", status="Up")
        self.settle()

    # Host.

    def reading(self):
        local = time.localtime(self.now)
        playing = local.tm_hour == self.routine
        noise = self.random.random() * 6
        return dict(
            cpu=round((55 if playing else 6) + noise, 1),
            ram=46 + noise,
            gpu=0,
            cores=4,
            temp=round(50 + noise + (12 if playing else 0) + self.warm, 1),
            disk=50,
            capacity=500 * GB,
            taken=int(self.used),
            used=1,
            total=2,
        ), playing

    def boot(self):
        self.starts += 1
        self.app = server.create_app(self.folder)
        self.app.config["MONITOR"] = True
        self.q, self.pilot = (
            self.app.extensions["compute"],
            self.app.extensions["autonomy"],
        )
        engine = self.app.extensions["engine"]
        # Harbor logs a failed automation check and carries on. Here it is a finding.
        self.app.logger.warning = lambda text, *a: self.expect(
            False, text % a + "\n" + traceback.format_exc(limit=-4)
        )
        engine.enabled = True
        engine.overview, engine.resolve = (
            self.overview,
            lambda key, owner: self.container(key),
        )
        if self.starts == 1:
            client = self.app.test_client()
            client.post(
                "/api/v1/setup",
                headers={"X-Harbor": "1"},
                json=dict(
                    name="Soak",
                    password="soak-only-password",
                    code=self.app.config["SETUP_CODE"],
                ),
            )
            self.approve()
            self.q.state.update(dailyIndex=True, prevent=True)
            for i in range(60):
                (self.folder / "Library" / f"file{i}.txt").write_text(str(i))
            self.q.save()

    def approve(self):
        for key, item in self.apps.items():
            self.q.state["rules"][key] = dict(
                attempts=0, status="Monitoring", name=item["name"]
            )
        self.q.save()

    def crash(self):
        """Lose power: no clean shutdown, a gap in the readings and a fresh process."""
        self.pilot.thread and self.pilot.thread.join(60)
        self.q.db.close()
        self.now += 40 * 60
        self.boot()
        self.paused = bool(self.q.state.get("paused"))
        # An old copy must not bring back permissions. The owner approves again.
        self.expect(not self.q.state["rules"], "restored approvals from an old copy")
        self.approve()
        self.expect(self.q.state["dailyIndex"], "lost settings after a crash")

    def step(self, gap):
        self.now += gap
        library = self.q.library
        if not self.drive:
            self.q.observe(dict(at=self.now, offline=True), self.now)
        else:
            readings, playing = self.reading()
            if playing:
                self.q.playing = self.now + 400
            self.q.sample(readings, self.now)
        with mock.patch.object(
            library, "check", side_effect=None if self.drive else OSError("gone")
        ):
            for _ in range(6):
                self.q.tick(self.now)
                if not any(j["state"] == "Running" for j in self.q.jobs):
                    break
            started = time.perf_counter()
            self.app.extensions["monitor"]()
            self.cost.append(time.perf_counter() - started)
        if self.pilot.thread:
            self.pilot.thread.join(60)
        self.track()
        self.check()

    def check(self):
        q = self.q
        self.expect(len(q.state["events"]) <= 40, "event list keeps growing")
        self.expect(
            len(q.state.get("failures", [])) <= 300, "failure log keeps growing"
        )

    def busy(self):
        rules = self.q.state["rules"].values()
        return bool(self.failed_at) or any(
            r.get("report")
            and not r["report"].get("resolved")
            and not r["report"].get("paused")
            for r in rules
        )

    def run(self):
        self.boot()
        rss = []
        for day in range(self.days):
            plan = self.events(day)
            if day == self.days * 2 // 3:
                self.routine = 11  # The owner's habits change.
            self.warm = max(0, (day - 20) * 1.2)  # A fan slowly fills with dust.
            for hour in range(24):
                end = START + day * DAY + (hour + 1) * HOUR
                if self.now >= end:
                    continue
                if hour in plan:
                    plan[hour]()
                if hour == 5:
                    self.backup(day)
                if hour == 7 and day % 8 == 6:
                    self.damage()
                    self.crash()
                self.used += 0.02 * GB
                while self.now < end:
                    self.step(60 if self.busy() else 300)
            rss.append(psutil.Process().memory_info().rss // MB)
        return self.report(rss)

    def backup(self, day):
        ok = day % 10 != 7
        (self.folder / "backup.json").write_text(
            json.dumps(
                dict(
                    status="Verified" if ok else "Backup failed",
                    verified=int(self.now),
                    snapshot="a" * 64,
                )
            )
        )
        if day % 7 == 1:
            (self.folder / "backup-check.json").write_text(
                json.dumps(
                    dict(
                        snapshot="a" * 64,
                        at=int(self.now),
                        result="Passed",
                        startup=True,
                    )
                )
            )

    def damage(self):
        """Break the live settings and one recovery point before the next start."""
        saved = points.points(self.folder)
        self.expect(bool(saved), "no recovery point before damage")
        if len(saved) > 1:
            (self.folder / "recovery-points" / (saved[0]["id"] + ".json")).write_text(
                "{"
            )
        (self.folder / "compute.json").write_text("{}")

    def report(self, rss):
        q, now = self.q, self.now
        self.fix()
        rows = autonomy.trends.daily(q)
        view = autonomy.overview(
            q, self.folder, self.app.extensions["engine"], self.pilot.updater, now
        )
        tables = {
            t: q.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in (
                "samples",
                "journal",
                "daily",
                "habits",
                "services",
                "traffic",
                "repairs",
            )
        }
        for name, limit in dict(
            samples=4100, journal=2000, daily=400, services=3 * 4100, traffic=3 * 4100
        ).items():
            self.expect(tables[name] <= limit, f"{name} keeps growing")
        self.expect(
            (self.folder / "compute.json").stat().st_size < 400_000,
            "settings keep growing",
        )
        files = len(list((self.folder / "Library").glob("*.txt")))
        self.expect(files == 60, "library files changed")
        if len(rss) > 3:
            self.expect(
                rss[-1] - rss[2] < 60, f"memory grew from {rss[2]} to {rss[-1]} MB"
            )
        cost = sorted(self.cost)
        result = dict(
            days=self.days,
            checks=len(cost),
            starts=self.starts,
            violations=self.violations,
            failures=len(self.downtime),
            restarts=sum(map(len, self.restarts.values())),
            meanMinutesToRecover=round(sum(self.downtime) / len(self.downtime) / 60, 1)
            if self.downtime
            else None,
            checkMs=dict(
                median=round(1000 * cost[len(cost) // 2], 1),
                p99=round(1000 * cost[int(len(cost) * 0.99)], 1),
            ),
            overheadPercent=round(100 * sum(cost) / len(cost) / 60, 2),
            memoryMb=[rss[0], rss[-1]],
            rows=tables,
            measures=view["measures"],
            confidence=view["learned"]["confidence"],
            patterns=[p["text"] for p in view["learned"]["patterns"]],
            changes=view["learned"]["changes"],
            repairs=view["repairs"]["totals"],
            hardware=[f"{i['name']}: {i['status']}" for i in view["longevity"]],
            reliability=view["reliability"]["score"],
            daysRecorded=len(rows),
        )
        q.db.close()
        return result


@contextlib.contextmanager
def simulated(world):
    real = time.time
    with (
        mock.patch.object(time, "time", lambda: world.now),
        mock.patch.object(recovery, "classification", world.classify),
        mock.patch.object(recovery, "check_dependencies", world.prerequisites),
        mock.patch.object(maintenance, "disk_report", lambda: {}),
        mock.patch.object(
            admin.causes,
            "dependencies",
            lambda e, i: (
                {k: a["needs"] for k, a in world.apps.items()} if world.docker else {}
            ),
        ),
        mock.patch.object(recovery, "docker", world.call),
        mock.patch.object(prevention, "docker", world.call),
        mock.patch.object(prevention, "started_at", lambda key: max(world.restarts[key], default=START - 4 * DAY)),
        mock.patch.object(resources, "docker", world.call),
        mock.patch.object(autonomy, "docker", world.call),
    ):
        yield real


def soak(folder, days, seed=1):
    world = World(folder, days, seed)
    with simulated(world):
        return world.run()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        outcome = soak(directory, options.days, options.seed)
    print(json.dumps(outcome, indent=2))
    sys.exit(bool(outcome["violations"]))
