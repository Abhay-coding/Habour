"""Storage maintenance for a single host. Only tracked playback copies are disposable."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from werkzeug.exceptions import HTTPException

from harbor import coordination, demand, laptop, learning, playback, predictive
from harbor.storage import linked

DAY = 86400


def windows_health(value):
    # Windows PowerShell may serialize CIM enums as labels or numeric codes.
    return {
        0: True,
        1: False,
        2: False,
        "Healthy": True,
        "Warning": False,
        "Unhealthy": False,
    }.get(value)


def disk_report():
    try:
        if os.name == "nt":
            raw = laptop.windows_tool(
                "WindowsPowerShell/v1.0/powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                """$ErrorActionPreference='Stop'
                $rows = @(Get-CimInstance -Namespace root/Microsoft/Windows/Storage -ClassName MSFT_PhysicalDisk | ForEach-Object {
                    $disk = $_
                    $r = $null
                    try { $r = $disk | Get-StorageReliabilityCounter -ErrorAction Stop } catch {}
                    [pscustomobject]@{
                        DeviceId=$disk.DeviceId
                        HealthStatus=$disk.HealthStatus
                        UniqueId=$disk.UniqueId
                        Wear=$r.Wear
                        Reads=$r.ReadErrorsUncorrected
                        Writes=$r.WriteErrorsUncorrected
                    }
                })
                ConvertTo-Json -InputObject $rows -Compress""",
            )
            disks = {}
            for item in json.loads(raw):
                uid = item.get("UniqueId")
                disks["Disk " + str(item["DeviceId"])] = {
                    "passed": windows_health(item["HealthStatus"]),
                    "id": hashlib.sha256(uid.encode()).hexdigest() if uid else None,
                    "wear": item.get("Wear"),
                    "reads": item.get("Reads"),
                    "writes": item.get("Writes"),
                }
            return dict(at=int(time.time()), disks=disks)
        path = Path("/run/harbor-smart.json")
        return dict(
            at=int(path.stat().st_mtime), disks=json.loads(path.read_text("utf8"))
        )
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return {}


def disk_state(report, now):
    disks = report.get("disks")
    if not isinstance(disks, dict) or not disks:
        return "Unavailable"
    if not 0 <= now - report["at"] <= DAY:
        return "Stale"
    values = [d.get("passed") if isinstance(d, dict) else None for d in disks.values()]
    if any(v is False for v in values):
        return "Needs attention"
    return "Healthy" if all(v is True for v in values) else "Incomplete"


def clean(q, now):
    with q.lock:
        if (
            not q.state.get("cleanCache", True)
            or q.playing > now
            or linked(q.cache)
            or os.path.ismount(q.cache)
        ):
            return
        usage = shutil.disk_usage(q.cache)
        cutoff = now - (1 if usage.free <= usage.total / 10 else 7) * DAY
        count = total = 0
        for job in list(q.jobs):
            if job["kind"] not in ("transcode", "remux") or job["state"] != "Ready":
                continue
            if not re.fullmatch("[a-f0-9]{20}", job["id"]):
                continue
            try:
                path = q.output(job)
                if linked(path) or not path.is_file():
                    continue
                stat = path.stat()
                if (
                    stat.st_nlink != 1
                    or max(stat.st_mtime, job.get("played", 0)) > cutoff
                ):
                    continue
                source = q.library.path(job["path"])
                if not source.is_file() or playback.signature(source) != job["stamp"]:
                    continue
                path.unlink()
            except (OSError, HTTPException, KeyError):
                continue
            q.jobs.remove(job)
            count += 1
            total += stat.st_size
        if count:
            q.state["lastCleanup"] = dict(at=int(now), count=count, bytes=total)
            q.explain(
                "Maintenance",
                f"Removed {count} unused playback copies",
                f"{total // 1024**2} MB freed. Originals were kept.",
                now=now,
            )
            q.save(
                f"Storage care · removed {count} unused playback copies ({total} bytes)"
            )


def inspect(q, now):
    # Never hold the queue lock while waiting for an external disk provider.
    if now >= q.next_disk_check:
        report = disk_report()
        with q.lock:
            q.disk_report = report
            if disk_state(report, now) not in ("Unavailable", "Stale"):
                prior = q.state.get("driveCounters", {})
                current = predictive.counters(report, prior)
                if current != prior:
                    q.state["driveCounters"] = current
                    q.save()
            q.next_disk_check = now + (900 if report else 300)
    with q.lock:
        if not q.state.get("cleanCache", True) or q.state.get("paused"):
            q.cleanup_wait = None
        elif now >= q.next_cleanup:
            if q.cleanup_wait is None:
                q.cleanup_wait = now
            if q.maintenance_plan(now)["ready"]:
                clean(q, now)
                q.next_cleanup = now + 3600
                q.cleanup_wait = None


def hardware_trends(q, now, history):
    fresh = disk_state(q.disk_report, now) not in ("Unavailable", "Stale")
    return {
        "disk": predictive.drive_trend(
            q.disk_report if fresh else {}, q.state.get("driveCounters", {}), now
        ),
        "battery": predictive.battery_trend(history, now),
    }


def alerts(q, now, window=None):
    issues = {}
    state = disk_state(q.disk_report, now)
    if state == "Needs attention":
        issues["disk-health"] = (
            "Disk health warning · check drives and independent backups"
        )
    if state == "Stale":
        issues["disk-stale"] = (
            "Disk health report is over a day old or has an invalid timestamp"
        )
    with q.lock:
        history = q.history()
        model = q.state.setdefault("learning", {})
        studying = not q.state.get("learningPaused")
        changed = studying and learning.settle(model, history, now)
        capture = {}
        plan = q.maintenance_plan(now, history, capture)
        risk = plan["risk"]
        reserved = q.reserve_until
        if not plan["enabled"] or not q.state["care"]:
            q.reserve_until = 0
        elif q.state.get("paused"):
            q.reserve_until = 0
        elif risk and 0 < risk["at"] - now <= 1800 and 0 <= now - q.last <= 600:
            q.reserve_until = risk["at"] + 3600
        routine = plan.get("routine")
        if (
            routine
            and q.state["care"]
            and not q.state.get("paused")
            and routine["at"] <= now + 1800
            and 0 <= now - q.last <= 600
        ):
            q.reserve_until = max(q.reserve_until, routine["at"] + 3600)
        demand.update(q, history, now)
        if q.reserve_until > now and reserved <= now:
            q.explain(
                "Scheduling",
                "Reserved capacity for a busy hour",
                f"{(routine or {}).get('name') or 'High load'} is usual at this time.",
                now=now,
            )
            changed = True
        if studying and capture and 0 < capture["at"] - now <= 1800 and 0 <= now - q.last <= 600:
            changed |= learning.record(
                model,
                capture["at"],
                capture["expected"],
                q.state["prefs"],
                q.reserve_until > capture["at"],
            )
        if changed:
            q.save()
        q.window_end = coordination.deadline(plan, q.state["prefs"], now)
        q.plan_at = now
        q.idle_at = plan.get("window")
        if window is not None:
            window["end"] = q.window_end
            window["ready"] = bool(
                plan["enabled"]
                and plan["ready"]
                and not q.state.get("paused")
                and q.reserve_until <= now
                and q.care.limit != "Approaching heat limit"
                and state != "Needs attention"
                and not plan["trends"]["disk"]["warning"]
                and (not risk or risk["at"] - now > 3600)
            )
            if not window["ready"] and q.state.get("dailyIndex"):
                q.index_status = "Waiting for safe idle conditions"
        for key, trend in plan.get("trends", {}).items():
            if trend["warning"]:
                issues["trend-" + key] = trend["text"]
    if 0 <= now - q.last <= 600:
        if risk and 0 < risk["at"] - now <= 3600:
            hour = time.strftime("%H:%M", time.localtime(risk["at"]))
            issues["predicted-load"] = (
                f"{risk['resources']} load often reaches your limit around {hour} server time"
            )
        days = q.capacity_days(history)
        if days is not None and days <= 7:
            issues["capacity"] = "Library may fill within seven days"
    return issues
