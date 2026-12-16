"""Owner-approved video placement. All assignments share the scheduler lock."""

import hashlib
import re
import secrets
import shutil
import socket
import tempfile
import time
from pathlib import Path

from flask import abort, jsonify, request, send_file

from harbor import playback

LEASE = 60
MAX_TRANSFER = 1024**3 - 1
REMOTE = ("Assigned", "Remote")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def allowed(worker, now):
    a, b = worker["start"], worker["end"]
    return a == b or (time.localtime(now).tm_hour - a) % 24 < (b - a) % 24


def availability(worker, stats, now):
    if not allowed(worker, now):
        return "Outside schedule"
    if not stats or now - stats["seen"] > 25:
        return "Offline"
    if not stats["ffmpeg"]:
        return "FFmpeg missing"
    if stats["battery"] and not worker["battery"]:
        return "On battery"
    if stats["cpu"] >= 80 or stats["ram"] < 1024 or stats["hot"]:
        return "Busy"
    return "Available"


def release(j, reason):
    j.pop("assignment", None)
    j.update(state="Queued", reason=reason, placement="Local server")


def wake(mac):
    address = bytes.fromhex(mac.replace(":", ""))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(b"\xff" * 6 + address * 16, ("255.255.255.255", 9))


def report(d, now):
    fields = ("cores", "cpu", "ram", "free")
    if not all(type(d.get(k)) is int and 0 <= d[k] <= 2**53 for k in fields):
        abort(400)
    if not all(type(d.get(k)) is bool for k in ("ffmpeg", "hot", "battery")):
        abort(400)
    return dict(
        seen=now,
        arch=str(d.get("arch", ""))[:32],
        **{k: d[k] for k in (*fields, "ffmpeg", "hot", "battery")},
    )


