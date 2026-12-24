"""Fill a disposable server with months of plausible readings for screen checks."""

import json
import random
import time
from datetime import date, timedelta

from harbor import points, repairs

DAY = 86400
GB = 1024**3


def fill(app, base):
    q = app.extensions["compute"]
    draw = random.Random(7)
    now = int(time.time())
    today = date.fromtimestamp(now)

    def reading(at):
        local = time.localtime(at)
        playing = local.tm_wday >= 4 and local.tm_hour in (20, 21, 22)
        cpu = 45 if playing else draw.choice((4, 6, 9, 12))
        return dict(
            at=at,
            cpu=cpu,
            ram=58 if playing else 46,
            gpu=20 if playing else 0,
            temp=68 if playing else 51,
            battery=False,
            charge=100,
            busy=False,
            playing=playing,
            limited=False,
            held=False,
            focus=False,
            working=False,
            capacity=500 * GB,
            taken=int((410 - (now - at) / DAY * 0.9) * GB),
            rss=90 * 1024**2,
            session=now - 9 * DAY,
            commit=4,
            cores=8,
            disk=82,
            batteryHealth=dict(health=71, cycles=640, design=50000),
        )

    samples = [reading(at) for at in range(now - 14 * DAY + 300, now, 300)]
    days, hours = [], []
    for ago in range(119, -1, -1):
        day = today - timedelta(days=ago)
        stats = dict(
            samples=288,
            first=now - ago * DAY,
            load=11 + draw.random() * 4,
            cpu=8,
            ram=46,
            temp=71,
            idleTemp=52 if ago > 10 else 61,
            tempSlots=288,
            hot=0,
            high=6,
            away=2,
            chargeSlots=288,
            full=286,
            health=round(71 + ago * 0.02, 1),
            watts=None,
            wattSlots=0,
            taken=int((410 - ago * 0.9) * GB),
            capacity=500 * GB,
            rss=90 * 1024**2,
            commit=4,
            wear=12,
            copies=int((14 - ago * 0.05) * GB),
        )
        if ago in (2, 5):
            stats.update(watts=17.5, wattSlots=24)
        days.append(
            (
                day.isoformat(),
                json.dumps(stats),
                json.dumps(
                    dict(auto=2, manual=int(ago % 9 == 0), alerts=int(ago % 7 == 0))
                ),
            )
        )
        for hour in range(24):
            playing = (
                hour in (20, 21, 22) and day.weekday() >= 4 or hour == 21 and ago < 14
            )
            hours.append(
                (
                    day.isoformat(),
                    hour,
                    12,
                    12 * playing,
                    0,
                    0,
                    12 * (not playing),
                    45 if playing else 8,
                    46,
                    68 if playing else 51,
                )
            )
    apps = []
    for at in range(now - 9 * DAY, now, 600):
        late = now - at < 1800
        apps += [
            (at, "a" * 64, "Navidrome", int((900 if late else 180) * 1024**2), 1.4),
            (at, "b" * 64, "Immich", 820 * 1024**2, 12.0),
            (at, "c" * 64, "Old wiki", 210 * 1024**2, 0.1),
        ]
    apps += [
        (now - i * 300, "a" * 64, "Navidrome", 900 * 1024**2, 1.4) for i in range(6)
    ]
    with q.lock, q.db:
        q.db.executemany(
            "INSERT OR REPLACE INTO samples VALUES (?,?)",
            [(m["at"], json.dumps(m)) for m in samples],
        )
        q.db.executemany("INSERT OR REPLACE INTO daily VALUES (?,?,?)", days)
        q.db.executemany(
            f"INSERT OR REPLACE INTO habits VALUES ({','.join('?' * 10)})", hours
        )
        q.db.executemany("INSERT OR REPLACE INTO services VALUES (?,?,?,?,?)", apps)
        q.db.executemany(
            "INSERT OR REPLACE INTO traffic VALUES (?,?,?,?)",
            [
                (
                    r[0],
                    r[1],
                    (r[0] - now + 9 * DAY) * (2 if r[1][0] == "c" else 9000),
                    0,
                )
                for r in apps
            ],
        )
    for ago, outcome in (
        (12, "Verified"),
        (9, "Verified"),
        (4, "Verified"),
        (2, "Failed"),
    ):
        key = repairs.begin(
            q,
            now - ago * DAY,
            "Immich",
            "Failed health check",
            "Restarted the app",
            ["memory"],
            1,
        )
        repairs.finish(q, key, now - ago * DAY + 420, outcome)
    q.explain(
        "Protection",
        "Paused background work",
        "Cooling down",
        now=now - 5000,
        action="Held one job",
    )
    q.explain(
        "Maintenance",
        "Removed 3 unused playback copies",
        "812 MB freed. Originals were kept.",
        now=now - 90000,
    )
    q.metrics = dict(samples[-1], at=now)
    q.demand = dict(signal="Playback", start=now + 180, at=now, end=now + 480,
                    hits=4, days=5, applied=True)
    q.last = now
    q.state["learning"] = dict(
        shortResults=[dict(at=now - DAY, signal="Focused work", misses=2)],
        results=[
            dict(
                at=now - i * 5 * 3600,
                expected=["Playback"],
                actual=["Playback"] if i % 6 else [],
                unknown=[],
                reserved=True,
            )
            for i in range(1, 25)
        ]
    )
    q.state.update(
        rules={
            "f" * 64: {"name": "Navidrome", "status": repairs.WAITING, "attempts": 0},
            "e" * 64: {
                "name": "Immich",
                "attempts": 0,
                "waited": True,
                "dependencyName": "postgres",
                "dependencyCheck": {"since": now - 20, "members": ["db", "web"]},
                "status": "Dependency is back · checking the app again",
            },
            "d" * 64: {
                "name": "Paperless",
                "attempts": 0,
                "due": now + 90,
                "report": {
                    "started": now - 30,
                    "attempts": 0,
                    "diagnosis": "Docker health check failed",
                    "waitPlan": {"typical": 60, "until": now + 90},
                },
            },
            "c" * 64: dict(
                name="Jellyfin",
                attempts=1,
                status="Verifying stability",
                healthy_since=now - 360,
                verified_at=now,
                report=dict(
                    started=now - 420,
                    attempts=1,
                    watch=900,
                    watchRepeats=1,
                    diagnosis="Docker health check failed",
                ),
            ),
        },
        fixes={
            "leak:Grafana": {
                "name": "Grafana", "at": now - DAY - 900, "check": now - 900,
                "detail": "Waiting for three fresh readings spanning at least ten minutes.",
            },
        },
        power=dict(idle=9, busy=38, price=7.5, currency="₹", cheapStart=23, cheapEnd=6),
        profile="balanced",
        guard=dict(at=now - 1800, changed=420, missing=35, total=1480, sampled=False),
        checks=[dict(at=now - i * 7 * DAY, ok=i != 3) for i in range(6)],
        background={"b" * 64: dict(name="Immich", since=now - 60, original=1024)},
    )
    for ago in (420, 300, 120):
        repairs.reserve_restart(q, "c" * 64, now - ago)
    q.state["learning"]["incident"] = {
        "name": "Photos", "target": "photos", "condition": "memory",
        "peers": {"music": "Music"},
        "days": 4, "session": q.session, "last": now, "samples": 3, "applied": True, "at": now - 120, "end": now + 1100,
    }
    q.state["learning"]["incidentHistory"] = [{
        "name": "Photos", "target": "photos", "condition": "cpu",
        "at": now - 3600, "day": today.isoformat(), "slot": 32, "until": now + 6 * DAY,
    }]
    q.state["rules"]["photos"] = {"name": "Photos", "report": {
        "priorityRestored": now - 600, "priorityAttempts": 0, "attempts": 0,
        "resolved": now - 120, "started": now - 650, "diagnosis": "Health check failed",
    }}
    q.state["rules"]["radio"] = {"name": "Radio", "pressureCheck": {"since": now - 120, "first": now, "signals": ["memory"]}}
    q.state["rules"]["db"] = {"name": "Postgres", "chain": {
        "since": now - 180, "members": ["api", "web"], "stable": 1, "count": 3,
        "status": "Checking recovery",
    }}
    q.state["rules"]["music"] = {"name": "Music", "attempts": 0, "report": {
        "diagnosis": "Docker health check failed", "started": now - 30,
        "attempts": 0, "limit": 1, "strategy": {"returns": 2, "seconds": 5400},
    }}
    q.state["prevent"] = True
    q.state["recoveryWindow"] = {
        "start": now, "order": ["db", "music"], "members": ["db", "music"]
    }
    q.refresh_holds["photos"] = {
        "name": "Photos", "status": "Deferred",
        "detail": "Dependency postgres is missing or unhealthy.",
    }
    q.refresh_holds["example"] = {
        "name": "Audiobookshelf", "status": "Deferred",
        "detail": "Waiting for a day of sustained growth since the app last started.",
    }
    q.causes = [
        dict(
            key="app-db",
            title="postgres is failing",
            confidence="Confirmed",
            why="immich, paperless need postgres, which is not running.",
            symptoms=["immich", "paperless"],
            action="Fix postgres first. Apps that need it usually recover afterwards.",
            other=[],
        )
    ]
    q.save()
    points.capture(base, "Healthy configuration", now)
