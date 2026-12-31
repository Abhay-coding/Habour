"""Compose operations. A new generation owns separate containers and volumes."""

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time

import yaml
from flask import abort
from werkzeug.exceptions import HTTPException

from harbor.background import HIDDEN
from harbor.catalog import NAME, bindings, catalog, parse, preflight, require, slug


def docker(*args, stdin=None, stdout=None, timeout=120):
    try:
        p = subprocess.run(
            ["docker", *args],
            stdin=stdin or subprocess.DEVNULL,
            stdout=stdout or subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            **HIDDEN,
            env={**os.environ, "COMPOSE_DISABLE_ENV_FILE": "1", "COMPOSE_PROFILES": ""},
        )
    except (OSError, subprocess.TimeoutExpired):
        abort(
            503,
            "Docker unavailable or timed out. Check the engine and refresh before retrying.",
        )
    if p.returncode:
        msg = p.stderr.decode(errors="replace")
        if "already allocated" in msg or "already in use" in msg:
            abort(409, "A published port is occupied.")
        abort(
            502,
            "Docker operation failed. Check image availability, container status and engine permissions.",
        )
    return (
        (
            (p.stdout or b"")[-32768:]
            + (p.stderr[-4096:] if args[0] in ("logs", "exec") else b"")
        )
        .decode(errors="replace")
        .strip()
    )


