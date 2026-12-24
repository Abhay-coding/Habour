"""Scoped read-only shares and resumable phone uploads."""

import base64
import hashlib
import io
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from flask import abort, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

from harbor.storage import linked, valid
from harbor.sync import sync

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

    previews = {}
    peers = {}

    def fingerprint(path):
        info = path.stat()
        return info.st_dev, info.st_ino

    try:
        configured = json.loads(os.getenv("HARBOR_SYNC_PEERS", "{}"))
    except ValueError:
        configured = {}
    for label, raw in (configured.items() if isinstance(configured, dict) else []):
        if not label.strip() or not isinstance(raw, str) or "\x00" in raw:
            continue
        path = Path(raw)
        # A disconnected optional peer must not prevent Harbor from starting.
        try:
            if path.is_absolute() and path.is_dir() and path.resolve() == path:
                peers[label] = path, fingerprint(path)
        except OSError:
            continue

    @app.route("/api/v1/sync", methods=["GET", "POST"])
    def folder_sync():
        with guard:
            if identity() != "owner":
                abort(403)
            if request.method == "GET":
                return jsonify(sorted(peers))
            check_sharing()
            library.check()
            if library.mount:
                abort(409, "Dashboard sync requires a backed-up internal Library.")
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            folder, label = data.get("folder"), data.get("peer")
            if not isinstance(folder, str) or not isinstance(label, str) or label not in peers:
                abort(400, "Choose an approved peer and a Library folder.")
            path, expected = peers[label]
            def check_peer():
                if path.resolve() != path or fingerprint(path) != expected:
                    abort(409, "Peer storage changed. Review the mount on the host.")

            check_peer()
            apply = "ticket" in data
            for key, entry in list(previews.items()):
                if entry[1] < time.time():
                    previews.pop(key)
            previous = previews.pop(token(), None)
            ticket = secrets.token_hex(16)
            reviewed = []

            def review(digest):
                proposal = (folder, label, digest)
                if apply and (not previous or previous[0] != data["ticket"]
                              or previous[1] < time.time() or previous[2] != proposal):
                    abort(409, "Preview expired or files changed. Review both folders again.")
                reviewed.append(proposal)

            try:
                actions = sync(library.base, folder, path, apply, library=library,
                               review=review, check_peer=check_peer)
            except ValueError as exc:
                abort(409, str(exc))
            if apply:
                save("Synced two folders")
                return jsonify(ok=True)
            previews[token()] = (ticket, time.time() + 120, reviewed[0])
            return jsonify(ticket=ticket, count=len(actions), actions=actions[:100])

    # Inbox transfers stay in memory and are never saved in the Library or backups.
    receivers, parcels = {}, {}
    clip_senders = {}
    cleanup = None

    def expire():
        nonlocal cleanup
        with guard:
            now = time.time()
            for key, (_, until) in list(clips.items()):
                if until <= now:
                    clips.pop(key)
                    clip_senders.pop(key, None)
            trusted_phones()
            cleanup = None
            if clips or parcels or receivers:
                schedule_cleanup()

    def schedule_cleanup():
        nonlocal cleanup
        if cleanup is None:
            cleanup = threading.Timer(30, expire)
            cleanup.daemon = True
            cleanup.start()

    def forget_phone(device):
        receivers.pop(device, None)
        for key, sender in list(clip_senders.items()):
            if device in (key, sender):
                clips.pop(key, None)
                clip_senders.pop(key, None)
        for key, parcel in list(parcels.items()):
            if device in (parcel["sender"], parcel["device"]):
                parcels.pop(key)

    app.extensions["forget_phone"] = forget_phone

    def trusted_phones():
        now = time.time()
        devices = {d["id"]: d for d in state["auth"].values()
                   if d["kind"] == "phone" and d["until"] > now and d.get("role") == "trusted"}
        for device, until in list(receivers.items()):
            if device not in devices or until <= now:
                receivers.pop(device)
        for key, parcel in list(parcels.items()):
            if parcel["until"] <= now or any(parcel[k] not in devices for k in ("sender", "device")):
                parcels.pop(key)
        return devices

    @app.route("/api/v1/transfers", methods=["GET", "POST"])
    def transfers():
        with guard:
            check_sharing()
            sender = phone()["id"]
            devices = trusted_phones()
            if sender not in devices:
                abort(403)
            if request.method == "GET":
                return jsonify([dict(id=k, name=devices[k].get("name", "Phone"))
                                for k in receivers if k != sender])
            if not request.content_length or request.content_length > 12 * 1024**2:
                abort(413)
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            schedule_cleanup()
            if data.get("receive") is True:
                receivers[sender] = time.time() + 300
                return jsonify(ok=True)
            if data.get("receive") is False:
                receivers.pop(sender, None)
                return jsonify(ok=True)
            device = data.get("device")
            if not isinstance(device, str) or device == sender or device not in receivers:
                abort(409, "Ask the other phone to allow transfers again.")
            if "text" in data:
                value = data["text"]
                if not isinstance(value, str) or not 1 <= len(value) <= 4096:
                    abort(400)
                clip_senders[device] = sender
                clips[device] = (value, time.time() + 120)
                return jsonify(ok=True)
            name = valid(str(data.get("name", "")))
            try:
                content = base64.b64decode(data.get("file"), validate=True)
            except (TypeError, ValueError):
                abort(400)
            if not 0 < len(content) <= 8 * 1024**2 or len(name) > 255:
                abort(413)
            if len(parcels) >= 32 or sum(len(p["data"]) for p in parcels.values()) + len(content) > 64 * 1024**2:
                abort(409, "Transfer inbox full. Try again later.")
            parcels[secrets.token_hex(16)] = dict(
                device=device, sender=sender, data=content, name=name, until=int(time.time()) + 600)
            return jsonify(ok=True)

    @app.post("/api/v1/clipboard")
    def clipboard():
        with guard:
            check_sharing()
            now = time.time()
            for key, (_, until) in list(clips.items()):
                if until <= now:
                    del clips[key]
                    clip_senders.pop(key, None)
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
                schedule_cleanup()
                clip_senders.pop(device, None)
                clips[device] = (value, now + 120)
                return jsonify(ok=True)
            device = phone()["id"]
            sender = clip_senders.pop(device, None)
            if sender and sender not in trusted_phones():
                clips.pop(device, None)
            value, _ = clips.pop(device, ("", 0))
            return jsonify(text=value)

    @app.get("/api/v1/links")
    def links():
        with guard:
            role = identity()
            receiver = "" if role == "owner" else phone()["id"]
            trusted_phones()
            incoming = [dict(id=k, name=v["name"], device=receiver, until=v["until"])
                        for k, v in parcels.items() if v["device"] == receiver]
            return jsonify(incoming +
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
            check_sharing()
            trusted_phones()
            parcel = parcels.get(key)
            if parcel and parcel["device"] == recipient["id"]:
                return send_file(io.BytesIO(parcel["data"]), download_name=parcel["name"],
                                 as_attachment=True, conditional=False, max_age=0)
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
