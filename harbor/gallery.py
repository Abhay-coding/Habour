"""Finding backed-up photos again, sorting them into albums, and one folder a family shares.

Albums and favourites only remember names. They never move, copy or remove a photo.
"""

import calendar
import json
import os
import re
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from flask import abort, jsonify, request

from harbor.points import write
from harbor.storage import linked, valid

KINDS = r"\.(jpe?g|png|gif|webp|heic|heif|mov|mp4|m4v|webm|3gp|dng|avif)"
PHOTO = re.compile(r"[a-f0-9]{32}-[^/\\]{1,48}" + KINDS, re.I)
SHARED = re.compile(r"(?!\.)[^/\\]{1,120}" + KINDS, re.I)
VIDEO = re.compile(r"\.(mov|mp4|m4v|webm|3gp)$", re.I)
FAMILY = "Family album"
PAGE, ALBUMS, ENTRIES = 60, 60, 20000
SPARE = 1024**3  # A shared folder must never fill the laptop's drive.


def label(value):
    """A name somebody typed, or a clear refusal."""
    name = " ".join(value.split()) if isinstance(value, str) else ""
    if not 1 <= len(name) <= 48 or not name.isprintable():
        abort(400, "Use a name with 1 to 48 characters.")
    return name


def matcher(text):
    """Turn "december 2025 videos" into a test. Every word has to fit."""
    words = text.casefold().split()[:8]

    def fits(row, albums):
        when = time.localtime(row["at"])
        month = calendar.month_name[when.tm_mon].casefold()
        day = calendar.day_name[when.tm_wday].casefold()
        name = " ".join((row["name"][33:], *albums)).casefold()

        def one(word):
            if word.isdecimal() and len(word) <= 2:
                return int(word) == when.tm_mday
            return (
                word in name
                or word == str(when.tm_year)
                or len(word) >= 3 and (month.startswith(word) or day.startswith(word))
                or word in (("video", "videos") if row["video"] else ("photo", "photos"))
            )

        return all(one(word) for word in words)

    return fits


def memory(rows, today):
    """The most recent earlier year with photos from this day."""
    past = {}
    for row in rows:
        when = time.localtime(row["at"])
        if (when.tm_mon, when.tm_mday) == (today.tm_mon, today.tm_mday) and when.tm_year < today.tm_year:
            past.setdefault(when.tm_year, []).append(row)
    if not past:
        return None
    year = max(past)
    found = past[year]
    return dict(
        years=today.tm_year - year,
        day=f"{year}-{today.tm_mon:02}-{today.tm_mday:02}",
        total=len(found),
        cover=next((r for r in found if not r["video"]), found[0]),
    )


class Notes:
    """Albums, favourites and who shared what, in one small file."""

    def __init__(self, base):
        self.path = Path(base) / "albums.json"
        self.data = dict(phones={}, family={})
        try:
            found = json.loads(self.path.read_text("utf8"))
            if not isinstance(found["phones"], dict) or not isinstance(found["family"], dict):
                raise ValueError
            for mine in found["phones"].values():
                if not isinstance(mine["favourites"], list) or not all(
                    isinstance(a["name"], str) and isinstance(a["photos"], list)
                    for a in mine["albums"].values()
                ):
                    raise ValueError
            self.data = found
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError):
            # Keep the damaged file for a closer look. The photos are not affected.
            os.replace(self.path, self.path.with_suffix(".damaged"))

    def mine(self, device):
        return self.data["phones"].setdefault(device, dict(favourites=[], albums={}))

    def save(self):
        write(self.path, self.data)


