"""What a paired phone can do beyond health: its photos, files, text and laptop tools.

Seeing and sending files needs the owner's "Yes, it's mine" for that phone.
Phones trusted before this existed do not get it until the owner says so.
"""

import base64
import hashlib
import io
import math
import os
import re
import secrets
import struct
import sys
import threading
import time
import wave

from flask import abort, jsonify, request, send_file

from harbor.storage import linked, valid

CHUNK = 512 * 1024
LARGEST = 16 * 1024**3
PHOTO = re.compile(
    r"[a-f0-9]{32}-[^/\\]{1,48}\.(jpe?g|png|gif|webp|heic|heif|mov|mp4|m4v|webm|3gp|dng|avif)", re.I
)
VIDEO = re.compile(r"\.(mov|mp4|m4v|webm|3gp)$", re.I)
INBOX = "From phones"
WAIT = 3600  # After a no, the same phone can ask again in an hour.


def tools():
    """Laptop actions this system supports."""
    return ["ring", "lock"] if sys.platform == "win32" else []


def tone():
    """Two short notes, made here so no sound file is needed."""
    rate, out = 22050, io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        for pitch, length in ((880, 0.22), (1175, 0.34), (0, 0.44)):
            count = int(rate * length)
            sound.writeframes(b"".join(
                struct.pack("<h", int(
                    26000 * math.sin(2 * math.pi * pitch * i / rate)
                    * min(1, i / 300, (count - i) / 300)
                ))
                for i in range(count)
            ))
    return out.getvalue()


def play():
    import winsound

    sound = tone()
    for _ in range(10):
        winsound.PlaySound(sound, winsound.SND_MEMORY)


def lock_screen():
    import ctypes

    if not ctypes.windll.user32.LockWorkStation():
        raise OSError("Windows refused to lock the screen")


def preview(path):
    """The small picture cameras store inside a JPEG, turned the right way, or None."""
    with path.open("rb") as stream:
        data = stream.read(256 * 1024)
    start = data.find(b"Exif\0\0")
    if data[:2] != b"\xff\xd8" or not 0 < start < 65536:
        return None
    tiff = data[start + 6 :]
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if not order:
        return None

    def tags(offset):
        count = struct.unpack_from(order + "H", tiff, offset)[0]
        found = {}
        for i in range(min(count, 200)):
            tag, kind = struct.unpack_from(order + "HH", tiff, offset + 2 + i * 12)
            found[tag] = struct.unpack_from(
                order + ("H" if kind == 3 else "I"), tiff, offset + 10 + i * 12
            )[0]
        return found, struct.unpack_from(order + "I", tiff, offset + 2 + count * 12)[0]

    try:
        main, following = tags(struct.unpack_from(order + "I", tiff, 4)[0])
        small, _ = tags(following) if following else ({}, 0)
    except struct.error:
        return None
    at, size = small.get(0x201, 0), small.get(0x202, 0)
    image = tiff[at : at + size]
    if not size or len(image) != size or image[:2] != b"\xff\xd8":
        return None
    turn = main.get(0x112, 1)
    if not 1 <= turn <= 8:
        turn = 1
    body = b"Exif\0\0MM\0*" + struct.pack(">IHHHIHHI", 8, 1, 0x112, 3, 1, turn, 0, 0)
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(body) + 2) + body + image[2:]


def md5(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "md5").hexdigest()


def described(data):
    """The size and checksum a phone announced for one file."""
    size, digest = data.get("size"), data.get("md5")
    if (
        type(size) != int
        or not 0 < size <= LARGEST
        or not isinstance(digest, str)
        or not re.fullmatch("[a-f0-9]{32}", digest)
    ):
        abort(400)
    return size, digest


def accept(library, folder, data, size, digest, place):
    """Add one piece of a file. Return the offset and, when whole, where it went.

    The checksum guards against damage only. It never decides who may send.
    """
    part = folder / (".harbor-upload-" + digest)
    if linked(part) or os.path.ismount(part):
        abort(403)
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
    if offset < size:
        return offset, None
    if offset > size or md5(part) != digest:
        part.unlink()
        abort(422, "Checksum mismatch. Retry this upload.")
    library.check()
    dest = place()
    part.rename(dest)
    return offset, dest


