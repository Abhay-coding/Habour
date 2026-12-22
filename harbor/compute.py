"""Authenticated compute and byte-range media endpoints."""

import atexit
import shutil
import threading
import time

from flask import abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from harbor import health, laptop, playback, quiet, watchdog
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

    @app.get("/api/v1/compute")
    def compute_overview():
        owner()
        with guard:
            incidents = set(state.get("incidents", {}))
        result = health.overview(q, base, app.config["NETWORK"], incidents)
        result["pilot"] = quiet.summary(q,incidents,time.time())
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
                q.state["learning"] = {"reset": time.time()}
                q.plan_at = q.idle_at = q.window_end = None
                q.reserve_until = 0
                q.save("Usage predictions reset")
        elif op == "routines":
            if any(type(d.get(k)) is not bool for k in ("index", "energy")):
                abort(400)
            with q.lock:
                q.state["dailyIndex"] = d["index"]
                q.state["energy"] = d["energy"]
                if not d["index"]:
                    for job in q.jobs:
                        if job.get("routine") and job["state"] in (
                            "Running",
                            "Queued",
                            "Waiting",
                        ):
                            q.control(job["id"], "cancel")
                q.save("Maintenance routines updated")
        elif op == "predictive":
            if type(d.get("enabled")) is not bool:
                abort(400)
            with q.lock:
                q.state["predictive"] = d["enabled"]
                q.plan_at = q.idle_at = q.window_end = None
                if not d["enabled"]:
                    q.state.get("learning", {}).pop("pending", None)
                    q.reserve_until = 0
                q.cleanup_wait = None
                q.save(
                    "Predictive maintenance "
                    + ("enabled" if d["enabled"] else "disabled")
                )
        elif op == "storage":
            if type(d.get("enabled")) is not bool:
                abort(400)
            with q.lock:
                q.state["cleanCache"] = d["enabled"]
                q.save(
                    "Automatic cache cleanup enabled"
                    if d["enabled"]
                    else "Automatic cache cleanup disabled"
                )
        elif op == "care":
            if type(d.get("enabled")) is not bool:
                abort(400)
            with q.lock:
                q.state["care"] = d["enabled"]
                q.save(
                    "Automatic recovery enabled"
                    if d["enabled"]
                    else "Automatic recovery disabled"
                )
        elif op == "settings":
            with q.lock:
                q.state["prefs"] = settings(d.get("prefs"))
                q.plan_at = q.idle_at = q.window_end = None
                q.save("Compute preferences updated")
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
        while True:
            try:
                if state["name"]:
                    now = int(time.time())
                    if now >= due:
                        due = now + 5
                        sample_host(q, library, metrics, now)
                    q.tick(now)
            except Exception:
                app.logger.exception("Local scheduler check failed")
            time.sleep(0.5)

    if app.config["MONITOR"]:
        q.hardware = laptop.Hardware()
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
