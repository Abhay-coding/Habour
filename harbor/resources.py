"""Learn what apps normally need and give way before the server runs short."""

import json
import re
import time
from collections import defaultdict
from statistics import median

from werkzeug.exceptions import HTTPException

from harbor import prevention, trends
from harbor.engine import docker

DAY = 86400
MB = 1024**2
LOWERED = 128  # Docker's default is 1024. Shares matter only while apps compete.
CALM = 600
OBSERVE = 600
UNITS = dict(
    B=1,
    kB=1000,
    KiB=1024,
    MB=10**6,
    MiB=MB,
    GB=10**9,
    GiB=1024**3,
    TB=10**12,
    TiB=1024**4,
)


def tables(db):
    # A separate table, so an older version still works after a rollback.
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS traffic(at INTEGER, id TEXT, net INTEGER,"
            " disk INTEGER, PRIMARY KEY(at, id))"
        )


def size(text):
    match = re.fullmatch(r"([\d.]+)\s*([A-Za-z]+)", text.strip())
    if not match or match[2] not in UNITS:
        return None
    return int(float(match[1]) * UNITS[match[2]])


def both(text):
    values = [size(part) for part in text.split("/")]
    return None if None in values else sum(values)


def p95(values):
    return sorted(values)[int(0.95 * (len(values) - 1))]


def rate(rows, index):
    """Bytes per second from counters that restart with the container."""
    total = seconds = 0
    for a, b in zip(rows, rows[1:]):
        gap = b[0] - a[0]
        if 0 < gap <= 900 and None not in (a[index], b[index]) and b[index] >= a[index]:
            total += b[index] - a[index]
            seconds += gap
    return total / seconds if seconds >= 1800 else None


def apps(q, now):
    """Describe the usual needs of each app and compare them with the last half hour."""
    series, names, moved = defaultdict(list), {}, defaultdict(list)
    with q.lock:
        for target, name, at, mem, cpu in q.db.execute(
            "SELECT id,name,at,mem,cpu FROM services WHERE at>? AND at<=? ORDER BY at",
            (now - 14 * DAY, now),
        ):
            series[target].append((at, mem, cpu))
            names[target] = name
        for target, at, net, disk in q.db.execute(
            "SELECT id,at,net,disk FROM traffic WHERE at>? AND at<=? ORDER BY at",
            (now - 14 * DAY, now),
        ):
            moved[target].append((at, net, disk))
    result = []
    for target, rows in series.items():
        if now - rows[-1][0] >= 1800:
            continue
        recent = [r for r in rows if now - r[0] < 1800]
        usual = [r for r in rows if now - r[0] >= 1800]
        learned = len(usual) >= 144 and usual[-1][0] - usual[0][0] >= DAY
        item = dict(
            id=target,
            name=names[target],
            mem=round(median(r[1] for r in recent) / MB),
            cpu=round(median(r[2] for r in recent), 1),
            samples=len(rows),
            days=round((rows[-1][0] - rows[0][0]) / DAY, 1),
            learned=learned,
            excess="",
            net=rate(moved[target], 1),
            disk=rate(moved[target], 2),
        )
        if learned:
            mem, cpu = [r[1] for r in usual], [r[2] for r in usual]
            item.update(
                usualMem=round(median(mem) / MB),
                usualCpu=round(median(cpu), 1),
                meanCpu=round(sum(cpu) / len(cpu), 2),
            )
            if len(recent) >= 4:
                if (
                    item["mem"] > 1.5 * p95(mem) / MB
                    and item["mem"] - item["usualMem"] >= 200
                ):
                    item["excess"] = (
                        f"Uses {item['mem']} MB of memory. Usually {item['usualMem']} MB."
                    )
                elif item["cpu"] > max(50, 1.5 * p95(cpu)):
                    item["excess"] = (
                        f"Uses {item['cpu']:g}% of a processor core. Usually {item['usualCpu']:g}%."
                    )
        result.append(item)
    return sorted(result, key=lambda i: -i["mem"])


def unused(items, now):
    """Suggest a review only after a week of almost no activity."""
    return [
        dict(
            name=i["name"],
            text=f"Almost no activity in {i['days']:.0f} days. Holds {i['mem']} MB of memory.",
        )
        for i in items
        if i["learned"]
        and i["days"] >= 7
        and i["meanCpu"] < 0.5
        and i["mem"] >= 50
        and i["net"] is not None
        and i["net"] < 50
    ]


