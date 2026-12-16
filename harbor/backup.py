"""Encrypted backup and recovery using a dedicated restic repository."""

import argparse
import json
import os
import platform
import re
import subprocess
import tempfile
import time
from pathlib import Path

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
    if report["status"] == "Verified" and time.time() - report["verified"] > 36 * 3600:
        report["status"] = "Backup overdue"
    return report


def suspicious(previous, current):
    files = [p for p in previous if p.startswith("Library/") and not p.endswith("/")]
    changed = sum(previous[p] != current.get(p) for p in files)
    return changed >= 20 and changed * 4 >= len(files)


def restic(*args, cwd=None):
    return subprocess.run(
        ["restic", *args], cwd=cwd, check=True, stdout=subprocess.PIPE, timeout=86400
    ).stdout


def snapshots():
    return json.loads(restic("snapshots", "--tag", TAG, "--json")) or []


def restore(snapshot, target):
    if not re.fullmatch("[a-f0-9]{64}", snapshot):
        raise ValueError("Use a full snapshot ID from the list")
    restic("restore", snapshot, "--target", str(target))
    return check_kit(target / "kit")


def backup(home, approve=False, keep=30):
    if not 1 <= keep <= 3650:
        raise ValueError("Keep between 1 and 3650 snapshots")
    report = status(home)
    baseline = home / "last-inventory.json"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            meta = transfer("backup", home, work / "kit")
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
                dict(status="Verified", verified=int(time.time()), snapshot=snap),
            )
            return True
    except Exception:
        write(
            home / "backup.json",
            dict(status="Backup failed", verified=report["verified"]),
        )
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "list", "preview", "restore"])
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
