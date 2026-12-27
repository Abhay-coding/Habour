import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

import psutil
from flask import abort
from werkzeug.exceptions import HTTPException

TRASH_LIFETIME = 30 * 86400


def valid(name):
    if (
        not name
        or name in (".", "..")
        or name.startswith(".harbor-")
        or name.endswith((" ", "."))
        or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
        or Path(name).is_reserved()
    ):
        abort(400, "Invalid file name.")
    return name


def linked(p):
    return p.is_symlink() or (
        os.name == "nt" and p.exists() and p.lstat().st_file_attributes & 1024
    )


class Library:
    def __init__(self, base):
        self.base = base
        self.mount = os.getenv("HARBOR_MOUNT")
        self.pool = Path(self.mount or base).resolve()
        self.root = self.pool / "Library"
        self.bin = self.pool / ".harbor-history"
        self.check()
        for p in (self.root, self.bin):
            p.mkdir(exist_ok=True, mode=0o700)
            if linked(p):
                raise ValueError("Linked library or history")
        self.device = self.root.stat().st_dev

    def check(self):
        if self.mount and not os.path.ismount(self.pool):
            abort(503, "Storage mount missing. Writes suspended.")
        if hasattr(self, "device"):
            for p in (self.root, self.bin):
                if linked(p) or not p.is_dir() or p.stat().st_dev != self.device:
                    abort(503, "Storage changed. Writes suspended.")

    def free(self):
        return psutil.disk_usage(str(self.root)).free

    def path(self, rel):
        self.check()
        p = self.root
        if rel:
            for part in rel.split("/"):
                p = p / valid(part)
                if (
                    linked(p)
                    or os.path.ismount(p)
                    or (p.exists() and p.stat().st_dev != self.device)
                ):
                    abort(403, "Links and nested mounts are excluded.")
        return p

    def items(self, parent, recursive=False, unreadable=None):
        """Walk a folder. Given a list, note unreadable entries there and carry on."""
        for p in parent.iterdir():
            try:
                if (
                    p.name.startswith(".harbor-")
                    or linked(p)
                    or os.path.ismount(p)
                    or not (p.is_file() or p.is_dir())
                    or p.stat().st_dev != self.device
                ):
                    continue
                folder = p.is_dir()
            except FileNotFoundError:
                continue  # Removed since the folder was opened.
            except OSError:
                if unreadable is None:
                    raise
                unreadable.append(p)
                continue
            yield p
            if recursive and folder:
                try:
                    yield from self.items(p, True, unreadable)
                except FileNotFoundError:
                    continue
                except OSError:
                    if unreadable is None:
                        raise
                    unreadable.append(p)

    def info(self, p):
        s = p.stat()
        return dict(
            name=p.name,
            path=p.relative_to(self.root).as_posix(),
            dir=p.is_dir(),
            size=s.st_size,
            at=int(s.st_mtime),
        )

    def rows(self, parent, recursive=False, text=""):
        """Describe what can be read. One bad entry must not hide the others."""
        found = []
        for p in self.items(parent, recursive, []):
            if text in p.name.casefold():
                with contextlib.suppress(OSError):
                    found.append(self.info(p))
        return found

    def recent(self):
        try:
            self.check()
            return sorted(self.rows(self.root), key=lambda f: -f["at"])[:5]
        except (OSError, HTTPException):
            return []

    def safe_history_path(self, path):
        return (
            not linked(path)
            and not os.path.ismount(path)
            and path.stat().st_dev == self.device
        )

    def history_entry(self, folder):
        if (
            not re.fullmatch("[0-9a-f]{24}", folder.name)
            or not folder.is_dir()
            or not self.safe_history_path(folder)
        ):
            return None
        meta = folder / "meta"
        if not meta.is_file() or not self.safe_history_path(meta):
            return None
        row = json.loads(meta.read_text("utf8"))
        if (
            not isinstance(row, dict)
            or row.get("view") not in ("trash", "versions")
            or not isinstance(row.get("path"), str)
            or not row["path"]
            or type(row.get("at")) not in (float, int)
        ):
            return None
        if row["view"] == "trash":
            if "deletedAt" not in row:
                # Before retention, 'at' was the source modification time.
                # Grant a full interval on upgrade, even for decades-old files.
                row["deletedAt"] = time.time()
                with tempfile.NamedTemporaryFile(
                    dir=folder, mode="w", encoding="utf8", delete=False
                ) as tmp:
                    json.dump(row, tmp)
                Path(tmp.name).replace(meta)
            deleted = row["deletedAt"]
            if type(deleted) not in (int, float) or not 0 < deleted < 10**11:
                return None
            row["expiresAt"] = deleted + TRASH_LIFETIME
        return dict(row, id=folder.name)

    def safe_tree(self, item):
        if not self.safe_history_path(item):
            return False
        if item.is_file():
            return True
        return item.is_dir() and all(self.safe_tree(child) for child in item.iterdir())

    def expire_trash(self):
        self.check()
        now = time.time()
        removed = 0
        for folder in self.bin.iterdir():
            try:
                item = folder / "item"
                expired = folder / "expired"
                row = self.history_entry(folder)
                if not row or row["view"] != "trash" or row["expiresAt"] > now:
                    continue
                self.check()
                if item.exists():
                    if expired.exists() or linked(expired) or not self.safe_tree(item):
                        continue
                    # Withdraw the item before deletion so an interrupted cleanup
                    # cannot expose a partially removed directory for restoration.
                    item.rename(expired)
                if expired.exists():
                    if not self.safe_tree(expired):
                        continue
                    if expired.is_dir():
                        shutil.rmtree(expired)
                    else:
                        expired.unlink()
                    removed += 1
                (folder / "meta").unlink()
                folder.rmdir()
            except (ValueError, OSError, RecursionError):
                # Broken metadata and inaccessible entries must not block others.
                continue
        return removed

    def listing(self, args):
        self.check()
        if args.get("view") in ("trash", "versions"):
            rows = []
            for d in self.bin.iterdir():
                try:
                    row = self.history_entry(d)
                    if (
                        not row
                        or row["view"] != args["view"]
                        or row.get("expiresAt", float("inf")) <= time.time()
                    ):
                        continue
                    if (d / "item").exists() and self.safe_history_path(d / "item"):
                        rows.append(row)
                except (OSError, ValueError):
                    continue
            return sorted(rows, key=lambda r: -r.get("deletedAt", r["at"]))
        parent = self.path(args.get("path", ""))
        if not parent.is_dir():
            abort(404, "Folder unavailable.")
        q = args.get("q", "").casefold()
        return sorted(
            self.rows(parent, bool(q), q),
            key=lambda r: (not r["dir"], r["name"].casefold()),
        )

    def remember(self, p, view):
        d = self.bin / secrets.token_hex(12)
        d.mkdir()
        meta = dict(self.info(p), view=view)
        if view == "trash":
            meta["deletedAt"] = time.time()
        try:
            (d / "meta").write_text(json.dumps(meta), encoding="utf8")
            if view == "trash":
                p.rename(d / "item")
            else:
                # Only a complete copy may be offered as an earlier version.
                shutil.copy2(p, d / "part")
                (d / "part").rename(d / "item")
        except OSError:
            with contextlib.suppress(OSError):
                (d / "part").unlink(missing_ok=True)
                (d / "meta").unlink(missing_ok=True)
                d.rmdir()
            raise

    def change(self, data, files, state, lock=None):
        """Apply one file action. Slow copying happens before the lock is taken."""
        lock = lock or contextlib.nullcontext()
        op, rel = data.get("op"), data.get("path", "")
        if not all(isinstance(v, str) for v in (op, rel, data.get("to") or "")):
            abort(400)
        if rel and op == "upload":
            return self.upload(rel, data, files, lock)
        if rel and op == "archive":
            return self.archive(rel, lock)
        with lock:
            return self.edit(op, rel, data, state)

    def upload(self, rel, data, files, lock):
        def target():
            p = self.path(rel)
            if p.exists() and (not p.is_file() or data.get("replace") != "yes"):
                abort(
                    409,
                    "Name already used. Enable versioned replacement or rename your file.",
                )
            if not p.parent.is_dir():
                abort(409, "Upload folder unavailable. Choose another folder.")
            return p

        p = target()
        try:
            expected = int(data.get("size", -1))
        except (ValueError, TypeError):
            abort(400, "Invalid upload size.")
        if expected < 0 or "file" not in files:
            abort(400, "Select a file with a valid size.")
        required = expected + (p.stat().st_size if p.exists() else 0)
        if required > psutil.disk_usage(str(p.parent)).free:
            abort(409, "Not enough free space for the upload and any previous version.")
        with tempfile.NamedTemporaryFile(
            dir=p.parent, prefix=".harbor-", delete=False
        ) as out:
            tmp = Path(out.name)
        try:
            files["file"].save(tmp)
            if tmp.stat().st_size != expected:
                abort(400, "Incomplete upload.")
            with lock:
                p = target()
                if p.exists():
                    self.remember(p, "versions")
                self.check()
                tmp.replace(p)
        finally:
            tmp.unlink(missing_ok=True)
        return "Uploaded " + p.name

    def archive(self, rel, lock):
        p = self.path(rel)
        if not p.exists():
            abort(404)
        dest = self.path(rel + ".zip")
        if dest.exists():
            abort(409, "Archive exists.")
        with tempfile.NamedTemporaryFile(
            dir=p.parent, prefix=".harbor-", delete=False
        ) as f:
            tmp = Path(f.name)
        try:
            # Zip has no dates before 1980. Old files use the earliest one instead.
            with zipfile.ZipFile(
                tmp, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False
            ) as z:
                z.write(p, p.name)
                if p.is_dir():
                    for child in self.items(p, True):
                        z.write(child, child.relative_to(p.parent))
            with lock:
                if self.path(rel + ".zip").exists():
                    abort(409, "Archive exists.")
                tmp.rename(dest)
        finally:
            tmp.unlink(missing_ok=True)
        return "Archived " + p.name

    def edit(self, op, rel, data, state):
        p = self.path(rel)
        if op == "restore":
            key = data.get("id")
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{24}", key):
                abort(400)
            d = self.bin / key
            try:
                meta = self.history_entry(d)
            except ValueError:
                abort(409, "Damaged history entry.")
            if (
                not meta
                or not (d / "item").exists()
                or not self.safe_history_path(d / "item")
            ):
                abort(404, "This item is no longer available.")
            if meta.get("expiresAt", float("inf")) <= time.time():
                abort(410, "The 30-day restore window has ended.")
            dest = self.path(data.get("to") or meta["path"])
            if dest.exists() or not dest.parent.is_dir():
                abort(409, "Choose a free path in an existing folder.")
            (d / "item").rename(dest)
            try:
                (d / "meta").unlink()
                d.rmdir()
            except OSError:
                pass
            return "Restored " + dest.name
        if not rel:
            abort(400)
        if op == "share":
            if not p.is_dir() or not re.fullmatch(r"[A-Za-z0-9 _.-]+", rel):
                abort(400, "Choose a top-level folder with a simple name.")
            shares = list(state["shares"])
            if rel in shares:
                shares.remove(rel)
            else:
                shares.append(rel)
            config = "".join(
                f"[Harbor-{name}]\npath = {self.root / name}\nread only = yes\nguest ok = no\nvalid users = harbor\nwide links = no\n\n"
                for name in shares
            )
            tmp = self.base / "samba.tmp"
            tmp.write_text(config, encoding="utf8")
            tmp.replace(self.base / "samba.conf")
            state["shares"] = shares
            return "SMB configuration updated for " + rel
        if op == "mkdir":
            if p.exists():
                abort(409, "Name already used.")
            p.mkdir()
            return "Created " + p.name
        if not p.exists():
            abort(404)
        if rel.split("/")[0] in state["shares"] and "/" not in rel:
            abort(409, "Remove the SMB share first.")
        if op == "move":
            dest = self.path(data.get("to") or abort(400))
            if dest.exists() or p in dest.parents or not dest.parent.is_dir():
                abort(409, "Choose a free path in an existing folder.")
            p.rename(dest)
            return "Moved " + p.name + " to " + dest.name
        if op == "trash":
            self.remember(p, "trash")
            return "Moved " + p.name + " to trash"
        abort(400)

    def drives(self):
        rows = []
        for d in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(d.mountpoint)
                rows.append(
                    dict(
                        name=d.device,
                        path=d.mountpoint,
                        type=d.fstype,
                        total=usage.total,
                        used=usage.used,
                        free=usage.free,
                    )
                )
            except OSError:
                continue
        blocks = []
        if os.name == "posix" and shutil.which("lsblk"):
            result = subprocess.run(
                ["lsblk", "--json", "-o", "NAME,TYPE,TRAN,SIZE,FSTYPE,MOUNTPOINT"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if not result.returncode:
                blocks = json.loads(result.stdout)["blockdevices"]
        report = Path("/run/harbor-smart.json")
        health = {}
        if os.name == "posix" and report.is_file():
            try:
                health = dict(
                    at=int(report.stat().st_mtime), disks=json.loads(report.read_text())
                )
            except (OSError, ValueError):
                pass
        return dict(rows=rows, blocks=blocks, library=str(self.root), health=health)