def ahead(history, prefs, now, horizon=1800):
    """Project a steady climb in memory or processor use to the owner's limit."""
    rows = [m for m in history[-13:] if 0 <= now - m["at"] <= 3900]
    if len(rows) < 9:
        return ""
    times = [m["at"] - rows[0]["at"] for m in rows]
    middle = sum(times) / len(times)
    spread = sum((t - middle) ** 2 for t in times)
    for key, label in (("ram", "Memory"), ("cpu", "Processor")):
        values = [m[key] for m in rows]
        level = sum(values) / len(values)
        slope = sum((t - middle) * v for t, v in zip(times, values)) / spread
        total = sum((v - level) ** 2 for v in values)
        # Only a consistent climb counts. A jumpy hour predicts nothing.
        if slope <= 0 or not total or slope**2 * spread / total < 0.8:
            continue
        left = prefs[key] - values[-1]
        if 0 < left / slope <= horizon:
            return f"{label} is filling and may reach your limit in {max(1, round(left / slope / 60))} minutes"
    return ""


def shares(target):
    return json.loads(
        docker(
            "inspect", "--format", "{{json .HostConfig.CpuShares}}", target, timeout=8
        )
    )


def apply(target, value):
    docker("update", "--cpu-shares", str(value), target, timeout=15)
    if shares(target) != value:
        raise ValueError("Docker did not keep the new priority")


def priority_holds(q, now):
    """Give an app two minutes at normal priority before trying a restart."""
    holds = {}
    for target, row in q.state.get("background", {}).items():
        if row.get("since"):
            holds[target] = "Restore processor priority before restarting"
    for target, rule in q.state["rules"].items():
        report = rule.get("report", {})
        restored = report.get("priorityRestored")
        if restored and not report.get("resolved") and 0 <= now - restored < 120:
            holds[target] = "Checking health after restoring processor priority"
    return holds


def priority_checks(q, now):
    checks = []
    for rule in q.state["rules"].values():
        report = rule.get("report", {})
        restored = report.get("priorityRestored")
        if not restored or not 0 <= now - restored < DAY:
            continue
        status = "Checking app health"
        if report.get("resolved"):
            status = "Stability verified"
        elif rule.get("alert") or report.get("paused"):
            status = "Needs attention"
        elif report["attempts"] > report["priorityAttempts"]:
            status = "Restart needed"
        checks.append({"name": rule["name"], "status": status, "at": restored})
    return checks


