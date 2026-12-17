"""Scoped read-only shares and resumable phone uploads."""

import base64
import hashlib
import os
import re
import secrets
import time

from flask import abort, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

from harbor.storage import linked, valid

CHUNK = 512 * 1024


def register_cloud(app, state, library, guard, identity, token, save, origin):
    def check_sharing():
        if state.get("sharingPaused"):
            abort(409, "File sharing is paused. Resume it in Shared files.")

    def phone():
        if identity() != "phone":
            abort(401)
        return state["auth"][token()]

    def active():
        now = time.time()
        grants = state.setdefault("links", {})
        for key, grant in list(grants.items()):
            if grant["until"] <= now:
                del grants[key]
        return grants

    clips = {}
    app.extensions["clips"] = clips

    @app.post("/api/v1/clipboard")
    def clipboard():
        with guard:
            check_sharing()
            now = time.time()
            for key, (_, until) in list(clips.items()):
                if until <= now:
                    del clips[key]
            if identity() == "owner":
                data = request.get_json()
                if not isinstance(data, dict):
                    abort(400)
                device = data.get("device")
                if not any(
                    d.get("kind") == "phone" and d["id"] == device and d["until"] > now
                    for d in state["auth"].values()
                ):
                    abort(404)
                value = data.get("text")
                if not isinstance(value, str) or not 1 <= len(value) <= 4096:
                    abort(400)
                clips[device] = (value, now + 120)
                return jsonify(ok=True)
            value, _ = clips.pop(phone()["id"], ("", 0))
            return jsonify(text=value)

    @app.get("/api/v1/links")
    def links():
        with guard:
            role = identity()
            receiver = "" if role == "owner" else phone()["id"]
            return jsonify(
                [
                    dict(
                        id=k,
                        name=v["path"].split("/")[-1],
                        until=v["until"],
                        device=v["device"],
                    )
                    for k, v in active().items()
                    if role == "owner" or v["device"] == receiver
                ]
            )

    @app.post("/api/v1/links")
    def share():
        origin = app.config["PRIVATE_URL"]
        with guard:
            if identity() != "owner":
                abort(401)
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            grants = active()
            if data.get("revoke"):
                grants.pop(str(data["revoke"]), None)
                save("File access withdrawn")
                return jsonify(ok=True)
            check_sharing()
            hours = data.get("hours")
            if type(hours) != int or not 1 <= hours <= 168 or len(grants) >= 100:
                abort(400, "Use 1–168 hours and at most 100 active shares.")
            if not isinstance(data.get("path"), str):
                abort(400)
            path = library.path(data["path"])
            if not path.is_file():
                abort(404)
            device = data.get("device", "")
            secret = secrets.token_urlsafe(32)
            password = data.get("password", "")
            if device:
                if not any(
                    d.get("kind") == "phone"
                    and d["id"] == device
                    and d["until"] > time.time()
                    for d in state["auth"].values()
                ):
                    abort(404)
            elif (
                not origin
                or not isinstance(password, str)
                or not 12 <= len(password) <= 512
            ):
                abort(400, "Configure HTTPS and use a password of 12–512 characters.")
            key = secrets.token_hex(12)
            info = path.stat()
            grants[key] = dict(
                path=data["path"],
                device=device,
                until=int(time.time()) + hours * 3600,
                stamp=[info.st_ino, info.st_mtime_ns, info.st_size],
                secret=hashlib.sha256(secret.encode()).hexdigest(),
                password="" if device else generate_password_hash(password),
            )
            save("Shared a read-only file")
            return jsonify(
                url="" if device else origin + "/#receive/" + key + "/" + secret
            )

    def download(item):
        check_sharing()
        path = library.path(item["path"])
        if not path.is_file():
            abort(410)
        info = path.stat()
        if [info.st_ino, info.st_mtime_ns, info.st_size] != item["stamp"]:
            abort(410, "File changed. Request a new share.")
        return send_file(path, as_attachment=True, conditional=False)

    @app.get("/api/v1/inbox/<key>")
    def receive(key):
        with guard:
            recipient = phone()
            item = active().get(key)
            if not item or item["device"] != recipient["id"]:
                abort(404)
            return download(item)

    @app.post("/api/v1/receive")
    def shared():
        with guard:
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            item = active().get(str(data.get("id")))
            if (
                not item
                or item["device"]
                or not secrets.compare_digest(
                    item["secret"],
                    hashlib.sha256(str(data.get("secret")).encode()).hexdigest(),
                )
            ):
                abort(410, "Link unavailable.")
            now = time.time()
            attempts = item["attempts"] = [
                t for t in item.get("attempts", []) if now - t < 60
            ]
            if len(attempts) >= 6:
                abort(429, "Try again in one minute.")
            password = data.get("password")
            if (
                not isinstance(password, str)
                or len(password) > 512
                or not check_password_hash(item["password"], password)
            ):
                attempts.append(now)
                abort(403, "Check the password.")
            return download(item)

    @app.post("/api/v1/camera")
    def camera():
        with guard:
            check_sharing()
            sender = phone()
            if (
                sender.get("role", "trusted" if sender.get("control") else "viewer")
                != "trusted"
            ):
                abort(403, "Select Trusted phone in Devices first.")
            if not request.content_length or request.content_length > CHUNK * 2:
                abort(413)
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            size = data.get("size")
            digest = data.get("md5")
            if (
                type(size) != int
                or not 0 < size <= 16 * 1024**3
                or not isinstance(digest, str)
                or not re.fullmatch("[a-f0-9]{32}", digest)
            ):
                abort(400)
            name = valid(str(data.get("name", "")))
            if not re.search(
                r"\.(jpe?g|png|gif|webp|heic|heif|mov|mp4|m4v|webm|3gp|dng|avif)$",
                name,
                re.I,
            ):
                abort(400, "Unsupported camera format.")
            root = "Camera"
            library.path(root).mkdir(exist_ok=True)
            album = root + "/" + sender["id"]
            folder = library.path(album)
            folder.mkdir(exist_ok=True)
            # Hash the content again before publishing. The client checksum is for
            # corruption detection only, never authorization.
            dest = library.path(album + "/" + digest + "-" + name[-48:])
            part = folder / (".harbor-upload-" + digest)
            if linked(part) or os.path.ismount(part):
                abort(403)

            def matches(path):
                with path.open("rb") as stream:
                    return hashlib.file_digest(stream, "md5").hexdigest() == digest

            if dest.exists():
                if dest.is_file() and dest.stat().st_size == size and matches(dest):
                    return jsonify(offset=size, complete=True)
                abort(409, "A conflicting version already exists.")
            offset = part.stat().st_size if part.exists() else 0
            if "chunk" in data:
                if data.get("offset") != offset:
                    abort(409, "Recheck upload progress.")
                try:
                    chunk = base64.b64decode(data["chunk"], validate=True)
                except (ValueError, TypeError):
                    abort(400)
                if not 0 < len(chunk) <= CHUNK or offset + len(chunk) > size:
                    abort(400)
                with part.open("ab") as stream:
                    stream.write(chunk)
                offset += len(chunk)
            if offset == size:
                if not matches(part):
                    part.unlink()
                    abort(422, "Checksum mismatch. Retry this upload.")
                library.check()
                part.rename(dest)
                save("Camera upload verified")
            return jsonify(offset=offset, complete=offset == size)
