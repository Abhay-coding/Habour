import copy
import json
import re
import secrets
import subprocess
import threading
import time
from urllib.request import Request, urlopen

import psutil
from flask import abort, jsonify, request
from werkzeug.security import check_password_hash

from harbor import health, maintenance, network, quiet
from harbor.backup import schedule_status
from harbor.backup import status as backup_status
from harbor.catalog import require
from harbor.engine import Engine, write
from harbor.recovery import interrupt, recover


def power_action(op):
    subprocess.run(["systemctl", "--no-block", op], check=True, timeout=10)


def push(destination, incident):
    payload = dict(
        to=destination["push"],
        title="Harbor",
        body="A server needs attention.",
        categoryId="incident",
        data=dict(profile=destination["profile"], incident=incident),
    )
    if incident == "digest":
        payload.pop("categoryId")
        payload["body"] = "Your daily server summary is ready."
    req = Request(
        "https://exp.host/--/api/v2/push/send",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=8) as response:
        return json.load(response)["data"]["status"] == "ok"


def register(app, base, state, guard, identity, token, save, library):
    engine = app.extensions["engine"] = Engine(base)
    tickets = {}
    bad = []
    host = state.setdefault("server_id", secrets.token_hex(16))
    state.setdefault("incidents", {})

    def authorize():
        role = identity()
        if not role:
            abort(401)
        if role != "owner" and not state["auth"][token()].get("control"):
            abort(403, "Enable phone controls on the server.")
        return role == "owner"

    def limited():
        return (
            identity() == "operator" or state["auth"][token()].get("role") == "operator"
        )

    def verify(password):
        bad[:] = [t for t in bad if time.time() - t < 60]
        if len(bad) >= 6:
            abort(429)
        if (
            not isinstance(password, str)
            or len(password) > 512
            or not check_password_hash(state["password"], password)
        ):
            bad.append(time.time())
            abort(403, "Check the owner password.")

    @app.get("/api/v1/manage")
    def overview():
        with guard:
            owner = authorize()
        result = engine.overview(owner)
        queue = app.extensions["compute"]
        result["compute"] = queue.view(False)
        if not owner:
            with guard:
                incidents = set(state["incidents"])
            score = health.overview(queue, base, app.config["NETWORK"], incidents)[
                "health"
            ]
            result["health"] = {k: score[k] for k in ("score", "status")}
        with guard:
            authorize()
            if identity() == "phone":
                phone = state["auth"][token()]
                result["digestEnabled"] = phone.get("digest", False)
                if result["digestEnabled"]:
                    result["digest"] = quiet.summary(
                        queue, state["incidents"], time.time()
                    )
            if limited():
                result["power"] = False
            now = time.time()
            for key in list(tickets):
                if tickets[key][1] < now:
                    tickets.pop(key)
            ticket = secrets.token_hex(20)
            tickets[ticket] = (token(), now + 90)
            return jsonify(
                **result,
                host=host,
                ticket=ticket,
                incidents=state["incidents"],
                sharingPaused=state.get("sharingPaused", False),
                focus=app.extensions["compute"].state["prefs"]["focus"],
            )

    @app.post("/api/v1/manage")
    def manage():
        d = request.get_json()
        require(isinstance(d, dict) and isinstance(d.get("op"), str))
        op = d["op"]
        with guard:
            owner = authorize()
            if d.get("host") != host:
                abort(409, "Server identity changed.")
            if limited() and op not in (
                "start",
                "stop",
                "restart",
                "pause",
                "unpause",
                "ack",
                "job",
                "alerts",
                "digest",
            ):
                abort(403, "This role cannot perform that action.")
            if op == "digest" and identity() == "phone":
                require(type(d.get("enabled")) is bool)
                state["auth"][token()]["digest"] = d["enabled"]
                save()
                return jsonify(ok=True)
            if op == "alerts" and identity() == "phone":
                phone = state["auth"][token()]
                if d.get("push"):
                    require(
                        re.fullmatch(
                            r"(?:Exponent|Expo)PushToken\[[A-Za-z0-9_-]{1,200}\]",
                            d["push"],
                        )
                    )
                    require(re.fullmatch(r"server\d+", d.get("profile", "")))
                    phone.update(
                        push=d["push"],
                        profile=d["profile"],
                        quiet=d.get("quiet") is True,
                    )
                else:
                    phone.pop("push", None)
                save()
                return jsonify(ok=True)
            if op == "ack":
                issue = state["incidents"].get(d.get("incident"))
                if issue and not issue["ack"]:
                    issue["ack"] = True
                    if d.get("unnecessary") is True:
                        queue = app.extensions["compute"]
                        with queue.lock:
                            quiet.bump(queue.state, time.time(), unnecessary=1)
                            queue.save()
                save("Alert acknowledged")
                return jsonify(ok=True)
            if not owner and op not in (
                "start",
                "stop",
                "restart",
                "pause",
                "unpause",
                "logs",
                "job",
                "reboot",
                "hold",
            ):
                abort(403)
            if op not in ("logs", "export"):
                user, until = tickets.pop(d.get("ticket"), (None, 0))
                if user != token() or until < time.time():
                    abort(409, "Confirmation expired. Refresh the app list.")
            if op == "hold":
                enabled = d.get("enabled")
                require(type(enabled) is bool)
                if d.get("scope") == "sharing":
                    state["sharingPaused"] = enabled
                    if enabled:
                        app.extensions["clips"].clear()
                    save(
                        "Harbor file sharing paused"
                        if enabled
                        else "Harbor file sharing resumed"
                    )
                elif d.get("scope") == "compute":
                    queue = app.extensions["compute"]
                    with queue.lock:
                        queue.state["prefs"]["focus"] = enabled
                        queue.pool.expire(time.time())
                        queue.save(
                            "Background jobs paused"
                            if enabled
                            else "Background jobs resumed"
                        )
                else:
                    abort(400)
                return jsonify(ok=True)
            if op == "job":
                if d.get("action") not in ("pause", "resume", "cancel", "prioritize"):
                    abort(400)
                queue = app.extensions["compute"]
                with queue.lock:
                    if not owner and not queue.job(d.get("id"))["approved"]:
                        abort(403)
                    queue.control(d.get("id"), d["action"])
                return jsonify(ok=True)
            if op in ("reboot", "poweroff", "terminal"):
                verify(d.get("password"))
            if op in ("reboot", "poweroff"):
                if not engine.power:
                    abort(403, "Host power controls are disabled.")
                save("Requested " + op)
                try:
                    power_action(op)
                except (OSError, subprocess.SubprocessError):
                    abort(503, "Power request was rejected by the host.")
                return jsonify(ok=True)
        if not engine.lock.acquire(blocking=False):
            abort(409, "Another Docker operation is in progress.")
        try:
            with guard:
                authorize()
                if limited() and op == "logs":
                    abort(403)
            result = engine.perform(d, owner)
            if op in ("start", "stop", "restart", "restore", "unpause"):
                queue = app.extensions["compute"]
                with queue.lock:
                    quiet.bump(queue.state, time.time(), manual=1)
                    queue.save()
            if op == "stop":
                queue = app.extensions["compute"]
                with queue.lock:
                    if queue.state["rules"].pop(d.get("id"), None):
                        queue.save("Recovery disabled for stopped service")
            if op not in ("logs", "export"):
                with guard:
                    save(
                        "Docker · "
                        + op
                        + " · "
                        + str(d.get("name") or d.get("id", "")[:12])[:40]
                    )
            return jsonify(result)
        finally:
            engine.lock.release()

    def monitor():
        with guard:
            phones = [
                (k, v)
                for k, v in state["auth"].items()
                if v.get("control") and v.get("push") and v["until"] > time.time()
            ]
        if engine.lock.locked():
            return
        problems = {}
        if app.config["MONITOR"] and state["name"]:
            network.check_external(app)
        if app.config["NETWORK"]["outage"]:
            problems["network"] = (
                "Private access interrupted · check the server connection"
            )
        report = backup_status(base)
        if report.get("recheck") == "Failed":
            problems["backup-recheck"] = "Backup restore check failed"
        protection = report["status"]
        if protection not in ("Not configured", "Verified"):
            problems["backup"] = protection
        queue = app.extensions["compute"]
        now = time.time()
        with queue.lock:
            row = quiet.bump(queue.state, now)
            overdue = protection == "Backup overdue"
            if not row.get("observed") or overdue and not row.get("overdue"):
                row.update(observed=True, overdue=overdue)
                queue.save()
        if app.config["MONITOR"] and state["name"]:
            try:
                maintenance.inspect(queue, now)
            except OSError:
                problems["cache"] = "Storage maintenance deferred"
        window = {"at": int(now)}
        problems.update(maintenance.alerts(queue, now, window))
        if app.config["MONITOR"] and state["name"] and window["ready"]:
            checking = schedule_status(base, now)["status"] == "Checking"
            with queue.lock:
                if not checking:
                    queue.refresh_if_idle(now)
                if any(
                    j.get("routine") and j["state"] in ("Queued", "Running")
                    for j in queue.jobs
                ):
                    window["ready"] = False
        if app.config["MONITOR"] and state["name"] and report.get("snapshot"):
            try:
                write(base / "backup-window.json", window)
            except OSError:
                problems["backup-window"] = "Could not schedule an idle backup check"
        with queue.lock:
            for key, message in queue.care.issues.items():
                if key not in ("power", "memory", "space"):
                    problems["care-" + key] = message
        try:
            if psutil.disk_usage(str(library.root)).percent >= 90:
                problems["disk"] = "Low disk space"
        except OSError:
            problems["care-storage"] = (
                "Library unavailable · reconnect the original drive"
            )
        if not engine.lock.acquire(blocking=False):
            return
        try:
            inventory = engine.overview(False)
            queue = app.extensions["compute"]
            if not inventory["online"] and queue.state["rules"]:
                with queue.lock:
                    if any(
                        rule.get("status") != "Waiting for Docker"
                        for rule in queue.state["rules"].values()
                    ):
                        for rule in queue.state["rules"].values():
                            interrupt(rule)
                            rule["status"] = "Waiting for Docker"
                        queue.save()
            elif queue.state["rules"]:
                # The engine lock serializes rule edits. Don't block job controls during Docker calls.
                rules = copy.deepcopy(queue.state["rules"])

                def checkpoint(event=None):
                    with queue.lock:
                        for target, rule in rules.items():
                            report = rule.get("report", {})
                            previous = queue.state["rules"][target].get("report", {})
                            if (
                                report.get("resolved")
                                and not previous.get("resolved")
                                and report["attempts"]
                            ):
                                quiet.bump(
                                    queue.state,
                                    now,
                                    recovered=1,
                                    seconds=max(
                                        0, report["resolved"] - report["started"]
                                    ),
                                )
                        queue.state["rules"] = copy.deepcopy(rules)
                        queue.save(event)

                recover(engine, library, rules, inventory, checkpoint)
                checkpoint()
            # A single incident key survives cooldown, verification and Docker outages.
            rules = queue.state["rules"]
            for target, rule in rules.items():
                if rule.get("alert"):
                    problems["recovery-" + target] = (
                        rule.get("name", target) + " · " + rule["alert"]
                    )
        finally:
            engine.lock.release()
        if engine.enabled and not inventory["online"]:
            problems["docker"] = "Docker unavailable"
        for p in inventory["projects"]:
            if p["status"] == "Needs attention":
                failing = [
                    c
                    for c in p["containers"]
                    if c.get("state") != "running" or "unhealthy" in c.get("status", "")
                ]
                if not failing or any(c["id"] not in rules for c in failing):
                    problems["app-" + p["name"]] = p["name"] + " needs attention"
        with guard:
            current = state["incidents"]
            if {key: item["text"] for key, item in current.items()} != problems:
                state["incidents"] = {
                    key: dict(current.get(key, dict(ack=False, sent=[])), text=value)
                    for key, value in problems.items()
                }
                save("Server alerts updated")
            issues = list(state["incidents"].items())
        for k, phone in phones:
            for key, issue in issues + [("digest", None)]:
                with guard:
                    if (
                        state["auth"].get(k) is not phone
                        or not phone.get("control")
                        or not phone.get("push")
                        or phone["until"] <= time.time()
                        or quiet.muted(phone, now)
                    ):
                        break
                    if issue is None:
                        if not quiet.due(phone, now):
                            continue
                    elif (
                        issue["ack"]
                        or phone["id"] in issue["sent"]
                        or (phone.get("digest") and key == "predicted-load")
                    ):
                        continue
                    destination = phone.copy()
                try:
                    accepted = push(destination, key)
                except (OSError, ValueError, KeyError, TypeError):
                    accepted = False
                with guard:
                    if state["auth"].get(k) is not phone:
                        break
                    if issue is None:
                        if accepted:
                            phone["digestDay"] = quiet.day(now)
                            phone.pop("digestRetry", None)
                        else:
                            phone["digestRetry"] = now + 900
                        save()
                    elif accepted:
                        issue["sent"].append(phone["id"])
                        save()

    app.extensions["monitor"] = monitor

    def cleanup():
        with guard:
            count = library.expire_trash()
            if count:
                save(f"Recycle bin · permanently deleted {count} expired item(s)")
            return count

    app.extensions["cleanup"] = cleanup

    def loop():
        while True:
            try:
                cleanup()
            except Exception:
                app.logger.warning("Recycle bin cleanup deferred. Check storage.")
            time.sleep(60)
            try:
                monitor()
            except Exception:
                app.logger.warning("Health monitor could not complete this check.")

    if app.config.get("MONITOR"):
        threading.Thread(target=loop, daemon=True).start()
