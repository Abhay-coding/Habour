"""Harbor. Single-process service with serialized state and storage mutations."""

import contextlib
import hashlib
import json
import os
import platform
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import segno
from flask import Flask, abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from harbor.background import HIDDEN
from harbor import autonomy, away, network, points, wifi
from harbor.admin import register
from harbor.backup import duplicate_groups
from harbor.backup import coverage, status as backup_status
from harbor.cloud import register_cloud
from harbor.companion import register_companion, tools
from harbor.compute import register_compute
from harbor.engine import write
from harbor.gallery import label
from harbor.phone import Release, Tickets
from harbor.storage import Library

SMALL = 1024**2
# Phones may send one photo or file each. Uploads have their own checks.
LARGER = {"/api/v1/transfers": 12 * 1024**2, "/api/v1/worker/result": 1024**3}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def gpu_usage():
    try:
        executable = shutil.which("nvidia-smi")
        if not executable:
            return None
        result = subprocess.run(
            [
                executable,
                "--query-gpu=utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=2,
            capture_output=True,
            check=True,
            text=True,
            **HIDDEN,
        )
        return max(
            (int(x) for x in result.stdout.splitlines() if x.strip().isdigit()),
            default=None,
        )
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None


class DashboardGPU:
    """Refresh the shared reading on demand without waiting in HTTP requests."""

    def __init__(self, logger):
        self.logger = logger
        self.lock = threading.Lock()
        self.worker = None
        self.next_refresh = None
        self.sample = None
        self.failed = False

    def read(self):
        with self.lock:
            now = time.monotonic()
            if self.worker is None and (self.next_refresh is None or now >= self.next_refresh):
                worker = threading.Thread(target=self.refresh, name="harbor-gpu", daemon=True)
                try:
                    worker.start()
                except RuntimeError:
                    self.next_refresh = now + 30
                    self.failed = True
                    self.logger.warning("Unable to start the dashboard GPU probe")
                else:
                    self.worker = worker
            if self.sample is None:
                return dict(gpu=None, gpu_sampled_at=None,
                            gpu_status="checking" if self.next_refresh is None else "unavailable")
            usage, sampled, sampled_at = self.sample
            status = "stale" if self.failed or now - sampled >= 15 else "current"
            return dict(gpu=usage, gpu_sampled_at=sampled_at, gpu_status=status)

    def refresh(self):
        usage = None
        try:
            usage = gpu_usage()
        finally:
            with self.lock:
                now = time.monotonic()
                self.failed = usage is None
                self.next_refresh = now + (30 if self.failed else 5)
                if not self.failed:
                    self.sample = usage, now, int(time.time())
                self.worker = None


def battery():
    try:
        now = psutil.sensors_battery()
    except (AttributeError, OSError):
        return None
    return now and dict(percent=round(now.percent), plugged=bool(now.power_plugged))


def metrics(root, *, include_gpu=True):
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(str(root if root.is_dir() else root.parent))
    temp = None
    if hasattr(psutil, "sensors_temperatures"):
        temps = [
            s.current
            for group in psutil.sensors_temperatures().values()
            for s in group
            if s.current is not None
        ]
        temp = max(temps, default=None)
    return dict(
        host=platform.node(),
        system=platform.system(),
        cpu=psutil.cpu_percent(),
        gpu=gpu_usage() if include_gpu else None,
        ram=mem.percent,
        used=mem.total - mem.available,
        total=mem.total,
        cores=psutil.cpu_count(),
        disk=disk.percent,
        capacity=disk.total,
        taken=disk.used,
        free=disk.free,
        uptime=int(time.time() - psutil.boot_time()),
        temp=temp,
        battery=battery(),
        services=[
            dict(name="Harbor API", status="Online"),
            dict(name="Library", status="Online" if root.is_dir() else "Unavailable"),
        ],
    )


def create_app(directory=None):
    app = Flask(__name__)
    app.config["MONITOR"] = directory is None
    app.config["MONITOR_TICK"] = 0
    app.config["MAX_CONTENT_LENGTH"] = 1024**3
    base = Path(directory or os.getenv("HARBOR_HOME", ".harbor")).resolve()
    base.mkdir(exist_ok=True, parents=True, mode=0o700)
    db = base / "state.json"
    state = points.load(
        base,
        "state.json",
        lambda: dict(name="", auth={}, events=[], prefs={}, apps=[], shares=[]),
    )
    recovered = state.pop("recovered", None)
    state.setdefault("members", {})
    library = Library(base)
    dashboard_gpu = DashboardGPU(app.logger)
    guard = app.extensions["guard"] = threading.RLock()
    setup = secrets.token_urlsafe(18)
    app.config["SETUP_CODE"] = setup
    pairing = {}
    tickets = Tickets()
    release = app.extensions["phone_release"] = Release(app.config["MONITOR"])
    failures = []
    strangers = wifi.Attempts()
    origin = os.getenv("HARBOR_URL", "").rstrip("/")
    parsed = urlsplit(origin)
    if origin and (
        not origin.startswith("https://")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
        or any(c.isspace() for c in origin)
        or parsed.port == 0
    ):
        raise ValueError("HARBOR_URL must be an HTTPS origin")

    app.config["PRIVATE_URL"] = origin
    app.config["EXTERNAL_URL"] = origin
    app.config["LOCAL_PORT"] = 8787
    app.config["INSTANCE"] = secrets.token_hex(16)
    phone_checks = network.PhoneChecks(app.config["INSTANCE"])
    app.config["PROBE"] = secrets.token_hex(16)
    app.config["NETWORK"] = network.state(
        "Waiting for a check" if origin else "Local only"
    )

    def save(event=None):
        if event:
            state["events"] = [
                dict(at=int(time.time()), text=event),
                *state["events"][:99],
            ]
        write(db, state)

    def token():
        return digest(
            request.headers.get("Authorization", "").removeprefix("Bearer ")
            or request.cookies.get("harbor", "")
        )

    def admit(name, browser, now):
        """Give a phone read-only access of its own and answer with its key."""
        key = secrets.token_urlsafe(32)
        device = secrets.token_hex(8)
        if "name" in pairing:
            pairing["phone"] = device
        state["auth"][digest(key)] = dict(
            kind="browser" if browser else "phone",
            role="viewer",
            until=now + 90 * 86400,
            name=name,
            id=device,
        )
        save("Phone paired")
        if not browser:
            return jsonify(token=key)
        res = jsonify(ok=True)
        res.set_cookie(
            "harbor",
            key,
            httponly=True,
            samesite="Strict",
            secure=True,
            max_age=90 * 86400,
        )
        return res

    def redeem(code, data, route, now):
        """Use up the open code, if this is it and it was made for this route."""
        if (
            pairing.get("hash") != digest(code)
            or pairing["until"] <= now
            or pairing["origin"] != route
        ):
            abort(401, "Pairing expired or already used.")
        pairing.pop("hash")
        pairing["name"] = str(data.get("name", "Phone")).strip()[:48] or "Phone"
        return pairing["name"]

    def renew(name, password):
        """Replace the owner's password and recovery key and end every session."""
        recovery = secrets.token_urlsafe(24)
        state.update(
            name=name,
            password=generate_password_hash(password),
            recovery=digest(recovery),
            auth={},
        )
        pairing.clear()
        return recovery

    def cut_off(now):
        """Drop shared clipboards and worker PCs, which hold keys of their own."""
        app.extensions["clips"].clear()
        queue = app.extensions["compute"]
        with queue.lock:
            queue.pool.invite = None
            queue.pool.workers.clear()
            queue.pool.stats.clear()
            queue.pool.expire(now)
            queue.save("Worker access reset during account recovery")

    def reset_password(password):
        """Set a new owner password from the Harbor window. No web route calls this.

        The window asks Windows who is there first. Household accounts stay.
        """
        if not isinstance(password, str) or not 12 <= len(password) <= 512:
            raise ValueError("Use a password of 12 to 512 characters.")
        with guard:
            if not state["name"]:
                raise ValueError("Create your owner account in the dashboard first.")
            now = time.time()
            points.capture(base, "Before a password reset", now)
            before = dict(state)
            try:
                recovery = renew(state["name"], password)
                state["links"] = {}
                save("Owner password reset on this PC")
            except BaseException:
                state.clear()
                state.update(before)
                raise
            failures.clear()
            # The new password is saved. Nothing below may hide the new key.
            try:
                cut_off(now)
                points.capture(base, "After a password reset", now)
            except (OSError, ValueError):
                app.logger.warning("Password reset. Check storage.")
        return recovery

    app.extensions["reset_password"] = reset_password

    def identity():
        rec = state["auth"].get(token(), {})
        if rec.get("until", 0) <= time.time():
            return None
        return rec["role"] if rec.get("kind") == "browser" else rec.get("kind")

    def holder():
        """The paired phone whose key came with this request."""
        rec = state["auth"].get(token(), {})
        return rec if rec.get("kind") == "phone" and rec["until"] > time.time() else None

    def phones_only(route):
        """Requests from Harbor's phone listeners get pairing and phone actions."""
        if request.headers.get("Origin"):
            abort(403)
        if request.path == "/api/v1/pair" and request.method == "POST" and route == "wifi":
            return
        if route == "away" and request.path == "/api/v1/status" and secrets.compare_digest(
            request.headers.get("X-Harbor-Probe", "").encode(), app.config["PROBE"].encode()
        ):
            return
        # Nobody else outside learns more than that something is here.
        caller, now = route + request.remote_addr, time.time()
        with guard:
            if holder():
                if not wifi.PHONE.fullmatch(request.path):
                    abort(403)
                return
            if strangers.full(caller, now):
                abort(429, "Too many attempts. Try again in one minute.")
            strangers.add(caller, now)
        abort(401, "Pair this phone again.")

    register(app, base, state, guard, identity, token, save, library)
    register_cloud(app, state, library, guard, identity, token, save, origin)
    register_companion(app, state, library, guard, identity, token, save)
    register_compute(app, base, guard, state, identity, library, metrics)
    if recovered:
        app.extensions["compute"].note_recovery(recovered)

    home_wifi = app.extensions["wifi"] = wifi.Wifi(app, base, state, guard, save)
    outside = app.extensions["away"] = away.Away(app, base, state, guard, save)
    private = app.extensions["private"] = away.Private(app, base, state, guard, save)

    @app.before_request
    def protect():
        route = request.environ.get(wifi.ROUTE)
        if route:
            phones_only(route)
        origin = app.config["PRIVATE_URL"]
        if not origin and request.endpoint == "status":
            origin = app.config.get("PROBE_URL", "")
        if not route and request.host.split(":")[0] not in (
            "127.0.0.1",
            "localhost",
            urlsplit(origin).hostname or "localhost",
        ):
            abort(403)
        if request.method != "GET" and request.method != "HEAD":
            if request.headers.get("X-Harbor") != "1":
                abort(403)
            if request.headers.get("Origin") not in (
                None,
                origin,
                request.host_url.rstrip("/"),
            ):
                abort(403)
            # Nobody may fill the memory before Harbor knows who is asking.
            if request.path == "/api/v1/file":
                with guard:
                    if identity() != "owner":
                        abort(401)
            else:
                request.max_content_length = LARGER.get(request.path, SMALL)
        if os.getenv("HARBOR_DEBUG"):
            app.logger.warning("%s %s", request.method, request.path)

    @app.after_request
    def headers(response):
        if request.endpoint == "status" and response.status_code == 200:
            response.headers["X-Harbor-Instance"] = app.config["INSTANCE"]
            if here():
                response.headers["X-Harbor-Monitor"] = str(app.config["MONITOR_TICK"])
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; base-uri 'none'",
            }
        )
        return response

    @app.errorhandler(HTTPException)
    def problem(e):
        return jsonify(error=e.description), e.code

    @app.errorhandler(OSError)
    def unavailable(e):
        if isinstance(e, PermissionError) and request.path in ("/api/v1/file", "/api/v1/files"):
            return jsonify(error="Access denied. Check Harbor’s permissions on this folder."), 403
        return jsonify(
            error="Storage unavailable. Check free space, permissions and mounts."
        ), 503

    @app.errorhandler(RecursionError)
    def nested(e):
        return jsonify(error="Invalid request."), 400

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/v1/status")
    def status():
        if request.environ.get(wifi.ROUTE):
            return jsonify(setup=False, signed=True)
        # The watchdog asks here. Busy work elsewhere must not look like a crash.
        return jsonify(
            setup=not state["name"],
            signed=identity() in ("owner", "operator", "viewer"),
            **(dict(desktop=True) if here() and "desktop" in app.extensions else {}),
        )

    def here():
        """Whether this request was made on the server itself, not passed on to it."""
        return (
            not request.environ.get(wifi.ROUTE)
            and request.remote_addr == "127.0.0.1"
            and request.host.split(":")[0] in ("127.0.0.1", "localhost")
            and not any(k.startswith(("X-Forwarded", "Tailscale")) for k, _ in request.headers)
        )

    @app.post("/api/v1/desktop")
    def desktop():
        """Controls of the Windows app itself: startup, data folder and stopping."""
        data = request.get_json() if request.is_json else {}
        if not isinstance(data, dict):
            abort(400)
        if not here():
            abort(403, "Open Harbor on the server itself to change this.")
        controls = app.extensions.get("desktop")
        if not controls:
            abort(409, "This is only available in the Harbor app for Windows.")
        op = data.get("op", "status")
        if op == "forgot":
            # Anyone at this PC may ask. Windows decides who may continue.
            controls.ask("forgot")
            return jsonify(ok=True)
        with guard:
            if identity() != "owner":
                abort(401)
        if op == "startup":
            if type(data.get("enabled")) is not bool:
                abort(400)
            try:
                controls.startup(data["enabled"])
            except ValueError as exc:
                abort(409, str(exc))
            except OSError:
                abort(409, "Windows could not change this startup setting.")
        elif op == "folder":
            controls.folder()
        elif op == "stop":
            controls.ask("stop")
        elif op != "status":
            abort(400)
        return jsonify(controls.status())

    def reach():
        """Check the owner is here, at the server, before changing who can connect."""
        with guard:
            if identity() != "owner":
                abort(401)
        data = request.get_json() if request.is_json else {}
        if not isinstance(data, dict):
            abort(400)
        if data.get("op", "status") != "status" and request.host.split(":")[0] not in (
            "127.0.0.1",
            "localhost",
        ):
            abort(403, "Open Harbor on the server itself to change this.")
        return data

    @app.post("/api/v1/wifi")
    def change_wifi():
        data = reach()
        op = data.get("op", "status")
        if not home_wifi.offered:
            abort(409, "Wi-Fi pairing is not available on this server.")
        if op == "allow":
            if not home_wifi.allow(data.get("id")):
                abort(409, "The network changed. Check its name and try again.")
        elif op in ("on", "off"):
            home_wifi.switch(op == "on")
        elif op != "status":
            abort(400)
        return jsonify(home_wifi.status())

    @app.post("/api/v1/away")
    def change_away():
        return switch(outside)

    @app.post("/api/v1/private")
    def change_private():
        return switch(private)

    def switch(access):
        data = reach()
        op = data.get("op", "status")
        if not access.offered:
            abort(409, access.label + " is not available on this server.")
        if op == "on":
            access.turn_on(data.get("install") is True)
        elif op == "off":
            access.turn_off()
        elif op != "status":
            abort(400)
        return jsonify(access.status())

    @app.post("/api/v1/<action>")
    def change(action):
        origin = app.config["PRIVATE_URL"]
        data = request.get_json() if request.is_json else request.form
        if not isinstance(data, dict):
            abort(400)
        if action == "file":
            # The library takes the lock itself, after any slow copying.
            event = library.change(data, request.files, state, guard)
            with guard:
                save(event)
            return jsonify(ok=True)
        with guard:
            now = time.time()
            if request.environ.get(wifi.ROUTE) and action == "pair":
                # Counted per phone and apart from sign-in, so nobody on the
                # Wi-Fi can lock the owner out.
                caller, code = "pair" + request.remote_addr, data.get("code", "")
                if not isinstance(code, str):
                    abort(400)
                if strangers.full(caller, now):
                    abort(429, "Too many attempts. Try again in one minute.")
                strangers.add(caller, now)
                return admit(redeem(code, data, "wifi", now), False, now)
            if action in ("setup", "login", "recover", "pair", "app-pair"):
                failures[:] = [t for t in failures if now - t < 60]
                if len(failures) >= 12:
                    abort(429, "Too many attempts. Try again in one minute.")
                failures.append(now)
                recovery = None
                key = secrets.token_urlsafe(32)
                if action == "pair":
                    code = data.get("code", "")
                    if not isinstance(code, str):
                        abort(400)
                    browser = data.get("browser") is True
                    if not origin or (browser and not pairing.get("browser")):
                        abort(401, "Pairing expired or already used.")
                    name = redeem(code, data, origin, now)
                    failures.pop()
                    return admit(name, browser, now)
                if action == "app-pair":
                    holder = tickets.redeem(data.get("ticket"), origin, now)
                    device = state["auth"].get(holder)
                    if not device or device["until"] <= now:
                        abort(401, "This link expired or was already used. Scan a new code.")
                    # The app takes the browser's place, so one phone stays one entry.
                    del state["auth"][holder]
                    app.extensions["forget_phone"](device["id"])
                    app.extensions["clips"].pop(device["id"], None)
                    failures.pop()
                    return admit(device["name"], data.get("browser") is True, now)
                password = data.get("password", "")
                if not isinstance(password, str) or len(password) > 512:
                    abort(400)
                role = "owner"
                member = ""
                if action == "login":
                    member = str(data.get("member", "")).strip().casefold()
                    profile = state["members"].get(member) if member else state
                    if (
                        not state["name"]
                        or not check_password_hash(
                            (profile or state)["password"], password
                        )
                        or not profile
                    ):
                        abort(401, "Check the account and password.")
                    if member:
                        role = profile["role"]
                else:
                    expected = (
                        digest(setup)
                        if action == "setup" and not state["name"]
                        else (state.get("recovery") if action == "recover" else None)
                    )
                    if not expected or not secrets.compare_digest(
                        expected, digest(str(data.get("code", "")))
                    ):
                        abort(401, "Invalid setup or recovery code.")
                    name = state["name"] or str(data.get("name") or "").strip()
                    if not 1 <= len(name) <= 48 or len(password) < 12:
                        abort(
                            400,
                            "Enter a name and a password of at least 12 characters.",
                        )
                    recovery = renew(name, password)
                    if action == "recover":
                        state["members"] = {}
                        state["links"] = {}
                        cut_off(now)
                failures.pop()
                state["auth"] = {
                    k: v for k, v in state["auth"].items() if v["until"] > now
                }
                state["auth"][digest(key)] = dict(
                    kind=role,
                    member=member,
                    control=role == "operator",
                    until=now + 86400,
                )
                save(role.capitalize() + " signed in")
                res = jsonify(recovery=recovery)
                res.set_cookie(
                    "harbor",
                    key,
                    httponly=True,
                    samesite="Strict",
                    secure=bool(origin),
                    max_age=86400,
                )
                return res
            if action == "logout" and identity() in ("operator", "viewer"):
                state["auth"].pop(token())
                save()
                res = jsonify(ok=True)
                res.delete_cookie("harbor")
                return res
            if action in ("app-offer", "app-ticket"):
                if not identity():
                    abort(401)
                if state["auth"][token()]["kind"] != "browser":
                    abort(403)
                if action == "app-offer":
                    return jsonify(app=release.link())
                return jsonify(ticket=tickets.issue(token(), origin, now), url=origin)
            if identity() != "owner":
                abort(401)
            if action == "logout":
                state["auth"].pop(token())
                pairing.clear()
                with app.extensions["compute"].lock:
                    app.extensions["compute"].pool.invite = None
                save()
                res = jsonify(ok=True)
                res.delete_cookie("harbor")
                return res
            if action == "member":
                name = str(data.get("name", "")).strip()
                member = name.casefold()
                role = data.get("role")
                if not 1 <= len(name) <= 40 or member in (
                    "owner",
                    state["name"].casefold(),
                ):
                    abort(400, "Choose a unique household name.")
                if role == "remove":
                    if member not in state["members"]:
                        abort(404)
                    del state["members"][member]
                else:
                    if role not in ("viewer", "operator"):
                        abort(400)
                    password = data.get("password")
                    if member in state["members"]:
                        if password:
                            abort(409, "This account already exists.")
                        state["members"][member]["role"] = role
                    else:
                        if (
                            not isinstance(password, str)
                            or not 12 <= len(password) <= 512
                        ):
                            abort(400, "Use a password of 12 to 512 characters.")
                        state["members"][member] = dict(
                            name=name,
                            password=generate_password_hash(password),
                            role=role,
                        )
                state["auth"] = {
                    k: v for k, v in state["auth"].items() if v.get("member") != member
                }
                save(f"Household · {name} · {role}")
                return jsonify(ok=True)
            if action == "pair-ready":
                release.link()
                tailscale = (urlsplit(origin).hostname or "").endswith(".ts.net")
                return jsonify(
                    wifi=home_wifi.status() if home_wifi.offered else None,
                    ready=bool(origin),
                    network=segno.make("https://tailscale.com/download").png_data_uri(scale=5)
                    if tailscale
                    else None,
                )
            if action == "pair-status":
                if not pairing or pairing["id"] != data.get("id"):
                    return jsonify(status="inactive")
                if "name" in pairing:
                    return jsonify(status="paired", name=pairing["name"], phone=pairing["phone"])
                remaining = pairing["until"] - now
                if (
                    data.get("cancel") is True
                    or remaining <= 0
                    or pairing["origin"] not in (origin, "wifi")
                    or (pairing["origin"] == "wifi" and not home_wifi.listener)
                ):
                    pairing.clear()
                    return jsonify(status="inactive")
                return jsonify(
                    status="waiting",
                    remaining=remaining,
                    blocked=pairing["origin"] == "wifi" and home_wifi.blocked is True,
                )
            if action == "qr" and data.get("wifi") is True:
                code = secrets.token_urlsafe(24)
                link = home_wifi.link(code, platform.node() or "Harbor")
                if not link:
                    abort(409, "Wi-Fi access is off, or this is not an approved network.")
                pairing.clear()
                pairing.update(
                    id=secrets.token_hex(16),
                    hash=digest(code),
                    until=now + wifi.CODE,
                    browser=False,
                    origin="wifi",
                )
                home_wifi.firewall()
                return jsonify(id=pairing["id"], image=segno.make(link).png_data_uri(scale=5))
            if action == "qr":
                if not origin:
                    abort(409, "Configure an HTTPS HARBOR_URL to pair a phone.")
                code = secrets.token_urlsafe(24)
                pairing.clear()
                browser = data.get("browser") is True
                pairing.update(
                    id=secrets.token_hex(16),
                    hash=digest(code),
                    until=now + 120,
                    browser=browser,
                    origin=origin,
                )
                return jsonify(
                    id=pairing["id"],
                    image=segno.make(
                        origin + "/#pair/" + code
                        if browser
                        else json.dumps(dict(url=origin, code=code))
                    ).png_data_uri(scale=6),
                )
            if action == "permissions":
                for device in state["auth"].values():
                    if device["kind"] in ("phone", "browser") and device[
                        "id"
                    ] == data.get("id"):
                        access = data.get(
                            "role",
                            "trusted" if data.get("control") is True else "viewer",
                        )
                        own = access == "own"
                        # A family phone sees server health and one shared album.
                        family = access == "family"
                        access = "trusted" if own else "viewer" if family else access
                        if access not in ("viewer", "operator", "trusted"):
                            abort(400)
                        if device["kind"] == "browser" and (family or access == "trusted"):
                            abort(400)
                        if access != "trusted":
                            app.extensions["forget_phone"](device["id"])
                            app.extensions["clips"].pop(device["id"], None)
                        device["role"] = access
                        device["own"] = own
                        device["family"] = family
                        if data.get("name"):
                            device["name"] = label(data["name"])
                        device.pop("asked", None)
                        device.pop("declined", None)
                        device["control"] = access != "viewer"
                        device.pop("push", None)
                        device.pop("digest", None)
                        save("Phone permissions updated")
                        return jsonify(ok=True)
                abort(404)
            if action == "revoke":
                state["auth"] = {
                    k: v
                    for k, v in state["auth"].items()
                    if not (
                        v["kind"] in ("phone", "browser") and v["id"] == data.get("id")
                    )
                }
                state["links"] = {
                    key: v
                    for key, v in state.get("links", {}).items()
                    if v["device"] != data.get("id")
                }
                app.extensions["forget_phone"](str(data.get("id")))
                app.extensions["clips"].pop(str(data.get("id")), None)
                save("Phone access revoked")
            elif action == "prefs":
                widgets = data.get("widgets")
                if "widgets" in data and (
                    not isinstance(widgets, list)
                    or len(widgets) != 3
                    or not all(
                        isinstance(item, dict)
                        and set(item) == {"key", "size"}
                        and item["key"] in ("cpu", "ram", "disk")
                        and item["size"] in ("standard", "wide", "full", "hidden")
                        for item in widgets
                    )
                    or len({item["key"] for item in widgets}) != 3
                ):
                    abort(400, "Choose each dashboard widget once.")
                state["prefs"] = {
                    k: v
                    for k, v in data.items()
                    if k
                    in (
                        "light",
                        "minimal",
                        "advanced",
                        "wall",
                        "motion",
                        "wide",
                        "hide",
                    )
                    and isinstance(v, (bool, str))
                }
                if widgets is not None:
                    state["prefs"]["widgets"] = widgets
                    state["prefs"].pop("wide", None)
                save()
            elif action == "apps":
                apps = data.get("apps")
                if not isinstance(apps, list) or len(apps) > 100:
                    abort(400)
                for a in apps:
                    try:
                        url = urlsplit(a["url"])
                        good = (
                            1 <= len(a["name"].strip())
                            and len(a["name"]) <= 48
                            and url.scheme in ("http", "https")
                            and url.hostname
                        )
                    except (AttributeError, KeyError, TypeError, ValueError):
                        good = False
                    if not good:
                        abort(400, "Use a valid http or https URL.")
                state["apps"] = apps
                save("App shortcuts updated")
            else:
                abort(404)
            return jsonify(ok=True)

    @app.get("/api/v1/<action>")
    def read(action):
        with guard:
            role = identity()
        # Host tools, Docker and folders can be slow. Nobody else should wait for them.
        result = None
        if role and action == "metrics":
            result = metrics(library.root, include_gpu=False)
            result.update(dashboard_gpu.read())
        with guard:
            role = identity()
            if role and result:
                result.update(
                    control=role == "owner"
                    or state["auth"][token()].get("control", False),
                    role=state["auth"][token()].get(
                        "role",
                        "trusted"
                        if role == "phone" and state["auth"][token()].get("control")
                        else "viewer"
                        if role == "phone"
                        else role,
                    ),
                    backup=backup_status(base),
                    server_id=state["server_id"],
                )
                if role == "phone":
                    result["away"] = outside.address()
                    device = state["auth"][token()]
                    clip = app.extensions["clips"].get(device["id"])
                    result.update(
                        own=bool(device.get("own")),
                        family=bool(device.get("own") or device.get("family")),
                        gallery=True,
                        asked=time.time() - device.get("asked", 0) < 600,
                        text=bool(clip and clip[1] > time.time()),
                        tools=tools() if device.get("own") else [],
                    )
                # Coverage contains private project names. Only the owner panel needs it.
                result["backup"].pop("coverage", None)
                if result["role"] in ("owner", "trusted", "operator") and app.extensions["engine"].enabled:
                    snapshot = app.extensions.get("app_health")
                    if not snapshot or not 0 <= time.time() - snapshot["at"] <= 180:
                        result["services"].append(dict(name="App health", status="Awaiting check"))
                    elif not snapshot["online"]:
                        result["services"].append(dict(name="Docker", status="Unavailable"))
                    else:
                        result["services"].extend(
                            dict(name=name, status="Needs attention") for name in snapshot["issues"]
                        )
                if result["role"] in ("owner", "trusted"):
                    pilot = app.extensions["autonomy"]
                    result["attention"] = dict(
                        alerts=sum(not i["ack"] for i in state["incidents"].values()),
                        pending=len(autonomy.waiting(pilot.q, pilot.updater)),
                        paused=bool(pilot.q.state.get("paused")),
                    )
                try:
                    library.check()
                except (HTTPException, OSError):
                    result["services"][1]["status"] = "Unavailable"
                return jsonify(result)
            if action == "home" and role in ("viewer", "operator"):
                return jsonify(
                    name=state["auth"][token()].get("name")
                    or state["members"][state["auth"][token()]["member"]]["name"],
                    role=role,
                    browser=state["auth"][token()]["kind"] == "browser",
                    prefs={},
                    apps=[],
                )
            if role != "owner":
                abort(401)
            if action == "home":
                phones = [
                    dict(
                        name=v["name"],
                        id=v["id"],
                        browser=v["kind"] == "browser",
                        control=v.get("control", False),
                        role="own"
                        if v.get("own")
                        else "family"
                        if v.get("family")
                        else v.get("role", "trusted" if v.get("control") else "viewer"),
                    )
                    for v in state["auth"].values()
                    if v["kind"] in ("phone", "browser") and v["until"] > time.time()
                ]
                return jsonify(
                    **{
                        k: state[k]
                        for k in ("name", "events", "prefs", "apps", "shares")
                    },
                    members=[
                        dict(name=v["name"], role=v["role"])
                        for v in state["members"].values()
                    ],
                    phones=phones,
                    privateUrl=app.config["PRIVATE_URL"],
                    recent=library.recent(),
                )
        if action == "protection":
            return jsonify(coverage(library))
        if action == "phone-checks":
            settings = private.settings()
            origin = app.config["PRIVATE_URL"] or app.config.get("PROBE_URL") or ""
            saved = settings["url"]
            if not origin and settings["on"] and saved.startswith("https://") and away.NAME.fullmatch(saved[8:]):
                origin = saved
            return jsonify(
                **phone_checks.read(app.config["LOCAL_PORT"], origin, request.args.get("start") == "1"),
                private_enabled=bool(origin or settings["on"]),
                wifi=home_wifi.status(),
            )
        if action == "readiness":
            try:
                library.check()
                host = metrics(library.root, include_gpu=False)
                available = True
            except (OSError, HTTPException):
                # Keep recovery guidance available without substituting host disk figures.
                available = False
                host = metrics(base, include_gpu=False)
            protection = coverage(library)
            update = app.extensions["autonomy"].updater.view()
            engine = app.extensions["engine"]
            docker_online = engine.overview(False)["online"]
            return jsonify(
                protection=protection,
                network=app.config["NETWORK"],
                update={key: update[key] for key in (
                    "version", "policy", "checked", "error", "available", "blocked",
                    "stage", "support", "last", "waiting"
                )},
                host=host["host"],
                checked=int(time.time()),
                system=host["system"],
                arch=platform.machine(),
                cores=host["cores"],
                ram=host["total"],
                free=host["free"] if available else None,
                disk=host["disk"] if available else None,
                **dashboard_gpu.read(),
                temperature=host["temp"],
                media=all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")),
                docker=docker_online,
                docker_status=engine.setup_status(docker_online),
                origin=app.config["PRIVATE_URL"],
            )
        if action == "duplicates":
            library.check()
            return jsonify(
                groups=duplicate_groups(library), backup=backup_status(base)
            )
        if action == "drives":
            drives = library.drives()
            if os.name == "nt":
                drives["health"] = app.extensions["compute"].disk_report
            return jsonify(drives)
        if action == "files":
            history = request.args.get("view") in ("trash", "versions")
            with guard if history else contextlib.nullcontext():
                return jsonify(library.listing(request.args))
        if action == "download":
            p = library.path(request.args["path"])
            if not p.is_file():
                abort(404)
            return send_file(p, as_attachment=True)
        abort(404)

    return app


def main():
    from waitress import serve

    # Exit normally on a service stop so it is not recorded as a crash.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    service = create_app()
    port = service.config["LOCAL_PORT"] = int(os.getenv("PORT", "8787"))
    if service.test_client().get("/api/v1/status").json["setup"]:
        print("Owner setup code:", service.config["SETUP_CODE"], flush=True)
    serve(
        service,
        host="127.0.0.1",
        port=port,
        max_request_body_size=1024**3,
    )
