"""Authenticated compute and byte-range media endpoints."""

import atexit
import shutil
import threading
import time

from flask import abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from harbor import autonomy, health, laptop, playback, quiet, session, watchdog
from harbor import incidents as incident_plan
from harbor.scheduler import Scheduler, settings
from harbor.workers import register_workers


def register_compute(app, base, guard, state, identity, library, metrics):
    q = app.extensions["compute"] = Scheduler(base, library)
    engine = app.extensions["engine"]

    def owner():
        with guard:
            if identity() != "owner":
                abort(401)

    register_workers(app, q, owner)
    def incidents():
        with guard:
            return set(state.get("incidents", {}))

    autonomy.register_autonomy(app, q, base, engine, library, owner, incidents)

    @app.get("/api/v1/compute")
    def compute_overview():
        owner()
        with guard:
            incidents = set(state.get("incidents", {}))
        result = health.overview(q, base, app.config["NETWORK"], incidents)
        result["pilot"] = quiet.summary(q, incidents, time.time())
        if app.config.get("WATCHDOG"):
            result["care"]["watchdog"] = True
            result["events"] = sorted(
                watchdog.history(base) + result["events"],
                key=lambda e: e["at"],
                reverse=True,
            )[:40]
        result["tools"] = bool(shutil.which("ffprobe") and shutil.which("ffmpeg"))
        if request.args.get("services"):
            result["services"] = [
                dict(id=c["id"], name=c["name"], status=c["status"])
                for p in engine.overview(False)["projects"]
                for c in p["containers"]
            ]
        return jsonify(result)

    @app.post("/api/v1/compute")
    def action():
        owner()
        d = request.get_json()
        if not isinstance(d, dict):
            abort(400)
        op = d.get("op")
        if op == "plan":
            rel = d.get("path")
            if not isinstance(rel, str):
                abort(400)
            path = library.path(rel)
            if not path.is_file():
                abort(404)
            stamp = playback.signature(path)
            info = playback.probe(path)
            recipe = playback.plan(info, d.get("client"))
            if recipe["mode"] == "direct":
                return jsonify(recipe=recipe, source=info)
            if not shutil.which("ffmpeg"):
                abort(503, "Install FFmpeg on the server to adapt video.")
            key = playback.key(rel, stamp, recipe)
            reserve = (
                stamp[0]
                if recipe["mode"] == "remux"
                else int(info["duration"] * (recipe["kbps"] + 96) * 125)
            )
            job = q.enqueue(
                recipe["mode"],
                path=rel,
                stamp=stamp,
                recipe=recipe,
                key=key,
                reserve=reserve,
                duration=info["duration"],
            )
            return jsonify(
                recipe=recipe, source=info, id=job["id"], status=job["state"]
            )
        if op == "heartbeat":
            q.playing = time.time() + 15
            if d.get("stall") is True:
                with q.lock:
                    quiet.bump(q.state, time.time(), stalls=1)
                    q.save()
        elif op == "index":
            q.enqueue("index")
        elif op == "search":
            if not isinstance(d.get("q"), str):
                abort(400)
            return jsonify(results=q.search(d["q"]))
        elif op == "reset-learning":
            if d.get("confirm") is not True:
                abort(400)
            with q.lock:
                autonomy.forget(q)
        elif op == "routines":
            if any(type(d.get(k)) is not bool for k in ("index", "energy")):
                abort(400)
            with q.lock:
                autonomy.switch(q, "index", d["index"])
                autonomy.switch(q, "energy", d["energy"])
        elif op in ("predictive", "storage", "care"):
            key = "cleanup" if op == "storage" else op
            autonomy.switch(q, key, d.get("enabled"))
        elif op == "settings":
            with q.lock:
                q.state["prefs"] = settings(d.get("prefs"))
                q.demand = None
                if q.state["prefs"]["focus"]:
                    incident_plan.cancel(q, time.time())
                q.plan_at = q.idle_at = q.window_end = None
                q.save("Compute preferences updated")
            if q.state["prefs"]["focus"]:
                app.extensions["autonomy"].updater.withdraw()
        elif op == "recovery":
            target = d.get("id")
            if not isinstance(target, str) or type(d.get("enabled")) != bool:
                abort(400)
            if not engine.lock.acquire(blocking=False):
                abort(409, "Docker busy. Try again.")
            try:
                if d["enabled"]:
                    item = engine.resolve(target, False)
                    if item["state"] != "running":
                        abort(409, "Start the service before enabling recovery.")
                with q.lock:
                    if d["enabled"] and target in q.state["rules"]:
                        return jsonify(ok=True)
                    if d["enabled"]:
                        q.state["rules"][target] = dict(
                            attempts=0, status="Monitoring", name=item["name"]
                        )
                    else:
                        q.state["rules"].pop(target, None)
                        incident_plan.cancel(q, time.time(), target)
                    q.save("Recovery preferences updated")
            finally:
                engine.lock.release()
        else:
            q.control(d.get("id"), op)
        return jsonify(ok=True)

    @app.get("/api/v1/play")
    def play():
        owner()
        if request.args.get("id"):
            with q.lock:
                j = q.job(request.args["id"])
                if j["kind"] == "index" or j["state"] != "Ready":
                    abort(409)
                original = library.path(j["path"])
                if not original.is_file() or playback.signature(original) != j["stamp"]:
                    abort(410)
                path = q.output(j)
                now = time.time()
                q.playing = now + 15
                if now - j.get("played", 0) >= 300:
                    j["played"] = int(now)
                    q.save()
                mime = "video/mp4"
        else:
            path = library.path(request.args["path"])
            mime = playback.TYPES.get(path.suffix.lower())
        if not mime or not path.is_file():
            abort(404)
        q.playing = time.time() + 15
        return send_file(path, mimetype=mime, conditional=True)

    def loop():
        due = 0
        calm = True
        while True:
            try:
                if state["name"]:
                    now = int(time.time())
                    calm = q.calm(now)
                    if now >= due or not calm and now >= due - 10:
                        due = now + (15 if calm else 5)
                        sample_host(q, library, metrics, now)
                    q.tick(now)
                # Only this loop publishes progress. An idle first run can still advance.
                app.config["MONITOR_TICK"] += 1
            except Exception:
                app.logger.exception("Local scheduler check failed")
            time.sleep(2 if calm else 0.5)

    if app.config["MONITOR"]:
        q.hardware = laptop.Hardware()
        session.begin(q, base)
        atexit.register(q.stop_child)
        threading.Thread(target=loop, daemon=True).start()


def sample_host(q, library, metrics, now):
    try:
        library.check()
    except (OSError, HTTPException):
        q.observe(dict(at=now, offline=True), now)
        return
    try:
        readings = metrics(library.root)
    except OSError:
        q.observe(dict(at=now, unreadable=True), now)
        return
    q.sample(readings, now)