def write(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as stream:
        json.dump(data, stream)
        # A power cut must not leave an empty file behind the new name.
        stream.flush()
        os.fsync(stream.fileno())
    for wait in (0.05, 0.1, 0.2, 0.4):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if os.name != "nt":
                raise
            time.sleep(wait)  # Another program is reading the file.
    tmp.replace(path)


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Engine:
    def __init__(self, base):
        self.base = base
        self.root = base / "projects"
        self.root.mkdir(exist_ok=True, mode=0o700)
        self.lock = threading.Lock()
        self.enabled = os.getenv("HARBOR_DOCKER") == "1"
        self.terminal = os.getenv("HARBOR_TERMINAL") == "1"
        self.power = os.getenv("HARBOR_POWER") == "1" and os.name == "posix"

    def compose(self, folder, *args, **kw):
        return docker(
            "compose",
            "--project-name",
            folder.name,
            "-f",
            str(folder / "compose.json"),
            *args,
            **kw,
        )

    def active(self, name):
        pointer = self.root / slug(name) / "current.json"
        if pointer.exists():
            try:
                return pointer.parent / json.loads(pointer.read_text())
            except (ValueError, TypeError):
                abort(409, f"The saved settings of {name} are damaged.")
        return None

    def layout(self, name):
        """Return an app's active folder, its Compose file and published ports."""
        current = self.active(name)
        if not current:
            return None, None, []
        doc = json.loads((current / "compose.json").read_text())
        return current, doc, sorted(bindings(doc))

    def inventory(self):
        if not self.enabled:
            return []
        items = []
        for line in docker(
            "ps", "-a", "--no-trunc", "--format", "{{json .}}", timeout=8
        ).splitlines():
            raw = json.loads(line)
            labels = dict(v.split("=", 1) for v in raw["Labels"].split(",") if "=" in v)
            project = labels.get("com.docker.compose.project", "")
            items.append(
                dict(
                    id=raw["ID"],
                    name=raw["Names"],
                    image=raw["Image"],
                    ports=raw["Ports"],
                    project=project,
                    service=labels.get("com.docker.compose.service", ""),
                    status=raw["Status"],
                    state=raw["State"],
                )
            )
        return items

    def overview(self, owner):
        online = self.enabled
        try:
            items = self.inventory()
        except HTTPException:
            online = False
            items = []
        projects = []
        for path in sorted(self.root.iterdir()):
            if not path.is_dir() or not re.fullmatch(NAME, path.name):
                continue
            damaged = False
            try:
                current, doc, ports = self.layout(path.name)
            except (AttributeError, HTTPException, LookupError, OSError, TypeError, ValueError):
                # One damaged app must not hide the others or silence their alerts.
                current, doc, ports, damaged = None, None, [], True
            if not current and not owner and not damaged:
                continue
            instances = [i for i in items if current and i["project"] == current.name]
            status = (
                "Needs attention"
                if damaged
                else "Removed"
                if not current
                else "Unavailable"
                if not online
                else (
                    "Running"
                    if len(instances) >= len(doc["services"])
                    and all(
                        i["state"] == "running" and "unhealthy" not in i["status"]
                        for i in instances
                    )
                    else "Stopped"
                    if instances
                    and all(
                        i["state"] == "exited" and i["status"].startswith("Exited (0)")
                        for i in instances
                    )
                    else "Needs attention"
                )
            )
            entry = dict(
                name=path.name,
                status=status,
                containers=instances,
                ports=ports,
            )
            if owner:
                report = path / "update-report.json"
                if current and report.is_file():
                    try:
                        latest = json.loads(report.read_text(encoding="utf8"))
                        if latest["generation"] == current.name:
                            entry["updateReport"] = latest
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
                entry["backups"] = sorted(
                    [f.parent.name for f in path.glob("snap-*/manifest.json")],
                    reverse=True,
                )
            if current or damaged or entry.get("backups"):
                projects.append(entry)
        result = dict(
            enabled=self.enabled, online=online, projects=projects, power=self.power
        )
        if owner:
            result.update(
                terminal=self.terminal,
                catalog={
                    n: yaml.safe_dump(d, sort_keys=False)
                    for n, d in catalog(self.base).items()
                },
                existing=[i for i in items if not i["project"].startswith("harbor-")],
            )
        return result

    def setup_status(self, online):
        """Explain the existing Docker connection check on setup screens."""
        if online:
            return "connected"
        if not shutil.which("docker"):
            return "missing"
        return "unreachable" if self.enabled else "disabled"

    def resolve(self, identifier, owner):
        require(
            isinstance(identifier, str) and re.fullmatch("[a-f0-9]{64}", identifier)
        )
        item = next((i for i in self.inventory() if i["id"] == identifier), None)
        if not item:
            abort(404, "Container no longer exists.")
        if not owner and not any(
            (folder := self.active(p.name)) and folder.name == item["project"]
            for p in self.root.iterdir()
            if p.is_dir()
        ):
            abort(403)
        return item

    def snapshot(self, folder, doc, dumps):
        snap = folder.parent / (
            "snap-" + str(int(time.time())) + "-" + secrets.token_hex(3)
        )
        snap.mkdir(mode=0o700)
        # The project is stopped before archiving, so no service can mutate a volume.
        for v in doc["volumes"]:
            volume = folder.name + "_" + v
            docker("volume", "inspect", volume)
            with (snap / (v + ".tar")).open("wb") as out:
                docker(
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "-v",
                    volume + ":/data:ro",
                    "alpine:3.22",
                    "tar",
                    "-C",
                    "/data",
                    "-cf",
                    "-",
                    ".",
                    stdout=out,
                    timeout=900,
                )
        write(snap / "compose.json", doc)
        for dump in dumps:
            dump.replace(snap / dump.stem)
        write(snap / "manifest.json", {f.name: checksum(f) for f in snap.iterdir()})
        return snap

    def verify(self, snap):
        if not (snap / "manifest.json").is_file():
            abort(404, "Backup not found.")
        manifest = json.loads((snap / "manifest.json").read_text())
        for name, digest in manifest.items():
            file = snap / name
            if not file.is_file() or checksum(file) != digest:
                abort(409, "Backup failed verification.")
        if "compose.json" not in manifest:
            abort(409, "Backup metadata is incomplete.")
        doc = json.loads((snap / "compose.json").read_text())
        if not all(v + ".tar" in manifest for v in doc["volumes"]):
            abort(409, "Missing volume in backup.")
        return doc

    def launch(self, folder, doc, snap):
        self.compose(folder, "create", "--pull", "never")
        if snap:
            self.verify(snap)
            for v in doc["volumes"]:
                archive = snap / (v + ".tar")
                if not archive.exists():
                    continue
                with archive.open("rb") as src:
                    docker(
                        "run",
                        "--rm",
                        "-i",
                        "--network",
                        "none",
                        "-v",
                        folder.name + "_" + v + ":/data",
                        "alpine:3.22",
                        "tar",
                        "-C",
                        "/data",
                        "-xf",
                        "-",
                        stdin=src,
                        timeout=900,
                    )
        self.compose(
            folder, "up", "-d", "--pull", "never", "--wait", "--wait-timeout", "75"
        )
        time.sleep(1)
        running = set(
            self.compose(folder, "ps", "--status", "running", "--services").splitlines()
        )
        if running != set(doc["services"]):
            abort(502, "Replacement did not stay running. Check app status.")

    def check_services(self, folder, services, wait=False):
        instances = [c for c in self.inventory() if c["project"] == folder.name]
        signatures = {}
        for c in instances:
            service = c["service"]
            if service not in services:
                if c["state"] == "running":
                    abort(502, "Unexpected running service.")
                continue
            if service in signatures:
                abort(502, "Duplicate service detected.")
            fields = "{{.State.Status}} {{.State.StartedAt}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}"
            for attempt in range(7):
                status, started, health = docker(
                    "inspect", "--format", fields, c["id"], timeout=8
                ).split()
                if (
                    not wait
                    or health != "starting"
                    or status != "running"
                    or attempt == 6
                ):
                    break
                time.sleep(5)
            if status != "running" or health not in ("none", "healthy"):
                abort(502, f"{service} failed its startup or health check.")
            signatures[service] = (c["id"], started)
        if set(signatures) != set(services):
            abort(502, "Expected service is missing.")
        return signatures

    def observe_update(self, folder, doc):
        first = self.check_services(folder, doc["services"])
        for _ in range(3):
            time.sleep(5)
            if self.check_services(folder, doc["services"]) != first:
                abort(502, "A service restarted during update verification.")

    def review(self, data):
        """Check the proposed layout without creating a project or calling Docker."""
        name = slug(data.get("name"))
        current = self.active(name)
        if bool(current) != (data.get("update") is True):
            abort(409, "Project changed or name already used. Refresh Apps.")
        previous = json.loads((current / "compose.json").read_text()) if current else None
        doc = parse(data.get("compose"))
        preflight(doc, previous)
        return dict(
            removed=sorted(set(previous["volumes"]) - set(doc["volumes"])) if previous else [],
            services=[
                dict(name=key, image=service["image"], ports=service.get("ports", []),
                     mounts=service.get("volumes", []), cpu=service.get("cpus"),
                     memory=service.get("mem_limit"), variables=sorted(service.get("environment", {})))
                for key, service in doc["services"].items()
            ],
        )

    def deploy(self, name, op, data):
        path = self.root / name
        path.mkdir(exist_ok=True)
        old = self.active(name)
        prev = json.loads((old / "compose.json").read_text()) if old else None
        if op == "install" and old:
            abort(409, "Project already installed.")
        if op not in ("install", "restore") and not old:
            abort(404, "Project not installed.")
        snap = None
        if op == "restore":
            backup = data.get("backup", "")
            require(re.fullmatch(r"snap-\d+-[0-9a-f]{6}", backup))
            snap = path / backup
            doc = self.verify(snap)
        elif op in ("install", "update"):
            doc = parse(data.get("compose"))
            for service in doc["services"].values():
                for k, v in service.get("environment", {}).items():
                    if v == "GENERATE_ON_INSTALL":
                        service["environment"][k] = secrets.token_hex(24)
        else:
            doc = prev
        if op not in ("backup", "uninstall"):
            preflight(doc, prev)
            folder = path / ("harbor-" + secrets.token_hex(8))
            folder.mkdir(mode=0o700)
            write(folder / "compose.json", doc)
            self.compose(folder, "config", "--quiet")
            self.compose(
                folder,
                "pull",
                "--policy",
                "always" if op == "update" else "missing",
                timeout=600,
            )
        if (prev and prev["volumes"]) or snap:
            docker("run", "--rm", "--network", "none", "alpine:3.22", "true")
        restart = []
        dumps = []
        if old:
            restart = self.compose(
                old, "ps", "--status", "running", "--services"
            ).splitlines()
            for service, definition in prev["services"].items():
                if (
                    service in restart
                    and definition["image"].split(":")[0] == "postgres"
                ):
                    dumps.append(old / (service + ".sql.tmp"))
                    with dumps[-1].open("wb") as out:
                        self.compose(
                            old,
                            "exec",
                            "-T",
                            service,
                            "pg_dumpall",
                            "-U",
                            definition.get("environment", {}).get(
                                "POSTGRES_USER", "postgres"
                            ),
                            stdout=out,
                            timeout=600,
                        )

        def report(generation, outcome, detail):
            write(
                path / "update-report.json",
                {
                    "generation": generation.name,
                    "at": int(time.time()),
                    "outcome": outcome,
                    "detail": detail,
                },
            )

        if op == "update":
            report(
                old,
                "Update started",
                "If interrupted, check both generations in Docker before retrying.",
            )
        try:
            if old:
                self.compose(old, "stop")
                saved = self.snapshot(old, prev, dumps)
                self.verify(saved)
                if op == "backup":
                    return {"backup": saved.name}
                if op == "uninstall":
                    self.compose(old, "down")
                    (path / "current.json").unlink()
                    restart = []
                    return {"backup": saved.name}
                if op != "restore":
                    snap = saved
            try:
                self.launch(folder, doc, snap)
                if op == "update":
                    self.observe_update(folder, doc)
                write(path / "current.json", folder.name)
                restart = []
            except Exception as failure:
                if op != "update":
                    self.compose(folder, "down")
                    raise
                # Only resume the original once the candidate is confirmed down.
                original, restart = restart, []
                try:
                    self.compose(folder, "down")
                    if self.compose(folder, "ps", "--all", "--quiet"):
                        abort(
                            502, "Replacement containers still present. Check Docker."
                        )
                    if original:
                        self.compose(old, "start", *original)
                        self.check_services(old, original, wait=True)
                except Exception:
                    report(
                        old,
                        "Review required",
                        "Could not verify rollback. Check Docker before retrying.",
                    )
                    raise
                detail = "Previous configuration retained. "
                detail += (
                    "Original services verified."
                    if original
                    else "Previously stopped services left stopped."
                )
                reason = (
                    failure.description
                    if isinstance(failure, HTTPException)
                    else "Update failed."
                )
                report(old, "Update rolled back", reason + " " + detail)
                if isinstance(failure, HTTPException):
                    abort(failure.code, f"{failure.description} {detail}")
                raise
        finally:
            if restart:
                self.compose(old, "start", *restart)
                if op == "update":
                    report(
                        old,
                        "Update cancelled",
                        "Preparation failed. Check the original services and the backup.",
                    )
        if op == "update":
            report(
                folder,
                "Update verified",
                "Services stayed running through the 15-second observation period.",
            )
        if old:
            try:
                self.compose(old, "down")
            except HTTPException:
                return {
                    "warning": "New app active. Old stopped generation needs manual cleanup."
                }
        return {"ok": True}

    def perform(self, data, owner):
        op = data["op"]
        if op == "source" and owner:
            name = slug(data.get("name"))
            doc = parse(data.get("compose"))
            folder = self.base / "catalog"
            folder.mkdir(exist_ok=True)
            # A damaged entry is not listed, but it still belongs to the owner.
            require(
                name not in catalog(self.base) and not (folder / (name + ".yaml")).exists(),
                "Catalog entry already exists.",
            )
            write(folder / (name + ".yaml"), doc)
            return {"ok": True}
        if not self.enabled:
            abort(503, "Docker management is disabled.")
        if op in ("start", "stop", "restart", "logs", "terminal", "pause", "unpause"):
            target = data.get("id")
            self.resolve(target, owner)
            if op == "logs":
                return {"output": docker("logs", "--tail", "150", target)}
            if op == "terminal":
                if not owner or not self.terminal:
                    abort(403)
                command = data.get("command")
                require(isinstance(command, str) and 0 < len(command) <= 2048)
                return {
                    "output": docker("exec", target, "sh", "-c", command, timeout=15)
                }
            docker(op, target)
            return {"ok": True}
        if not owner:
            abort(403)
        name = slug(data.get("name"))
        if op == "export":
            current = self.active(name)
            if not current:
                abort(404)
            return {
                "compose": yaml.safe_dump(
                    json.loads((current / "compose.json").read_text()), sort_keys=False
                )
            }
        require(op in ("install", "update", "restore", "backup", "uninstall"))
        return self.deploy(name, op, data)