def register_companion(app, state, library, guard, identity, token, save):
    notes = {}
    app.extensions["phone_notes"] = notes
    app.extensions["laptop"] = dict(ring=play, lock=lock_screen)
    ringing = threading.Lock()

    def phone(own=False):
        if identity() != "phone":
            abort(401)
        device = state["auth"][token()]
        if own and not (device.get("role") == "trusted" and device.get("own")):
            abort(403, "Allow this on your laptop first.")
        return device

    def sharing():
        if state.get("sharingPaused"):
            abort(409, "File sharing is paused. Resume it in Shared files.")

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        return data

    # Photos this phone backed up

    def album():
        device = phone()
        if device.get("role") != "trusted":
            abort(403, "Allow photos on your laptop first.")
        sharing()
        return library.path("Camera/" + device["id"])

    @app.get("/api/v1/photos")
    def photos():
        with guard:
            folder = album()
        rows = []
        if folder.is_dir():
            for item in os.scandir(folder):
                if PHOTO.fullmatch(item.name) and item.is_file(follow_symlinks=False):
                    info = item.stat()
                    rows.append(dict(
                        name=item.name,
                        at=int(info.st_mtime),
                        size=info.st_size,
                        video=bool(VIDEO.search(item.name)),
                    ))
        rows.sort(key=lambda r: (-r["at"], r["name"]))
        start = request.args.get("from", 0, int)
        if start < 0:
            abort(400)
        return jsonify(
            total=len(rows), bytes=sum(r["size"] for r in rows), photos=rows[start : start + 60]
        )

    @app.get("/api/v1/photo/<name>")
    def photo(name):
        if not PHOTO.fullmatch(name):
            abort(404)
        with guard:
            path = library.path(album().relative_to(library.root).as_posix() + "/" + name)
        if not path.is_file():
            abort(404)
        small = preview(path) if "small" in request.args else None
        if small:
            return send_file(io.BytesIO(small), mimetype="image/jpeg")
        return send_file(path, conditional=False)

    # The owner's files, only for a phone the owner called their own

    @app.get("/api/v1/library")
    def browse():
        with guard:
            phone(own=True)
            sharing()
        rows = library.listing(
            {k: request.args.get(k, "")[:400] for k in ("path", "q")}
        )
        return jsonify(total=len(rows), rows=rows[:500])

    @app.get("/api/v1/library/file")
    def fetch():
        with guard:
            phone(own=True)
            sharing()
            path = library.path(request.args.get("path", ""))
        if not path.is_file():
            abort(404, "This file is no longer there.")
        return send_file(path, as_attachment=True, conditional=False)

    @app.post("/api/v1/send")
    def send():
        with guard:
            sharing()
            device = phone(own=True)
            data = body()
            size, digest = described(data)
            name = valid(str(data.get("name", "")))
            if len(name) > 120:
                abort(400, "This name is too long.")
            if size > library.free():
                abort(409, "Your laptop does not have enough free space.")
            folder = library.path(INBOX)
            folder.mkdir(exist_ok=True)
            stem, dot, ending = name.rpartition(".")
            if not stem:
                stem, dot, ending = name, "", ""

            def place():
                """Never replace a file. A second one gets a number."""
                for number in range(1, 1000):
                    label = name if number == 1 else f"{stem} ({number}){dot}{ending}"
                    path = library.path(INBOX + "/" + label)
                    if not path.exists():
                        return path
                abort(409, "Too many files with this name.")

            offset, dest = accept(library, folder, data, size, digest, place)
            if dest:
                save(f"{device['name']} sent a file")
            return jsonify(
                offset=offset, complete=bool(dest), path=INBOX + "/" + dest.name if dest else ""
            )

    # Questions and text for whoever sits at the laptop

    def waiting():
        """Phones that asked for more access, and text they sent."""
        now = time.time()
        for key, note in list(notes.items()):
            sender = next((d for d in state["auth"].values() if d.get("id") == note["device"]), {})
            if note["until"] <= now or not sender.get("own"):
                del notes[key]
        return dict(
            asks=[
                dict(id=d["id"], name=d["name"])
                for d in state["auth"].values()
                if d.get("kind") == "phone" and d["until"] > now and now - d.get("asked", 0) < 600
            ],
            notes=[dict(id=k, name=n["name"], text=n["text"]) for k, n in notes.items()],
        )

    @app.route("/api/v1/requests", methods=["GET", "POST"])
    def requests():
        with guard:
            if identity() != "owner":
                abort(401)
            if request.method == "POST":
                data = body()
                notes.pop(str(data.get("note")), None)
                for device in state["auth"].values():
                    if device.get("kind") == "phone" and device["id"] == data.get("decline"):
                        device.pop("asked", None)
                        device["declined"] = int(time.time())
                        save("Phone access declined")
            return jsonify(waiting())

    @app.post("/api/v1/ask")
    def ask():
        with guard:
            device, now = phone(), int(time.time())
            if device.get("own"):
                return jsonify(ok=True)
            if now - device.get("declined", 0) < WAIT:
                abort(409, "The laptop said no. You can ask again in an hour.")
            if now - device.get("asked", 0) > 60:
                device["asked"] = now
                save("Phone asked for access")
            return jsonify(ok=True)

    @app.post("/api/v1/note")
    def note():
        with guard:
            sharing()
            device, text = phone(own=True), body().get("text")
            if not isinstance(text, str) or not 1 <= len(text) <= 4096:
                abort(400)
            waiting()
            if len(notes) >= 20:
                abort(409, "Read the earlier texts on your laptop first.")
            # Kept in memory only, like text sent the other way.
            notes[secrets.token_hex(8)] = dict(
                device=device["id"], name=device["name"], text=text, until=time.time() + 600
            )
            return jsonify(ok=True)

    @app.post("/api/v1/laptop")
    def laptop():
        with guard:
            device, op = phone(own=True), body().get("op")
            if op not in ("ring", "lock"):
                abort(400)
            if op not in tools():
                abort(409, "This server does not support that.")
            act = app.extensions["laptop"][op]
            if op == "lock":
                try:
                    act()
                except OSError:
                    abort(503, "Windows did not lock the screen.")
            elif ringing.acquire(blocking=False):

                def ring():
                    try:
                        act()
                    except (OSError, RuntimeError):
                        app.logger.warning("Could not play the sound.")
                    finally:
                        ringing.release()

                threading.Thread(target=ring, daemon=True).start()
            save(device["name"] + (" locked the laptop" if op == "lock" else " looked for the laptop"))
            return jsonify(ok=True)
