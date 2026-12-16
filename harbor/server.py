"""Harbor. Single-process service with serialized state and storage mutations."""

import hashlib
import json
import os
import platform
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import segno
from flask import Flask, abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from harbor.admin import register
from harbor.compute import register_compute
from harbor.storage import Library


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def gpu_usage():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return None
    try:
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
        )
        return max(
            (int(x) for x in result.stdout.splitlines() if x.strip().isdigit()),
            default=None,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def metrics(root):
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
        gpu=gpu_usage(),
        ram=mem.percent,
        used=mem.total - mem.available,
        total=mem.total,
        cores=psutil.cpu_count(),
        disk=disk.percent,
        capacity=disk.total,
        taken=disk.used,
        uptime=int(time.time() - psutil.boot_time()),
        temp=temp,
        services=[
            dict(name="Harbor API", status="Online"),
            dict(name="Library", status="Online" if root.is_dir() else "Unavailable"),
        ],
    )


def create_app(directory=None):
    app = Flask(__name__)
    app.config["MONITOR"] = directory is None
    app.config["MAX_CONTENT_LENGTH"] = 1024**3
    base = Path(directory or os.getenv("HARBOR_HOME", ".harbor")).resolve()
    base.mkdir(exist_ok=True, parents=True, mode=0o700)
    db = base / "state.json"
    state = (
        json.loads(db.read_text("utf8"))
        if db.exists()
        else dict(name="", auth={}, events=[], prefs={}, apps=[], shares=[])
    )
    library = Library(base)
    guard = threading.RLock()
    setup = secrets.token_urlsafe(18)
    app.config["SETUP_CODE"] = setup
    pairing = {}
    failures = []
    origin = os.getenv("HARBOR_URL", "").rstrip("/")
    if origin and (not origin.startswith("https://") or urlsplit(origin).path):
        raise ValueError("HARBOR_URL must be an HTTPS origin")

    def save(event=None):
        if event:
            state["events"] = [
                dict(at=int(time.time()), text=event),
                *state["events"][:99],
            ]
        tmp = db.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf8")
        tmp.replace(db)

    def token():
        return digest(
            request.headers.get("Authorization", "").removeprefix("Bearer ")
            or request.cookies.get("harbor", "")
        )

    def identity():
        rec = state["auth"].get(token(), {})
        return rec.get("kind") if rec.get("until", 0) > time.time() else None

    register(app, base, state, guard, identity, token, save, library)
    register_compute(app, base, guard, state, identity, library, metrics)

    @app.before_request
    def protect():
        if request.host.split(":")[0] not in (
            "127.0.0.1",
            "localhost",
            urlsplit(origin).hostname,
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
        if os.getenv("HARBOR_DEBUG"):
            app.logger.warning("%s %s", request.method, request.path)

    @app.after_request
    def headers(response):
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
        return jsonify(
            error="Storage unavailable. Check free space, permissions and mounts."
        ), 503

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/v1/status")
    def status():
        with guard:
            return jsonify(setup=not state["name"], signed=identity() == "owner")

    @app.post("/api/v1/<action>")
    def change(action):
        with guard:
            data = request.get_json() if request.is_json else request.form
            if not isinstance(data, dict):
                abort(400)
            now = time.time()
            if action in ("setup", "login", "recover", "pair"):
                failures[:] = [t for t in failures if now - t < 60]
                if len(failures) >= 12:
                    abort(429, "Too many attempts. Try again in one minute.")
                failures.append(now)
                recovery = None
                key = secrets.token_urlsafe(32)
                if action == "pair":
                    code = data.get("code", "")
                    if pairing.pop(digest(code), 0) < now:
                        abort(401, "Pairing expired or already used.")
                    state["auth"][digest(key)] = dict(
                        kind="phone",
                        until=now + 90 * 86400,
                        name=str(data.get("name", "Phone"))[:48],
                        id=secrets.token_hex(8),
                    )
                    save("Phone paired")
                    failures.pop()
                    return jsonify(token=key)
                password = data.get("password", "")
                if not isinstance(password, str) or len(password) > 512:
                    abort(400)
                if action == "login":
                    if not state["name"] or not check_password_hash(
                        state["password"], password
                    ):
                        abort(401, "Incorrect password.")
                else:
                    expected = (
                        digest(setup)
                        if action == "setup" and not state["name"]
                        else (state.get("recovery") if action == "recover" else None)
                    )
                    if not expected or not secrets.compare_digest(
                        expected, digest(data.get("code", ""))
                    ):
                        abort(401, "Invalid setup or recovery code.")
                    name = state["name"] or data.get("name", "").strip()
                    if not 1 <= len(name) <= 48 or len(password) < 12:
                        abort(
                            400,
                            "Enter a name and a password of at least 12 characters.",
                        )
                    recovery = secrets.token_urlsafe(24)
                    state.update(
                        name=name,
                        password=generate_password_hash(password),
                        recovery=digest(recovery),
                        auth={},
                    )
                    pairing.clear()
                    if action == "recover":
                        queue = app.extensions["compute"]
                        with queue.lock:
                            queue.pool.invite = None
                            queue.pool.workers.clear()
                            queue.pool.stats.clear()
                            queue.pool.expire(now)
                            queue.save("Worker access reset during account recovery")
                failures.pop()
                state["auth"] = {
                    k: v for k, v in state["auth"].items() if v["until"] > now
                }
                state["auth"][digest(key)] = dict(kind="owner", until=now + 86400)
                save("Owner signed in")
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
            if action == "qr":
                if not origin:
                    abort(409, "Configure an HTTPS HARBOR_URL to pair a phone.")
                code = secrets.token_urlsafe(24)
                pairing.clear()
                pairing[digest(code)] = now + 120
                return jsonify(
                    image=segno.make(
                        json.dumps(dict(url=origin, code=code))
                    ).png_data_uri(scale=6)
                )
            if action == "permissions":
                for device in state["auth"].values():
                    if device["kind"] == "phone" and device["id"] == data.get("id"):
                        device["control"] = data.get("control") is True
                        device.pop("push", None)
                        save("Phone permissions updated")
                        return jsonify(ok=True)
                abort(404)
            if action == "revoke":
                state["auth"] = {
                    k: v
                    for k, v in state["auth"].items()
                    if not (v["kind"] == "phone" and v["id"] == data.get("id"))
                }
                save("Phone access revoked")
            elif action == "prefs":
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
                save()
            elif action == "apps":
                apps = data.get("apps")
                if not isinstance(apps, list) or len(apps) > 100:
                    abort(400)
                for a in apps:
                    if (
                        not a["name"].strip()
                        or len(a["name"]) > 48
                        or urlsplit(a["url"]).scheme not in ("http", "https")
                        or not urlsplit(a["url"]).hostname
                    ):
                        abort(400, "Use a valid http or https URL.")
                state["apps"] = apps
                save("App shortcuts updated")
            elif action == "file":
                event = library.change(data, request.files, state)
                save(event)
            else:
                abort(404)
            return jsonify(ok=True)

    @app.get("/api/v1/<action>")
    def read(action):
        with guard:
            role = identity()
            if role and action == "metrics":
                result = metrics(library.root)
                result.update(
                    control=role == "owner"
                    or state["auth"][token()].get("control", False),
                    server_id=state["server_id"],
                )
                try:
                    library.check()
                except (HTTPException, OSError):
                    result["services"][1]["status"] = "Unavailable"
                return jsonify(result)
            if role != "owner":
                abort(401)
            if action == "home":
                phones = [
                    dict(name=v["name"], id=v["id"], control=v.get("control", False))
                    for v in state["auth"].values()
                    if v["kind"] == "phone" and v["until"] > time.time()
                ]
                return jsonify(
                    **{
                        k: state[k]
                        for k in ("name", "events", "prefs", "apps", "shares")
                    },
                    phones=phones,
                    recent=library.recent(),
                )
            if action == "drives":
                return jsonify(library.drives())
            if action == "files":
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

    service = create_app()
    if service.test_client().get("/api/v1/status").json["setup"]:
        print("Owner setup code:", service.config["SETUP_CODE"], flush=True)
    serve(
        service,
        host="127.0.0.1",
        port=int(os.getenv("PORT", "8787")),
        max_request_body_size=1024**3,
    )
