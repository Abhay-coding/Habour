"""Encrypted backup and recovery using a dedicated restic repository."""

import argparse
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from werkzeug.exceptions import HTTPException

from harbor.background import HIDDEN
from harbor import coordination
from harbor.engine import write
from harbor.transfer import check_kit, transfer

TAG = "harbor-recovery-v1"


def status(base):
    try:
        report = json.loads((base / "backup.json").read_text("utf8"))
    except FileNotFoundError:
        return dict(status="Not configured", verified=0)
    except (OSError, ValueError):
        return dict(status="Report unavailable", verified=0)
    if (
        not isinstance(report, dict)
        or not isinstance(report.get("status"), str)
        or type(report.get("verified")) not in (int, float)
    ):
        return dict(status="Report unavailable", verified=0)
    try:
        check = json.loads((base / "backup-check.json").read_text("utf8"))
        if (
            isinstance(check, dict)
            and check.get("snapshot")
            and check["snapshot"] == report.get("snapshot")
            and check.get("result") in ("Passed", "Failed")
            and type(check.get("at")) is int
        ):
            report.update(
                recheck=check["result"],
                checked=check["at"],
                startup=check.get("startup") is True,
                selected=check.get("selected") or {},
            )
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        report["recheck"] = "Unavailable"
    if report["status"] == "Verified" and time.time() - report["verified"] > 36 * 3600:
        report["status"] = "Backup overdue"
    return report


def coverage(library):
    """Describe the last restored kit, never infer its contents from live volumes."""
    report = status(library.base)
    recorded = report.get("coverage") or {}
    apps = recorded.get("apps", {})
    active = {p.parent.name for p in (library.base / "projects").glob("*/current.json")}
    rows = []
    for name in sorted(active | set(apps)):
        match = re.fullmatch(r"snap-(\d{1,12})-[a-f0-9]+", apps.get(name, ""))
        at = int(match[1]) if match else None
        rows.append(dict(name=name, active=name in active, at=at,
                         stale=not at or not 0 <= time.time() - at <= 36 * 3600))
    return dict(status=report["status"], verified=report["verified"],
                check=report.get("recheck"), checked=report.get("checked"),
                external=bool(library.mount), files=recorded.get("files"), apps=rows)


def duplicate_groups(library):
    """Review matching content in the last verified backup without modifying files."""
    baseline = library.base / "last-inventory.json"
    if not baseline.is_file():
        return []
    files = json.loads(baseline.read_text("utf8"))
    groups = {}
    for name, digest in files.items():
        if digest and name.startswith("Library/"):
            groups.setdefault(digest, []).append(name[8:])
    result = []
    for names in groups.values():
        if len(names) < 2:
            continue
        existing = []
        for name in names:
            try:
                path = library.path(name)
                if path.is_file():
                    existing.append(library.info(path))
            except (HTTPException, OSError):
                continue
        if len(existing) > 1:
            result.append(existing)
    return result


def suspicious(previous, current):
    files = [p for p in previous if p.startswith("Library/") and not p.endswith("/")]
    changed = sum(previous[p] != current.get(p) for p in files)
    return changed >= 20 and changed * 4 >= len(files)


def restic(*args, cwd=None):
    return subprocess.run(
        ["restic", *args],
        cwd=cwd,
        check=True,
        stdout=subprocess.PIPE,
        timeout=86400,
        **HIDDEN,
    ).stdout


def snapshots():
    return json.loads(restic("snapshots", "--tag", TAG, "--json")) or []


def restore(snapshot, target):
    if not re.fullmatch("[a-f0-9]{64}", snapshot):
        raise ValueError("Use a full snapshot ID from the list")
    restic("restore", snapshot, "--target", str(target))
    return check_kit(target / "kit")


@contextmanager
def snapshot_source(home):
    """Optionally keep a stable, read-only Btrfs source during the kit copy."""
    parent = os.getenv("HARBOR_SNAPSHOT_DIR")
    if not parent:
        yield home
        return
    root = home.resolve(strict=True)
    parent = Path(parent).resolve(strict=True)
    if root == parent or root in parent.parents or not parent.is_dir():
        raise ValueError("Choose a snapshot directory outside Harbor data")
    if root.stat().st_ino != 256:
        raise ValueError("HARBOR_HOME must be a Btrfs subvolume")

    def inaccessible(error):
        raise error

    for directory, children, _ in os.walk(root, onerror=inaccessible):
        for name in children:
            child = Path(directory) / name
            if (
                child.is_symlink()
                or os.path.ismount(child)
                or child.stat().st_ino == 256
            ):
                raise ValueError(
                    "Links, nested mounts and subvolumes require a separate backup"
                )
    dest = parent / ("harbor-" + secrets.token_hex(16))
    subprocess.run(
        ["btrfs", "subvolume", "snapshot", "-r", str(root), str(dest)], check=True
    )
    try:
        yield dest
    finally:
        subprocess.run(["btrfs", "subvolume", "delete", str(dest)], check=True)


