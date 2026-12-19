"""Host-only Linux storage operations. Never invoked by the web server."""

import argparse
import hashlib
import json
import pwd
import re
import subprocess
from pathlib import Path


def run(*args):
    subprocess.run(args, check=True)


def checked_path(value):
    if not re.fullmatch(r"/(?:mnt|srv)/[a-zA-Z0-9_.-]+", value) or Path(value).name in (
        "..",
        ".",
    ):
        raise ValueError("Use a direct child of /mnt or /srv")
    p = Path(value)
    if p.resolve() != p or p.parent not in (Path("/srv"), Path("/mnt")):
        raise ValueError("No relative paths or symbolic links")
    return p


def disk_health():
    devices = json.loads(
        subprocess.check_output(["lsblk", "-J", "-p", "-o", "NAME,TYPE"])
    )
    report = {}
    for device in devices["blockdevices"]:
        if device["type"] != "disk":
            continue
        name = device["name"]
        proc = subprocess.run(
            ["smartctl", "-j", "-i", "-H", "-A", name], capture_output=True, timeout=20
        )
        obj = json.loads(proc.stdout or "{}")
        serial = obj.get("serial_number")
        nvme = obj.get("nvme_smart_health_information_log", {})
        attrs = {
            row.get("name"): row.get("raw", {}).get("value")
            for row in obj.get("ata_smart_attributes", {}).get("table", [])
        }
        report[name] = dict(
            id=hashlib.sha256(serial.encode()).hexdigest() if serial else None,
            wear=nvme.get("percentage_used"),
            media=nvme.get("media_errors"),
            pending=attrs.get("Current_Pending_Sector"),
            reallocated=attrs.get("Reallocated_Sector_Ct"),
            passed=obj.get("smart_status", {}).get("passed"),
            temperature=obj.get("temperature", {}).get("current"),
        )
    # Never follow a web-service-controlled path as root.
    print(json.dumps(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["mount", "pool", "cloud", "unmount", "health"]
    )
    parser.add_argument("target", nargs="?")
    parser.add_argument("sources", nargs="*")
    options = parser.parse_args()
    if options.action == "health":
        return disk_health()
    target = checked_path(options.target or "")
    if options.action == "unmount":
        if not target.is_mount():
            parser.error("Not mounted")
        return run("umount", str(target))
    if not target.is_dir() or target.is_mount() or any(target.iterdir()):
        parser.error("Choose an empty, existing mount directory")
    if options.action == "mount":
        # A single target requires an existing fstab entry, including network shares.
        return run("mount", str(target))
    if options.action == "pool":
        branches = [checked_path(p) for p in options.sources]
        if len(set(branches)) < 2 or not all(p.is_mount() for p in branches):
            parser.error("Specify two or more mounted branches")
        return run(
            "mergerfs",
            "-o",
            "allow_other,use_ino,category.create=mfs",
            ":".join(map(str, branches)),
            str(target),
        )
    if len(options.sources) != 1 or not re.fullmatch(
        r"[a-zA-Z0-9_]+:", options.sources[0]
    ):
        parser.error("Specify one configured rclone remote such as photos:")
    user = pwd.getpwnam("harbor")
    run(
        "rclone",
        "mount",
        options.sources[0],
        str(target),
        "--daemon",
        "--allow-other",
        "--uid",
        str(user.pw_uid),
        "--gid",
        str(user.pw_gid),
        "--umask",
        "077",
        "--vfs-cache-mode",
        "writes",
    )


if __name__ == "__main__":
    main()