class Pool:
    def __init__(self, q):
        self.q = q
        self.workers = q.state.setdefault("workers", {})
        self.stats = {}
        self.invite = None
        self.last_wake = {}

    def expire(self, now):
        for j in self.q.jobs:
            if j["state"] not in REMOTE:
                continue
            assignment = j["assignment"]
            worker = self.workers.get(assignment["worker"])
            if (
                not worker
                or now >= assignment["until"]
                or not allowed(worker, now)
                or self.q.state["prefs"]["focus"]
            ):
                self.fallback(j, "Assignment ended")

    def fallback(self, j, reason):
        worker = j["placement"]
        release(j, reason)
        self.q.save(f"{worker} → local server · {reason}")

    def listing(self):
        now = time.time()
        rows = []
        for key, w in self.workers.items():
            stats = self.stats.get(key)
            tasks = [
                j["kind"]
                for j in self.q.jobs
                if j.get("assignment", {}).get("worker") == key
            ]
            rows.append(
                dict(
                    id=key,
                    name=w["name"],
                    start=w["start"],
                    end=w["end"],
                    battery=w["battery"],
                    mac=w["mac"],
                    stats=stats,
                    tasks=tasks,
                    status=availability(w, stats, now),
                )
            )
        return rows

    def owner(self, d):
        now = time.time()
        op = d.get("op")
        if op == "invite":
            code = secrets.token_urlsafe(24)
            self.invite = (digest(code), now + 120)
            return dict(code=code)
        key = d.get("worker")
        if not isinstance(key, str) or key not in self.workers:
            abort(404, "Worker unavailable.")
        w = self.workers[key]
        if op == "revoke":
            del self.workers[key]
            self.stats.pop(key, None)
            self.expire(now)
            self.q.save("Revoked " + w["name"])
        elif op == "policy":
            if not all(
                type(d.get(k)) is int and 0 <= d[k] <= 23 for k in ("start", "end")
            ):
                abort(400, "Enter hours from 0 to 23.")
            mac = d.get("mac", "")
            if (
                not isinstance(mac, str)
                or mac
                and not re.fullmatch(r"([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac)
            ):
                abort(400, "Use six colon-separated MAC bytes.")
            w.update(
                start=d["start"],
                end=d["end"],
                mac=mac,
                battery=d.get("battery") is True,
            )
            self.expire(now)
            self.q.save("Updated worker policy · " + w["name"])
        elif op == "send":
            j = self.q.job(d.get("id"))
            if j["kind"] not in ("remux", "transcode") or j["state"] not in (
                "Suggested",
                "Queued",
                "Paused",
                "Waiting",
            ):
                abort(409, "Only pending video jobs can be sent.")
            if self.q.state["prefs"]["focus"]:
                abort(409, "Exit focus mode first.")
            if max(j["stamp"][0], j["reserve"]) > MAX_TRANSFER:
                abort(409, "Large transfers stay local.")
            status = availability(w, self.stats.get(key), now)
            if status == "Offline" and w["mac"]:
                if now - self.last_wake.get(key, 0) < 300:
                    abort(409, "A wake request was already sent.")
                self.last_wake[key] = now
                try:
                    wake(w["mac"])
                except OSError:
                    j.update(
                        approved=True,
                        state="Queued",
                        reason="Wake failed · queued locally",
                    )
                    self.q.save("Wake failed · queued locally")
                    return dict(ok=True)
            elif status != "Available":
                abort(409, status)
            j.update(
                approved=True,
                state="Assigned",
                placement=w["name"],
                reason="Waiting for " + w["name"],
                assignment=dict(worker=key, until=now + LEASE),
            )
            self.q.save("Assigned " + j["kind"] + " to " + w["name"])
        else:
            abort(400)
        return dict(ok=True)

    def pair(self, d):
        code = d.get("code")
        if (
            not self.invite
            or self.invite[1] <= time.time()
            or not isinstance(code, str)
            or not secrets.compare_digest(digest(code), self.invite[0])
        ):
            abort(401, "Invalid or expired invitation.")
        name = d.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48:
            abort(400)
        self.invite = None
        token = secrets.token_urlsafe(32)
        key = secrets.token_hex(10)
        self.workers[key] = dict(
            name=name.strip(),
            secret=digest(token),
            start=0,
            end=0,
            battery=False,
            mac="",
        )
        self.q.save("Paired worker · " + name)
        return dict(token=key + "." + token)

    def identify(self):
        auth = request.headers.get("Authorization", "")
        key, _, secret = auth.removeprefix("Bearer ").partition(".")
        if (
            not auth.startswith("Bearer ")
            or key not in self.workers
            or not secrets.compare_digest(digest(secret), self.workers[key]["secret"])
        ):
            abort(401)
        return key

    def poll(self, key, d):
        now = time.time()
        stats = self.stats[key] = report(d, now)
        self.expire(now)
        w = self.workers[key]
        status = availability(w, stats, now)
        if status != "Available":
            return dict(wait=status)
        assigned = [
            j for j in self.q.jobs if j.get("assignment", {}).get("worker") == key
        ]
        if not assigned or any(j["state"] == "Remote" for j in assigned):
            return dict(wait="Idle")
        j = min(assigned, key=lambda j: (-j["priority"], j["at"]))
        if stats["free"] < j["stamp"][0] + j["reserve"] + 512 * 1024**2:
            self.fallback(j, "Worker storage low")
            return dict(wait="Low disk")
        ticket = secrets.token_urlsafe(24)
        j["assignment"].update(
            ticket=digest(ticket), until=now + LEASE, deadline=now + 7200
        )
        j.update(state="Remote", reason="Processing on " + w["name"])
        self.q.save("Started " + j["kind"] + " on " + w["name"])
        return dict(ticket=ticket, recipe=j["recipe"], size=j["stamp"][0])

    def lease(self):
        key = self.identify()
        self.expire(time.time())
        ticket = digest(request.headers.get("X-Assignment", ""))
        for j in self.q.jobs:
            a = j.get("assignment", {})
            if (
                j["state"] == "Remote"
                and a.get("worker") == key
                and secrets.compare_digest(a["ticket"], ticket)
            ):
                path = self.q.library.path(j["path"])
                if not path.is_file() or playback.signature(path) != j["stamp"]:
                    self.fallback(j, "Source changed")
                    abort(409)
                return j, path
        abort(409, "Assignment expired or completed.")


def register_workers(app, q, owner):
    pool = q.pool

    @app.route("/api/v1/workers", methods=["GET", "POST"])
    def worker_settings():
        owner()
        with q.lock:
            if request.method == "GET":
                return jsonify(workers=pool.listing())
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            return jsonify(pool.owner(data))

    @app.post("/api/v1/worker/<action>")
    def worker_rpc(action):
        if action == "result":
            return publish()
        d = request.get_json()
        if not isinstance(d, dict):
            abort(400)
        with q.lock:
            if action == "pair":
                return jsonify(pool.pair(d))
            key = pool.identify()
            if action == "poll":
                return jsonify(pool.poll(key, d))
            job, path = pool.lease()
            if action == "source":
                return send_file(
                    path,
                    mimetype="application/octet-stream",
                    as_attachment=True,
                    download_name="input",
                    conditional=False,
                )
            if action == "fail":
                pool.fallback(job, "Worker could not finish")
            elif action == "renew":
                now = time.time()
                stats = pool.stats[key] = report(d, now)
                if (
                    stats["hot"]
                    or stats["battery"]
                    and not pool.workers[key]["battery"]
                ):
                    pool.fallback(job, "Worker power or temperature limit")
                    abort(409)
                a = job["assignment"]
                a["until"] = min(now + LEASE, a["deadline"])
            else:
                abort(404)
            return jsonify(ok=True)

    def publish():
        with q.lock:
            job, source = pool.lease()
            limit = min(MAX_TRANSFER, job["reserve"] * 2 + 16 * 1024**2)
            if not request.content_length or request.content_length > limit:
                abort(413)
            if shutil.disk_usage(q.cache).free < request.content_length + 512 * 1024**2:
                abort(503, "Server storage low.")
        # Transfer and inspect outside the lock. Recheck the lease before publication.
        tmp = tempfile.NamedTemporaryFile(dir=q.cache, suffix=".part.mp4", delete=False)
        path = Path(tmp.name)
        try:
            with tmp:
                shutil.copyfileobj(request.stream, tmp)
            info = playback.probe(path)
            recipe = job["recipe"]
            if recipe["mode"] == "transcode" and (
                info["width"] > recipe["width"] or info["height"] > recipe["height"]
            ):
                abort(422)
            if (
                info["video"] != "h264"
                or info["audio"] not in (None, "aac")
                or abs(info["duration"] - playback.probe(source)["duration"]) > 2
            ):
                abort(422)
            with q.lock:
                job, _ = pool.lease()
                path.replace(q.output(job))
                job.pop("assignment")
                job.update(state="Ready", reason="Completed on " + job["placement"])
                q.save("Received video from " + job["placement"])
                return jsonify(ok=True)
        finally:
            path.unlink(missing_ok=True)