def backup(home, approve=False, keep=30):
    if not 1 <= keep <= 3650:
        raise ValueError("Keep between 1 and 3650 snapshots")
    report = status(home)
    baseline = home / "last-inventory.json"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            with snapshot_source(home) as source:
                meta = transfer("backup", source, work / "kit")
            if (
                baseline.exists()
                and suspicious(json.loads(baseline.read_text()), meta["files"])
                and not approve
            ):
                report["status"] = "Paused for bulk changes"
                write(home / "backup.json", report)
                return False
            result = restic("backup", "--json", "--tag", TAG, "kit", cwd=work)
            summary = json.loads(result.splitlines()[-1])
            snap = summary["snapshot_id"]
            recovered = restore(snap, work / "test")
            if recovered != meta:
                raise ValueError("Restored content differs from the source")
            restic("check")
            # Temporary staging paths differ on every run. Keep one history per host.
            restic(
                "forget",
                "--tag",
                TAG,
                "--host",
                platform.node(),
                "--group-by",
                "host,tags",
                "--keep-last",
                str(keep),
            )
            write(baseline, meta["files"])
            write(
                home / "backup.json",
                dict(
                    status="Verified",
                    verified=int(time.time()),
                    snapshot=snap,
                    coverage=dict(
                        apps=meta["apps"],
                        files=sum(k.startswith("Library/") and v is not None
                                  for k, v in meta["files"].items()),
                    ),
                    restoreBytes=summary.get("total_bytes_processed"),
                ),
            )
            return True
    except Exception:
        write(
            home / "backup.json",
            dict(status="Backup failed", verified=report["verified"]),
        )
        raise


def selected(names, home):
    """Count restored files under each path the owner named."""
    try:
        chosen = json.loads((home / "compute.json").read_text("utf8")).get("drillPaths", [])
    except (OSError, ValueError, AttributeError):
        return {}
    # The inventory lists folders too, with a trailing slash.
    files = [n[8:] for n in names if n.startswith("Library/") and not n.endswith("/")]
    return {
        path: sum(n == path or n.startswith(path + "/") for n in files) for path in chosen
    }


def rehearse(directory):
    """Boot the restored copy in-process without listeners or background work."""
    from harbor.server import create_app
    from harbor.startup import configured

    if (
        os.getenv("HARBOR_MOUNT")
        or not configured(directory)
        or not (directory / "Library").is_dir()
    ):
        raise ValueError("Restored owner or internal library missing")
    app = create_app(directory)
    queue = app.extensions["compute"]
    try:
        queue.library.check()
        with app.test_client() as client:
            result = client.get("/api/v1/status")
            if result.status_code != 200 or result.json != {
                "setup": False,
                "signed": False,
            }:
                raise ValueError("Restored server failed its startup check")
            with client.get("/") as dashboard:
                if dashboard.status_code != 200 or not dashboard.data:
                    raise ValueError("Restored dashboard unavailable")
            if client.get("/api/v1/files").status_code != 401:
                raise ValueError("Restored server did not enforce sign-in")
    finally:
        queue.db.close()


def verify_latest(home):
    """Recheck the recorded snapshot without refreshing backup age or pruning."""
    report = status(home)
    snap = report.get("snapshot")
    if not isinstance(snap, str) or not re.fullmatch("[a-f0-9]{64}", snap):
        raise ValueError("No verified Harbor snapshot is recorded")
    result, chosen = "Failed", {}
    try:
        baseline = json.loads((home / "last-inventory.json").read_text("utf8"))
        with tempfile.TemporaryDirectory() as tmp:
            restored = restore(snap, Path(tmp))
            if restored["files"] != baseline:
                raise ValueError("Restored files differ from the saved inventory")
            chosen = selected(restored["files"], home)
            rehearse(Path(tmp) / "kit" / "data")
        restic("check")
        result = "Passed"
    finally:
        write(
            home / "backup-check.json",
            dict(
                snapshot=snap,
                at=int(time.time()),
                result=result,
                startup=result == "Passed",
                selected=chosen,
            ),
        )


