"""Encrypted backup and recovery using a dedicated restic repository."""

import argparse
import json
import os
import platform
import re
import secrets
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from werkzeug.exceptions import HTTPException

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
        ["restic", *args], cwd=cwd, check=True, stdout=subprocess.PIPE, timeout=86400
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