class Balancer:
    """Lower approved background apps while something important needs the processor."""

    def __init__(self):
        self.calm = None

    def pressing(self, q, now):
        if q.state["prefs"]["focus"] or q.metrics.get("busy"):
            return "a focus session"
        if q.playing > now:
            return "playback"
        if q.reserve_until > now:
            return "an expected busy hour"
        if q.ahead:
            return "rising load"
        return ""

    def step(self, q, engine, inventory, now, recovering=False):
        """Change at most one app per check, verify it and undo what did not help."""
        chosen = q.state.get("background", {})
        if not chosen or not inventory["online"]:
            return
        running = {c["id"]: c for p in inventory["projects"] for c in p["containers"]}
        with q.lock:
            for target in [t for t in chosen if t not in running]:
                # A replaced container starts with Docker's own default.
                del chosen[target]
                q.save()
        reason = "" if q.state.get("paused") else self.pressing(q, now)
        self.calm = None if reason else self.calm or now
        # Undo changes on failing apps before considering any new reductions.
        ordered = sorted(
            chosen.items(),
            key=lambda pair: (
                not (pair[1].get("since") and trends.failing(running[pair[0]]))
            ),
        )
        for target, row in ordered:
            failing = trends.failing(running[target])
            if row.get("since") and (
                row.get("remove")
                or failing
                or q.state.get("paused")
                or not reason
                and now - self.calm >= CALM
            ):
                harmed = failing and now - row["since"] <= OBSERVE
                self.restore(q, engine, target, row, now, harmed)
                return
            if row.get("remove"):
                with q.lock:
                    chosen.pop(target, None)
                    q.save()
                continue
            key = "shares:" + row["name"]
            if (
                reason
                and not recovering
                and now >= row.get("retryAfter", 0)
                and not row.get("since")
                and not (
                    q.state["rules"].get(target, {}).get("report")
                    and not q.state["rules"][target]["report"].get("resolved")
                )
                and not failing
                and running[target].get("state") == "running"
                and not prevention.given_up(q, key, now)
            ):
                self.lower(q, engine, target, row, now, reason)
                return

    def change(self, q, engine, target, value, row, now):
        if not engine.lock.acquire(blocking=False):
            return False
        try:
            item = engine.resolve(target, False)
            current = shares(target)
            if value == LOWERED:
                if (
                    item["state"] != "running"
                    or trends.failing(item)
                    or 0 < current <= LOWERED
                ):
                    return False
                # Approval can change while Docker is being queried.
                with q.lock:
                    if (
                        q.state.get("paused")
                        or q.state.get("background", {}).get(target) is not row
                        or row.get("remove")
                        or row.get("since")
                    ):
                        return False
                    row.update(original=current or 1024, since=int(now))
                    q.save()
            else:
                if current == value:
                    return True
                if current != LOWERED:
                    # An external change supersedes Harbor's saved priority.
                    with q.lock:
                        q.state["background"].pop(target, None)
                        q.save("Stopped managing a manually changed processor priority")
                    return False
            apply(target, value)
            return True
        finally:
            engine.lock.release()

    def lower(self, q, engine, target, row, now, reason):
        try:
            if not self.change(q, engine, target, LOWERED, row, now):
                return
        except (HTTPException, ValueError):
            with q.lock:
                self.strike(q, row, now)
                q.save()
            return
        q.explain(
            "Resources",
            f"Gave {row['name']} a lower priority",
            f"The processor is needed for {reason}. {row['name']} keeps running and uses what is left.",
            now=now,
            action="Lowered its processor priority",
        )

    def restore(self, q, engine, target, row, now, harmed=False):
        try:
            if not self.change(q, engine, target, row["original"], row, now):
                return
        except (HTTPException, ValueError):
            return  # Tried again at the next check.
        with q.lock:
            row.pop("since", None)
            report = q.state["rules"].get(target, {}).get("report")
            if report and not report.get("resolved"):
                report.update(
                    priorityRestored=int(now),
                    priorityAttempts=report["attempts"],
                    interrupted=True,
                )
                row["retryAfter"] = int(now + OBSERVE)
            if harmed:
                row["retryAfter"] = int(now + OBSERVE)
                self.strike(q, row, now)
            if row.get("remove"):
                q.state["background"].pop(target, None)
            q.save()
        q.explain(
            "Resources",
            f"Returned {row['name']} to normal priority",
            f"{row['name']} had a problem right after the change."
            if harmed
            else "Checking app health."
            if report and not report.get("resolved")
            else "The server is calm again.",
            "Failed" if harmed else "Info",
            now=now,
            action="Restored its earlier processor priority",
        )

    @staticmethod
    def strike(q, row, now):
        key = "shares:" + row["name"]
        memory = prevention.remembered(q, key, now)
        q.state["fixes"][key] = dict(memory, at=int(now), name=row["name"])
        prevention.strike(q, key, now, False)


def approve(q, engine, target, enabled):
    """The owner names an app as background work, or takes that back."""
    from flask import abort

    if type(enabled) is not bool or not isinstance(target, str):
        abort(400)
    item = engine.resolve(target, False) if enabled else None
    with q.lock:
        chosen = q.state.setdefault("background", {})
        if enabled:
            chosen.setdefault(target, dict(name=item["name"])).pop("remove", None)
        elif target in chosen:
            if chosen[target].get("since"):
                chosen[target]["remove"] = True  # Undo the change first.
            else:
                del chosen[target]
        q.save("Background app choices updated")


def allocation(q, now=None):
    """Say who uses what now, and what Harbor keeps free."""
    now = time.time() if now is None else now
    m, prefs = q.metrics, q.state["prefs"]
    if (
        not m
        or m.get("offline")
        or m.get("unreadable")
        or not 0 <= now - m.get("at", 0) <= 60
    ):
        return []
    own = [j for j in q.jobs if j["state"] == "Running"]
    view = q.care.view(m, q.state["care"], prefs)
    rows = [
        dict(
            name="Processor",
            used=round(m["cpu"]),
            limit=prefs["cpu"],
            text=f"Harbor uses up to {view['threads']} threads"
            if own
            else "Free for your apps",
        ),
        dict(
            name="Memory",
            used=round(m["ram"]),
            limit=prefs["ram"],
            text="New work waits above the limit",
        ),
    ]
    if m.get("gpu") is not None:
        rows.append(
            dict(
                name="Graphics",
                used=round(m["gpu"]),
                limit=prefs["gpu"],
                text="Never used by Harbor's own jobs",
            )
        )
    if m.get("capacity"):
        rows.append(
            dict(
                name="Storage",
                used=round(100 * m["taken"] / m["capacity"]),
                limit=None,
                text="Harbor's jobs read and write at low priority",
            )
        )
    return rows