DAY = 86400


def schedule_status(home, now):
    try:
        info = json.loads((home / "backup-schedule.json").read_text("utf8"))
        if not isinstance(info, dict) or type(info.get("at")) is not int:
            raise ValueError
        if now - info["at"] > DAY or info["at"] > now:
            info["status"] = "Scheduler not reporting"
        return info
    except (ValueError, OSError):
        return {"status": "Scheduler not detected"}


def scheduled(home):
    """Called by the independent verification timer. Never change retention."""
    slot = coordination.Slot(home)
    if not slot.acquire():
        return "Waiting for local work"
    try:
        return _scheduled(home)
    finally:
        slot.release()


def _scheduled(home):
    now = int(time.time())
    report = status(home)
    prior = schedule_status(home, now)
    history = prior.get("durations", {})
    size = report.get("restoreBytes")
    if type(size) is not int or size <= 0:
        size = None
    due = prior.get("due", 0)
    if type(due) is not int or due > now + 7 * DAY:
        due = 0

    def note(message, next_check=due):
        write(
            home / "backup-schedule.json",
            {
                "at": int(time.time()),
                "status": message,
                "due": next_check,
                "durations": history,
                "estimate": coordination.estimate(history, "verify", size or 1),
            },
        )
        return message

    if os.getenv("HARBOR_MOUNT") or report["status"] not in (
        "Verified",
        "Backup overdue",
    ):
        return note("Waiting for a completed backup")
    if now < due:
        return note(
            "Retry scheduled"
            if prior.get("status") in ("Failed", "Retry scheduled", "Checking")
            else "Scheduled"
        )
    if size is None:
        return note("Waiting for a backup with size data")
    try:
        if json.loads((home / "compute.json").read_text("utf8")).get("paused"):
            return note("Automation is paused")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError):
        return note("Waiting for readable settings")
    try:
        window = json.loads((home / "backup-window.json").read_text("utf8"))
    except (OSError, ValueError):
        window = {}
    if (
        not isinstance(window, dict)
        or type(window.get("at")) is not int
        or not 0 <= now - window["at"] <= 90
        or (window.get("end") is not None and type(window["end"]) not in (int, float))
        or window.get("ready") is not True
    ):
        return note("Waiting for an idle server")
    if not coordination.fits(
        now, window.get("end"), coordination.estimate(history, "verify", size)
    ):
        return note("Waiting for a longer idle window")
    if shutil.disk_usage(tempfile.gettempdir()).free < size * 1.2 + 1024**3:
        return note("Insufficient temporary space")
    note("Checking", now + DAY)
    started = time.monotonic()
    try:
        verify_latest(home)
    except Exception:
        note("Failed", int(time.time()) + DAY)
        raise
    coordination.remember(history, "verify", time.monotonic() - started, size)
    return note("Passed", int(time.time()) + 7 * DAY)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["run", "scheduled", "verify", "list", "preview", "restore"]
    )
    parser.add_argument(
        "--home", type=Path, default=Path(os.getenv("HARBOR_HOME", ".harbor"))
    )
    parser.add_argument("--snapshot")
    parser.add_argument("--keep", type=int, default=30)
    parser.add_argument("--approve-bulk", action="store_true")
    args = parser.parse_args()
    if os.getenv("HARBOR_MOUNT"):
        parser.error("This recovery workflow requires an internal Library")
    if os.name == "posix":
        os.umask(0o077)
    if args.action == "run":
        if not backup(args.home, args.approve_bulk, args.keep):
            raise SystemExit("Review bulk changes before using --approve-bulk")
    elif args.action == "scheduled":
        print(scheduled(args.home))
    elif args.action == "verify":
        verify_latest(args.home)
        print("Restored files and repository verified")
    elif args.action == "list":
        for snap in snapshots():
            print(snap["time"], snap["hostname"], snap["id"])
    else:
        if not args.snapshot:
            parser.error("Choose --snapshot from the list first")
        with tempfile.TemporaryDirectory() as tmp:
            meta = restore(args.snapshot, Path(tmp))
            print(len(meta["files"]), "verified entries")
            for name, snapshot in meta["apps"].items():
                print(name, snapshot)
            if args.action == "restore":
                transfer("restore", args.home, Path(tmp) / "kit")
            else:
                for name in meta["files"]:
                    if name.startswith("Library/"):
                        print(repr(name))


if __name__ == "__main__":
    main()
