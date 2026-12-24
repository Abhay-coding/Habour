"""Two-way sync for a trusted local or privately mounted folder, run with writers stopped."""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from harbor import protect
from harbor.backup import status, suspicious
from harbor.engine import checksum, write
from harbor.storage import Library, linked, valid
from harbor.transfer import inventory


def files(root):
    result = {}
    for name, digest in inventory(root).items():
        if digest is None:
            continue
        for part in name.split("/"):
            valid(part)
        result[name] = digest
    return result


def publish(source, target, expected, old):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=target.parent, prefix=".harbor-", delete=False
    ) as out:
        tmp = Path(out.name)
    try:
        shutil.copyfile(source, tmp)
        if (
            checksum(tmp) != expected
            or linked(target)
            or (checksum(target) if target.exists() else None) != old
        ):
            raise ValueError("Folder changed during sync. Review and retry.")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def sync(home, folder, peer, apply=False, approve=False, *, library=None, review=None, check_peer=None):
    home = home.resolve()
    lib = library or Library(home)
    local = lib.path(folder)
    peer = peer.resolve(strict=True)
    if (
        not folder
        or not local.is_dir()
        or not peer.is_dir()
        or any(
            peer == root or root in peer.parents or peer in root.parents
            for root in (home, lib.pool)
        )
    ):
        raise ValueError("Choose two separate folders outside each other's storage")
    key = hashlib.sha256((str(local) + "\0" + str(peer)).encode()).hexdigest()
    record = home / ("sync-" + key + ".json")
    previous = json.loads(record.read_text()) if record.exists() else {}
    a, b = files(local), files(peer)

    def mapped(items):
        return {"Library/" + k: v for k, v in items.items()}

    if not approve and any(
        suspicious(mapped(previous), mapped(side)) for side in (a, b)
    ):
        raise ValueError("Review bulk changes and explicitly approve before syncing")
    if not approve and protect.active(home):
        raise ValueError("Harbor paused sync after bulk changes. Review them on the Autonomy page")
    if review:
        review(hashlib.sha256(json.dumps([previous, a, b], sort_keys=True).encode()).hexdigest())
    report = status(home)
    if apply and (report["status"] != "Verified" or report.get("recheck") in ("Failed", "Unavailable")
                  or not 0 <= time.time() - report["verified"] <= 36 * 3600):
        raise ValueError("A recent verified independent backup is required")
    actions = []
    for name in sorted(a.keys() | b.keys()):
        left, right, old = a.get(name), b.get(name), previous.get(name)
        if left == right:
            continue
        if apply:
            lib.check()
            if check_peer:
                check_peer()
        l, r = local / name, peer / name
        # Missing files are copied back. Sync never propagates a deletion.
        if right is None or (left is not None and right == old):
            actions.append(("Send", name))
            if apply:
                publish(l, r, left, right)
        elif left is None or left == old:
            actions.append(("Receive", name))
            if apply:
                if left:
                    lib.remember(l, "versions")
                publish(r, l, right, left)
        else:
            actions.append(("Keep both", name))
            if apply:
                conflict = l.with_name(
                    l.stem + " (conflict " + secrets.token_hex(5) + ")" + l.suffix
                )
                publish(r, conflict, right, None)
                publish(conflict, r.with_name(conflict.name), right, None)
                publish(l, r, left, right)
    if apply:
        result = files(local)
        if result != files(peer):
            raise ValueError("Sync incomplete. Review folders and retry.")
        write(record, result)
    return actions


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="Existing path relative to Library")
    parser.add_argument("peer", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--approve-bulk", action="store_true")
    options = parser.parse_args()
    for action, path in sync(
        Path(os.getenv("HARBOR_HOME", ".harbor")),
        options.folder,
        options.peer,
        options.apply,
        options.approve_bulk,
    ):
        print(action, repr(path))
