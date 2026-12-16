import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import psutil
from flask import abort
from werkzeug.exceptions import HTTPException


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

    def items(self, parent, recursive=False):
        for p in parent.iterdir():
            if (
                p.name.startswith(".harbor-")
                or linked(p)
                or os.path.ismount(p)
                or not (p.is_file() or p.is_dir())
            ):
                continue
            if p.stat().st_dev != self.device:
                continue
            yield p
            if recursive and p.is_dir():
                yield from self.items(p, True)

    def info(self, p):
        s = p.stat()
        return dict(
            name=p.name,
            path=p.relative_to(self.root).as_posix(),
            dir=p.is_dir(),
            size=s.st_size,
            at=int(s.st_mtime),
        )

    def recent(self):
        try:
            self.check()
            return sorted(
                (self.info(p) for p in self.items(self.root)), key=lambda f: -f["at"]
            )[:5]
        except (OSError, HTTPException):
            return []

    def listing(self, args):
        self.check()
        if args.get("view") in ("trash", "versions"):
            rows = []
            for d in self.bin.iterdir():
                if (d / "item").exists() and (d / "meta").is_file():
                    row = json.loads((d / "meta").read_text("utf8"))
                    if row["view"] == args["view"]:
                        rows.append(dict(row, id=d.name))
            return sorted(rows, key=lambda r: -r["at"])
        parent = self.path(args.get("path", ""))
        if not parent.is_dir():
            abort(404, "Folder unavailable.")
        q = args.get("q", "").casefold()
        return sorted(
            [
                self.info(p)
                for p in self.items(parent, bool(q))
                if q in p.name.casefold()
            ],
            key=lambda r: (not r["dir"], r["name"].casefold()),
        )

    def remember(self, p, view):
        d = self.bin / secrets.token_hex(12)
        d.mkdir()
        (d / "meta").write_text(
            json.dumps(dict(self.info(p), view=view)), encoding="utf8"
        )
        if view == "trash":
            p.rename(d / "item")
        else:
            shutil.copy2(p, d / "item")

    def change(self, data, files, state):
        op = data["op"]
        rel = data.get("path", "")
        p = self.path(rel)
        if op == "restore":
            d = self.bin / valid(data["id"])
            meta = json.loads((d / "meta").read_text("utf8"))
            dest = self.path(data.get("to") or meta["path"])
            if dest.exists() or not dest.parent.is_dir():
                abort(409, "Choose a free path in an existing folder.")
            (d / "item").rename(dest)
            return "Restored " + dest.name
        if not rel:
            abort(400)
        if op == "share":
            if not p.is_dir() or not re.fullmatch(r"[A-Za-z0-9 _.-]+", rel):
                abort(400, "Choose a top-level folder with a simple name.")
            if rel in state["shares"]:
                state["shares"].remove(rel)
            else:
                state["shares"].append(rel)
            config = "".join(
                f"[Harbor-{name}]\npath = {self.root / name}\nread only = yes\nguest ok = no\nvalid users = harbor\nwide links = no\n\n"
                for name in state["shares"]
            )
            tmp = self.base / "samba.tmp"
            tmp.write_text(config, encoding="utf8")
            tmp.replace(self.base / "samba.conf")
            return "SMB configuration updated for " + rel
        if op == "upload":
            if p.exists() and (not p.is_file() or data.get("replace") != "yes"):
                abort(
                    409,
                    "Name already used. Enable versioned replacement or rename your file.",
                )
            with tempfile.NamedTemporaryFile(
                dir=p.parent, prefix=".harbor-", delete=False
            ) as out:
                tmp = Path(out.name)
            try:
                files["file"].save(tmp)
                if tmp.stat().st_size != int(data.get("size", -1)):
                    abort(400, "Incomplete upload.")
                if p.exists():
                    self.remember(p, "versions")
                self.check()
                tmp.replace(p)
            finally:
                tmp.unlink(missing_ok=True)
            return "Uploaded " + p.name
        if op == "mkdir":
            if p.exists():
                abort(409, "Name already used.")
            p.mkdir()
            return "Created " + p.name
        if not p.exists():
            abort(404)
        if op == "archive":
            dest = self.path(rel + ".zip")
            if dest.exists():
                abort(409, "Archive exists.")
            with tempfile.NamedTemporaryFile(
                dir=p.parent, prefix=".harbor-", delete=False
            ) as f:
                tmp = Path(f.name)
            try:
                with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                    z.write(p, p.name)
                    if p.is_dir():
                        for child in self.items(p, True):
                            z.write(child, child.relative_to(p.parent))
                tmp.rename(dest)
            finally:
                tmp.unlink(missing_ok=True)
            return "Archived " + p.name
        if rel.split("/")[0] in state["shares"] and "/" not in rel:
            abort(409, "Remove the SMB share first.")
        if op == "move":
            dest = self.path(data["to"])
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
