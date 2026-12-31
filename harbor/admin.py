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

from harbor import (
    autonomy,
    causes,
    chains,
    health,
    maintenance,
    network,
    protect,
    quiet,
    orchestration,
    repairs,
    resources,
    trends,
)
from harbor import incidents as incident_plan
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
    elif incident == "weekly":
        payload.pop("categoryId")
        payload["body"] = "Your weekly server summary is ready."
    elif autonomy.critical(incident):
        payload["body"] = "A server problem needs attention soon."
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
        if owner:
            result["docker_status"] = engine.setup_status(result["online"])
        queue = app.extensions["compute"]
        result["compute"] = queue.view(False)
        pilot = app.extensions["autonomy"]
        result["autonomy"] = autonomy.overview(
            queue, base, engine, pilot.updater, brief=True
        )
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
                result["weeklyEnabled"] = phone.get("weekly", False)
                result["criticalEnabled"] = phone.get("critical", False)
                if result["weeklyEnabled"]:
                    result["weekly"] = trends.report(trends.daily(queue), time.time(), 7)
                if not limited():
                    rows = trends.daily(queue)
                    result["summaries"] = [
                        trends.report(rows, time.time(), days) for days in (1, 7, 30)
                    ]
                if result["digestEnabled"]:
                    result["digest"] = quiet.summary(
                        queue, state["incidents"], time.time()
                    )
            if limited():
                result["power"] = False
                result.pop("autonomy")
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
                "weekly",
                "critical",
            ):
                abort(403, "This role cannot perform that action.")
            if op in ("digest", "weekly", "critical") and identity() == "phone":
                require(type(d.get("enabled")) is bool)
                phone = state["auth"][token()]
                phone[op] = d["enabled"]
                if op == "weekly":
                    # The first summary arrives after a full week, not right away.
                    phone["weeklyWeek"] = quiet.week(time.time())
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
                require(isinstance(d.get("incident"), str))
                issue = state["incidents"].get(d["incident"])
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
                "autonomy",
            ):
                abort(403)
            if op == "review":
                return jsonify(engine.review(d))
            if op not in ("logs", "export"):
                user, until = tickets.pop(d.get("ticket"), (None, 0))
                if user != token() or until < time.time():
                    abort(409, "Confirmation expired. Refresh the app list.")
            if op == "autonomy":
                if not owner and d.get("action") not in autonomy.PHONE:
                    abort(403, "Change this on the server dashboard.")
                autonomy.change(
                    app.extensions["compute"], app.extensions["autonomy"], d
                )
                return jsonify(ok=True)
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
                        if enabled:
                            incident_plan.cancel(queue, time.time())
                        queue.pool.expire(time.time())
                        queue.save(
                            "Background jobs paused"
                            if enabled
                            else "Background jobs resumed"
                        )
                    if enabled:
                        app.extensions["autonomy"].updater.withdraw()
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
            if op != "logs" and app.extensions["compute"].restarting > time.time():
                abort(409, "Harbor is restarting for an update. Try again shortly.")
            with guard:
                authorize()
                if limited() and op == "logs":
                    abort(403)
            if op in ("install", "update", "restore", "uninstall"):
                protect.before(base, f"Before {op} · {d.get('name')}"[:80], time.time())
            result = engine.perform(d, owner)
            if op in ("start", "stop", "restart", "restore", "unpause"):
                queue = app.extensions["compute"]
                with queue.lock:
                    quiet.bump(queue.state, time.time(), manual=1)
                    repairs.invalidate_refresh(queue, d.get("id"))
                    known = queue.state["rules"].get(d.get("id"), {}).get("report")
                    if known and not known.get("resolved"):
                        known["owner"] = True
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
        pilot = app.extensions["autonomy"]
        live = app.config["MONITOR"] and bool(state["name"])
        now = time.time()
        with queue.lock:
            paused = bool(queue.state.get("paused"))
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
        if paused:
            window["ready"] = False
        if live:
            queue.beat()
            try:
                pilot.before(now, window["ready"], problems)
            except Exception as error:
                # Automation must never silence the alerts below.
                app.logger.warning("Automation check failed: %s", type(error).__name__)
            if queue.drilling or queue.updates_first(now):
                window["ready"] = False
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
                with queue.lock:
                    # Automation may have been paused since this check began.
                    if queue.state.get("paused"):
                        window["ready"] = False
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
            # Reuse the monitor's Docker pass. Dashboard refreshes never poll Docker.
            if engine.enabled:
                app.extensions["app_health"] = {
                    "at": now,
                    "online": inventory["online"],
                    "issues": [
                        project["name"] for project in inventory["projects"]
                        if project["status"] == "Needs attention"
                    ],
                }
            queue = app.extensions["compute"]
            needs = causes.dependencies(engine, inventory)
            found = queue.causes = causes.trace(
                inventory,
                needs,
                queue.metrics,
                queue.care.issues,
                queue.state["prefs"],
                network="network" in problems,
                failures=queue.state.get("failures", []),
                history=queue.history(),
                reports={
                    target: rule["report"]["diagnosis"]
                    for target, rule in queue.state["rules"].items()
                    if (rule.get("report") or {}).get("diagnosis")
                    and not rule["report"].get("resolved")
                },
            )
            grouped, covered, main = causes.problems(found)
            with queue.lock:
                if paused or not inventory["online"]:
                    queue.state.get("recoveryWindow", {}).pop("clear", None)
                elif not queue.state["rules"]:
                    queue.state.pop("recoveryWindow", None)
            if queue.state["rules"] and (paused or not inventory["online"]):
                held = "Automation is paused" if paused else "Waiting for Docker"
                with queue.lock:
                    if any(
                        rule.get("status") != held
                        for rule in queue.state["rules"].values()
                    ):
                        for rule in queue.state["rules"].values():
                            interrupt(rule)
                            rule.get("pressureCheck", {}).pop("first", None)
                            rule["status"] = held
                        queue.save()
            elif queue.state["rules"]:
                # The engine lock serializes rule edits. Don't block job controls during Docker calls.
                rules = copy.deepcopy(queue.state["rules"])

                def checkpoint(event=None, *, final=False):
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
                            repairs.follow(queue, target, rule, now)
                        queue.state["rules"] = copy.deepcopy(rules)
                        if final:
                            orchestration.check(queue, now)
                        queue.save(event)

                groups = chains.groups(inventory, needs)
                with queue.lock:
                    ranks = orchestration.priority(queue.state, groups, now)
                    orchestration.begin(queue.state, inventory, ranks, now)
                lessons = repairs.lessons(queue, now, rules)
                recover(
                    engine,
                    library,
                    rules,
                    inventory,
                    checkpoint,
                    holds={
                        **(resources.priority_holds(queue, now) if live else {}),
                        **causes.pressure_holds(
                            rules, found, inventory, queue.metrics,
                            queue.state["prefs"], queue.care.issues, now,
                        ),
                    },
                    advise=lambda name, text: repairs.advice(
                        queue, name, text, now, lessons
                    ),
                    observe=queue.state.get("observe", 300),
                    adaptive=not queue.state.get("learningPaused"),
                    learned_since=queue.state.get("learning", {}).get("reset", 0),
                    reserve=lambda target, at: repairs.reserve_restart(queue, target, at),
                    roots=groups,
                    ranks=ranks,
                )
                quiet_keys = chains.update(rules, inventory, found, groups, now)
                if not queue.state.get("paused"):
                    for key in quiet_keys:
                        grouped.pop(key, None)
                checkpoint(final=True)
            # A single incident key survives cooldown, verification and Docker outages.
            rules = queue.state["rules"]
            for target, rule in rules.items():
                if rule.get("alert") and rule.get("name") not in covered:
                    problems["recovery-" + target] = (
                        rule.get("name", target) + " · " + rule["alert"]
                    )
        finally:
            engine.lock.release()
        if live:
            try:
                pilot.after(inventory, now, window["ready"], needs=needs)
            except Exception as error:
                app.logger.warning("Automation check failed: %s", type(error).__name__)
        if engine.enabled and not inventory["online"]:
            problems["docker"] = "Docker unavailable"
        for p in inventory["projects"]:
            if p["status"] == "Needs attention":
                failing = [
                    c
                    for c in p["containers"]
                    if c.get("state") != "running" or "unhealthy" in c.get("status", "")
                ]
                if failing and all(c["name"] in covered | main for c in failing):
                    continue  # One alert names the shared cause instead.
                if (
                    paused
                    or not failing
                    or any(c["id"] not in rules for c in failing)
                ):
                    problems["app-" + p["name"]] = p["name"] + " needs attention"
        problems.update(grouped)
        with guard:
            current = state["incidents"]
            if {key: item["text"] for key, item in current.items()} != problems:
                # A problem that flickers within an hour is still the same problem.
                recent = {
                    key: item
                    for key, item in state.get("recentIncidents", {}).items()
                    if 0 <= now - item["at"] < 3600
                }
                for key in current.keys() - problems.keys():
                    item = current[key]
                    recent[key] = dict(at=now, ack=item["ack"], sent=item["sent"])
                fresh, raised = {}, 0
                for key, value in problems.items():
                    known = current.get(key) or recent.pop(key, {})
                    if not known:
                        raised += 1
                    fresh[key] = dict(
                        ack=known.get("ack", False),
                        sent=known.get("sent", []),
                        text=value,
                    )
                state.update(incidents=fresh, recentIncidents=recent)
                if raised:
                    with queue.lock:
                        quiet.bump(queue.state, now, alerts=raised)
                save("Server alerts updated")
            issues = list(state["incidents"].items())
        for k, phone in phones:
            for key, issue in issues + [("weekly", None), ("digest", None)]:
                with guard:
                    if (
                        state["auth"].get(k) is not phone
                        or not phone.get("control")
                        or not phone.get("push")
                        or phone["until"] <= time.time()
                    ):
                        break
                    if quiet.muted(phone, now) and not (
                        phone.get("critical") and autonomy.critical(key)
                    ):
                        continue
                    if issue is None:
                        if not (quiet.weekly_due if key == "weekly" else quiet.due)(
                            phone, now
                        ):
                            continue
                    elif (
                        issue["ack"]
                        or phone["id"] in issue["sent"]
                        or (
                            (phone.get("digest") or phone.get("weekly"))
                            and autonomy.soft(key)
                        )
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
                            # One summary a day: Monday's weekly one replaces the daily.
                            phone["digestDay"] = quiet.day(now)
                            if key == "weekly":
                                phone["weeklyWeek"] = quiet.week(now)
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
            state_of = app.extensions["compute"].state
            # After bulk changes, deleted files may still be needed.
            if state_of.get("paused") or state_of.get("guard"):
                return 0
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
