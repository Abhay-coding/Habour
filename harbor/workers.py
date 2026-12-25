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

from harbor import playback, quiet
from harbor.energy import profile as power_profile

LEASE = 60
MAX_TRANSFER = 1024**3 - 1
REMOTE = ("Assigned", "Remote")
UNSTABLE = 1800  # Rest after two failed assignments in this time.
MOVES = 2
WAKES = 3  # Automatic wake requests for one computer in a day.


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
    if stats.get("foreground"):
        return "Foreground app active"
    if not stats["cores"] or stats["arch"].lower() in ("", "unknown"):
        return "Hardware unknown"
    if not stats["ffmpeg"]:
        return "FFmpeg missing"
    if stats["battery"] and not worker["battery"]:
        return "On battery"
    if stats["cpu"] >= 80 or stats["ram"] < 1024 or stats["hot"]:
        return "Busy"
    return "Available"


def release(j, reason):
    j.pop("remaining", None)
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
        foreground=d.get("foreground") is True,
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
        self.wakes = {}
        self.trouble = {}

    def shaky(self, key, now):
        """A computer that dropped two videos recently gets no new ones for a while."""
        recent = [at for at in self.trouble.get(key, []) if 0 <= now - at < UNSTABLE]
        self.trouble[key] = recent
        return len(recent) >= 2

    def learn(self, j, now):
        """Correct future estimates with the time this computer really needed."""
        a = j["assignment"]
        worker = self.workers.get(a["worker"])
        if not worker or not a.get("started") or not a.get("estimate"):
            return
        ratio = max(0.2, min(5, (now - a["started"]) / a["estimate"]))
        worker["pace"] = round(0.7 * worker.get("pace", 1) + 0.3 * ratio, 2)

    def rouse(self, j, now):
        """Wake one computer the owner approved for this, when nothing else can help."""
        if self.q.state["prefs"]["focus"] or self.q.metrics.get("battery"):
            return
        for key in j["eligible"]:
            w = self.workers.get(key)
            today = [at for at in self.wakes.get(key, []) if 0 <= now - at < 86400]
            if (
                not w
                or not w.get("wake")
                or not w["mac"]
                or availability(w, self.stats.get(key), now) != "Offline"
                or now - self.last_wake.get(key, 0) < 900
                or len(today) >= WAKES
                or self.shaky(key, now)
            ):
                continue
            self.last_wake[key] = now
            self.wakes[key] = [*today, now]
            try:
                wake(w["mac"])
            except OSError:
                self.note(j, f"Could not send a wake request to {w['name']}")
                return
            self.q.explain(
                "Devices",
                f"Asked {w['name']} to wake up",
                "A video you approved for it is waiting and no other computer is free.",
                "Info",
                now=now,
                action="Sent one Wake-on-LAN request",
            )
            return

    def note(self, j, message):
        history = self.q.state.setdefault("placements", [])
        history.insert(
            0, dict(at=int(time.time()), job=j["id"], kind=j["kind"], text=message)
        )
        del history[32:]
        self.q.save(message)

    def comparison(self, j, key, now):
        worker = self.workers[key]
        stats = self.stats.get(key)
        status = availability(worker, stats, now)
        if status != "Available":
            return dict(reason=status)
        if any(task.get("assignment", {}).get("worker") == key for task in self.q.jobs):
            return dict(reason="Already processing a video")
        size = j["stamp"][0] + j["reserve"]
        if stats["free"] < size + 512 * 1024**2:
            return dict(reason="Not enough free space")
        if self.shaky(key, now):
            return dict(reason="Automatic placement paused after recent failures")
        cores = min(16, stats["cores"]) * (1 - stats["cpu"] / 100)
        transfer = size * 8 / (worker.get("mbps", 100) * 1e6)
        work = j.get("duration", 60) * (0.04 if j["kind"] == "remux" else 4)
        seconds = max(1, round((transfer + work / cores) * worker.get("pace", 1)))
        return dict(seconds=seconds, joules=seconds * worker.get("watts", 65))

    def place(self, j, keys, now):
        choices = []
        for key in keys:
            if key not in self.workers:
                continue
            estimate = self.comparison(j, key, now)
            if "seconds" in estimate:
                choices.append((estimate["seconds"], estimate["joules"], key))
        if not choices:
            return False
        j.pop("eligible", None)
        seconds, energy, key = min(choices)
        fastest = seconds
        profile = power_profile(self.q.state)
        if self.q.state.get("energy", True) and j["priority"] < 3:
            # Bound the delay and only compare computers approved for this video.
            candidates = [
                c for c in choices if c[0] <= min(fastest * profile["share"], fastest + profile["seconds"])
            ]
            quickest = energy
            seconds, energy, key = min(candidates, key=lambda c: (c[1], c[0], c[2]))
            # Joules, estimated from the wattage the owner entered.
            if quickest > energy:
                quiet.bump(self.q.state, now, saved=round(quickest - energy))
        name = self.workers[key]["name"]
        reason = f"Automatic · {name} · estimated {seconds}s including transfer, {energy / 3600:.2f} Wh"
        if seconds > fastest:
            reason += f" · lower estimated energy (+{seconds - fastest}s)"
        j.update(
            approved=True,
            state="Assigned",
            placement=name,
            reason=reason,
            remaining=[k for k in keys if k != key],
            assignment=dict(
                worker=key,
                until=now + LEASE,
                estimate=round(seconds / self.workers[key].get("pace", 1)),
            ),
        )
        self.note(j, reason)
        return True

    def distribute(self, now):
        # Only pending, individually approved videos can move. Never restart
        # a local encode just because a faster worker has checked in.
        if self.q.suspended() or self.q.updates_first(now):
            return
        for j in sorted(self.q.jobs, key=lambda task: (-task["priority"], task["at"])):
            if (
                j.get("eligible")
                and j["approved"]
                and j["state"] in ("Queued", "Waiting")
            ):
                if not self.place(j, j["eligible"], now):
                    self.rouse(j, now)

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
                or self.q.suspended()
            ):
                self.fallback(j, "Assignment ended", now)

    def fallback(self, j, reason, now=None):
        worker = j["placement"]
        keys = j.get("remaining", [])
        if j["state"] == "Remote":
            # Only work that really started and stopped counts against a computer.
            at = now if now is not None else time.time()
            self.trouble.setdefault(j["assignment"]["worker"], []).append(at)
            j["moves"] = j.get("moves", 0) + 1
        if j.get("moves", 0) >= MOVES:
            keys = []  # Finish here instead of moving between computers again.
        if keys and not self.q.suspended():
            if self.place(j, keys, now if now is not None else time.time()):
                self.note(j, f"{worker} → {j['placement']} · {reason}")
                return
        release(j, reason)
        if keys:
            j["eligible"] = keys
        self.note(j, f"{worker} → local server · {reason}")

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
                    mbps=w.get("mbps", 100),
                    watts=w.get("watts", 65),
                    wake=w.get("wake", False),
                    pace=w.get("pace"),
                    resting=self.shaky(key, now),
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
            ticket = secrets.token_hex(16)
            self.invite = dict(id=ticket, secret=digest(code), until=now + 120)
            return dict(code=code, id=ticket)
        if op == "invite-status":
            invite = self.invite
            if not invite or invite["id"] != d.get("id"):
                return dict(status="inactive")
            if "name" in invite:
                return dict(status="paired", name=invite["name"])
            if d.get("cancel") is True or invite["until"] <= now:
                self.invite = None
                return dict(status="inactive")
            return dict(status="waiting", remaining=invite["until"] - now)
        key = d.get("worker")
        if op == "auto":
            keys = d.get("workers")
            if (
                not isinstance(keys, list)
                or not keys
                or len(keys) > len(self.workers)
                or not all(isinstance(k, str) and k in self.workers for k in keys)
                or len(set(keys)) != len(keys)
            ):
                abort(400, "Select paired computers for this video.")
        elif not isinstance(key, str) or key not in self.workers:
            abort(404, "Worker unavailable.")
        w = self.workers.get(key) if op != "auto" else None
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
            for field, limit in (("mbps", 100000), ("watts", 5000)):
                if field in d and (
                    type(d[field]) is not int or not 1 <= d[field] <= limit
                ):
                    abort(
                        400,
                        "Enter a positive connection speed and power estimate within range.",
                    )
            w.update(
                mbps=d.get("mbps", w.get("mbps", 100)),
                watts=d.get("watts", w.get("watts", 65)),
                start=d["start"],
                end=d["end"],
                mac=mac,
                battery=d.get("battery") is True,
                wake=bool(mac) and d.get("wake", w.get("wake")) is True,
            )
            self.expire(now)
            self.q.save("Updated worker policy · " + w["name"])
        elif op in ("send", "auto"):
            j = self.q.job(d.get("id"))
            if j["kind"] not in ("remux", "transcode") or j["state"] not in (
                "Suggested",
                "Queued",
                "Paused",
                "Waiting",
            ):
                abort(409, "Only pending video jobs can be sent.")
            if self.q.suspended():
                abort(409, "Exit focus mode or resume automation first.")
            if max(j["stamp"][0], j["reserve"]) > MAX_TRANSFER:
                abort(409, "Large transfers stay local.")
            if op == "auto":
                if not self.place(j, keys, now):
                    release(j, "No selected worker available")
                    j["eligible"] = keys
                    j["approved"] = True
                    self.note(j, "No selected worker available · queued locally")
                return dict(ok=True)
            status = availability(w, self.stats.get(key), now)
            if status == "Offline" and w["mac"]:
                if now - self.last_wake.get(key, 0) < 300:
                    abort(409, "A wake request was already sent.")
                self.last_wake[key] = now
                try:
                    wake(w["mac"])
                except OSError:
                    j.pop("eligible", None)
                    j.update(
                        approved=True,
                        state="Queued",
                        reason="Wake failed · queued locally",
                    )
                    self.note(j, "Wake failed · queued locally")
                    return dict(ok=True)
            elif status != "Available":
                abort(409, status)
            j.pop("eligible", None)
            j.update(
                approved=True,
                state="Assigned",
                placement=w["name"],
                reason="Waiting for " + w["name"],
                assignment=dict(worker=key, until=now + LEASE),
            )
            self.note(j, "Assigned " + j["kind"] + " to " + w["name"])
        else:
            abort(400)
        return dict(ok=True)

    def pair(self, d):
        code = d.get("code")
        if (
            not self.invite
            or "secret" not in self.invite
            or self.invite["until"] <= time.time()
            or not isinstance(code, str)
            or not secrets.compare_digest(digest(code), self.invite["secret"])
        ):
            abort(401, "Invalid or expired invitation.")
        name = d.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48:
            abort(400)
        self.invite = dict(id=self.invite["id"], name=name.strip())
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
            for j in self.q.jobs:
                if (
                    j["state"] == "Assigned"
                    and "remaining" in j
                    and j["assignment"]["worker"] == key
                ):
                    self.fallback(j, status, now)
            return dict(wait=status)
        self.distribute(now)
        assigned = [
            j for j in self.q.jobs if j.get("assignment", {}).get("worker") == key
        ]
        if self.q.updates_first(now):
            # Hand back work that has not started so the update can proceed.
            for j in assigned:
                if j["state"] == "Assigned":
                    release(j, "Waiting for a Harbor update")
                    j["eligible"] = [key]
            if not any(j["state"] == "Remote" for j in assigned):
                return dict(wait="Server maintenance")
        if not assigned or any(j["state"] == "Remote" for j in assigned):
            return dict(wait="Idle")
        j = min(assigned, key=lambda j: (-j["priority"], j["at"]))
        if stats["free"] < j["stamp"][0] + j["reserve"] + 512 * 1024**2:
            self.fallback(j, "Worker storage low")
            return dict(wait="Low disk")
        ticket = secrets.token_urlsafe(24)
        j["assignment"].update(
            ticket=digest(ticket),
            until=now + LEASE,
            deadline=now + 7200,
            started=now,
        )
        j.update(state="Remote", reason="Processing on " + w["name"])
        self.note(j, "Started " + j["kind"] + " on " + w["name"])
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
                rows = pool.listing()
                if "video" in request.args:
                    job = q.job(request.args["video"])
                    if job["kind"] not in ("remux", "transcode") or job["state"] not in (
                        "Suggested", "Queued", "Waiting", "Paused"
                    ):
                        abort(409, "This video is no longer waiting for placement.")
                    now = time.time()
                    for row in rows:
                        row["estimate"] = pool.comparison(job, row["id"], now)
                return jsonify(
                    workers=rows,
                    history=q.state.get("placements", []),
                    local=[
                        j["kind"]
                        for j in q.jobs
                        if j["state"] in ("Running", "Waiting", "Queued")
                    ],
                )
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
                    stats["foreground"]
                    or stats["ram"] < 512
                    or stats["hot"]
                    or stats["battery"]
                    and not pool.workers[key]["battery"]
                ):
                    pool.fallback(
                        job, "Worker yielded to foreground or resource limits"
                    )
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
                pool.learn(job, time.time())
                job.pop("assignment")
                job.pop("remaining", None)
                job.update(state="Ready", reason="Completed on " + job["placement"])
                pool.note(job, "Received video from " + job["placement"])
                return jsonify(ok=True)
        finally:
            path.unlink(missing_ok=True)