def register_gallery(app, library, guard, phone, album, sharing, body, save, send_photo, receive):
    notes = app.extensions["albums"] = Notes(library.base)

    def scan(folder, pattern):
        rows = []
        if folder.is_dir():
            for item in os.scandir(folder):
                if pattern.fullmatch(item.name) and item.is_file(follow_symlinks=False):
                    info = item.stat()
                    rows.append(dict(
                        name=item.name,
                        at=int(info.st_mtime),
                        size=info.st_size,
                        video=bool(VIDEO.search(item.name)),
                    ))
        return sorted(rows, key=lambda r: (-r["at"], r["name"]))

    def page(rows, **extra):
        start = request.args.get("from", 0, int)
        if start < 0:
            abort(400)
        return jsonify(
            total=len(rows),
            bytes=sum(r["size"] for r in rows),
            photos=rows[start : start + PAGE],
            **extra,
        )

    @app.get("/api/v1/photos")
    def photos():
        with guard:
            folder = album()
            mine = notes.mine(phone()["id"])
            liked = set(mine["favourites"])
            albums = {k: (a["name"], set(a["photos"])) for k, a in mine["albums"].items()}
        ask = request.args
        rows = scan(folder, PHOTO)
        for row in rows:
            if row["name"] in liked:
                row["fav"] = True
        if not any(ask.get(k) for k in ("q", "album", "day", "fav")):
            past = None if ask.get("from", 0, int) else memory(rows, time.localtime())
            return page(rows, **(dict(memory=past) if past else {}))
        if ask.get("fav"):
            rows = [r for r in rows if r.get("fav")]
        if ask.get("album"):
            if ask["album"] not in albums:
                abort(404, "This album is no longer there.")
            rows = [r for r in rows if r["name"] in albums[ask["album"]][1]]
        if ask.get("day"):
            rows = [
                r for r in rows
                if time.strftime("%Y-%m-%d", time.localtime(r["at"])) == ask["day"]
            ]
        if ask.get("q"):
            fits = matcher(ask["q"][:100])
            rows = [
                r for r in rows
                if fits(r, [name for name, inside in albums.values() if r["name"] in inside])
            ]
        return page(rows)

    @app.route("/api/v1/albums", methods=["GET", "POST"])
    def albums():
        with guard:
            folder = album()
            mine = notes.mine(phone()["id"])
            made = change(folder, mine, body()) if request.method == "POST" else None
            books = [(k, a["name"], set(a["photos"])) for k, a in mine["albums"].items()]
        rows = scan(folder, PHOTO)
        found = []
        for key, name, inside in books:
            here = [r for r in rows if r["name"] in inside]
            found.append(dict(id=key, name=name, total=len(here), cover=here[0] if here else None))
        found.sort(key=lambda a: a["name"].casefold())
        return jsonify(albums=found, id=made)

    def change(folder, mine, data):
        """One change to the names an album holds. Returns the album it was about."""
        op, key, names = data.get("op"), data.get("id"), data.get("photos", [])
        if (
            not isinstance(names, list)
            or len(names) > 500
            or not all(isinstance(n, str) and PHOTO.fullmatch(n) for n in names)
        ):
            abort(400)
        books = mine["albums"]
        if op in ("rename", "delete", "add", "remove") and (
            not isinstance(key, str) or key not in books
        ):
            abort(404, "This album is no longer there.")
        if op in ("create", "add", "favourite"):
            names = [n for n in dict.fromkeys(names) if (folder / n).is_file()]
            held = len(mine["favourites"]) + sum(len(a["photos"]) for a in books.values())
            if held + len(names) > ENTRIES:
                abort(409, "Your albums are full. Remove some photos from them first.")
        if op == "create":
            name = label(data.get("name"))
            if len(books) >= ALBUMS:
                abort(409, f"You can have up to {ALBUMS} albums.")
            if name.casefold() in (a["name"].casefold() for a in books.values()):
                abort(409, "You already have an album with this name.")
            key = secrets.token_hex(6)
            books[key] = dict(name=name, photos=names)
        elif op == "rename":
            name = label(data.get("name"))
            if any(k != key and a["name"].casefold() == name.casefold() for k, a in books.items()):
                abort(409, "You already have an album with this name.")
            books[key]["name"] = name
        elif op == "delete":
            del books[key]
        elif op == "add":
            books[key]["photos"] = list(dict.fromkeys(books[key]["photos"] + names))
        elif op == "remove":
            books[key]["photos"] = [n for n in books[key]["photos"] if n not in names]
        elif op == "favourite":
            mine["favourites"] = [n for n in mine["favourites"] if n not in names]
            if data.get("on") is True:
                mine["favourites"] += names
        else:
            abort(400)
        notes.save()
        return key

    # One folder for the whole family. Everything else stays private to its owner.

    def member():
        device = phone()
        if not device.get("family") and not (device.get("role") == "trusted" and device.get("own")):
            abort(403, "Allow the family album for this phone on your laptop first.")
        sharing()
        return device

    def shared(name):
        if not isinstance(name, str) or not SHARED.fullmatch(name):
            abort(404)
        return library.path(FAMILY + "/" + valid(name))

    def twin(digest):
        """The same picture, already shared under any name."""
        folder = library.path(FAMILY)
        if folder.is_dir():
            for item in os.scandir(folder):
                if item.name.startswith(digest + "-") and PHOTO.fullmatch(item.name):
                    return shared(item.name)
        return None

    def remember(name, device):
        notes.data["family"][name] = dict(by=device["name"], id=device["id"], at=int(time.time()))
        notes.save()
        save(device["name"] + " added to the family album")

    @app.route("/api/v1/family", methods=["GET", "POST"])
    def family():
        with guard:
            device = member()
            folder = library.path(FAMILY)
            known = dict(notes.data["family"])
        if request.method == "POST":
            data = body()
            if data.get("op") == "add":
                return copy(device, data.get("name"))
            if data.get("op") == "remove":
                return remove(device, data.get("name"))
            abort(400)
        rows = scan(folder, SHARED)
        for row in rows:
            who = known.get(row["name"])
            row.update(
                by=who["by"] if who else "Laptop",
                added=who["at"] if who else row["at"],
                mine=bool(device.get("own") or who and who["id"] == device["id"]),
            )
        rows.sort(key=lambda r: (-r["added"], r["name"]))
        return page(rows)

    def copy(device, name):
        """Share a photo this phone already backed up. The laptop copies it by itself."""
        if not isinstance(name, str) or not PHOTO.fullmatch(name):
            abort(404)
        with guard:
            source = library.path(album().relative_to(library.root).as_posix() + "/" + name)
            dest = shared(name)
            if not source.is_file():
                abort(404, "This photo is no longer there.")
            if twin(name[:32]):
                return jsonify(ok=True)
            if source.stat().st_size + SPARE > library.free():
                abort(409, "Your laptop does not have enough free space.")
            dest.parent.mkdir(exist_ok=True)
        # A long video takes a while, so nobody else waits for it.
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".harbor-", delete=False) as out:
            part = Path(out.name)
        try:
            shutil.copy2(source, part)
            with guard:
                library.check()
                if not dest.exists():
                    part.rename(dest)
                    remember(name, device)
        finally:
            part.unlink(missing_ok=True)
        return jsonify(ok=True)

    def remove(device, name):
        with guard:
            path = shared(name)
            who = notes.data["family"].get(name)
            if not device.get("own") and not (who and who["id"] == device["id"]):
                abort(403, "Only the person who added it, or the owner, can remove it.")
            if not path.is_file():
                abort(404, "This photo is no longer there.")
            library.remember(path, "trash")
            notes.data["family"].pop(name, None)
            notes.save()
            save(device["name"] + " moved a family photo to trash")
        return jsonify(ok=True)

    @app.get("/api/v1/family/photo/<name>")
    def family_photo(name):
        with guard:
            member()
            path = shared(name)
        if not path.is_file() or linked(path):
            abort(404)
        return send_photo(path)

    @app.post("/api/v1/family/send")
    def family_send():
        """A photo from a phone that does not back up here."""
        with guard:
            device, data = member(), body()

            def place(digest):
                name = re.sub(r"[^A-Za-z0-9._-]", "_", str(data.get("name", "")))
                stem, _, ending = name.rpartition(".")
                name = f"{digest}-{stem[:40] or 'photo'}.{ending}"
                if not PHOTO.fullmatch(name):
                    abort(400, "Choose a photo or a video.")
                return twin(digest) or shared(name)

            offset, dest, new = receive(library, FAMILY, data, place, SPARE)
            if new:
                remember(dest.name, device)
            return jsonify(offset=offset, complete=bool(dest))
