"""Configuration recovery points and isolated drills. Live files are only read."""

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from werkzeug.exceptions import HTTPException

from harbor import VERSION
from harbor.backup import rehearse
from harbor.engine import write

DAY = 86400
KEEP = 8
OUTDATED = 30 * DAY
NAME = re.compile(r"\d{10,12}-[0-9a-f]{8}")
# Sessions, links, workers, jobs and learned readings are deliberately left out.
FIELDS = {
    "state.json": (
        "name",
        "password",
        "recovery",
        "members",
        "prefs",
        "apps",
        "shares",
        "server_id",
    ),
    "compute.json": (
        "prefs",
        "care",
        "predictive",
        "dailyIndex",
        "cleanCache",
        "energy",
        "prevent",
        "drills",
        "paused",
        "profile",
        "power",
        "observe",
        "learningPaused",
        "drillPaths",
    ),
}


# What every version has written. Later additions stay optional but typed.
SHAPE = {
    "state.json": (
        dict(name=str, auth=dict, events=list, prefs=dict, apps=list, shares=list),
        dict(
            password=str,
            members=dict,
            incidents=dict,
            recentIncidents=dict,
            server_id=str,
            wifi=dict,
            away=dict,
            private=dict,
        ),
    ),
    "compute.json": (
        dict(prefs=dict, jobs=list, events=list, rules=dict, indexed=int),
        dict(
            care=bool,
            predictive=bool,
            dailyIndex=bool,
            cleanCache=bool,
            energy=bool,
            prevent=bool,
            drills=bool,
            learning=dict,
            power=dict,
            background=dict,
            checks=list,
            drillPaths=list,
            durations=dict,
            workers=dict,
            days=list,
            failures=list,
            fixes=dict,
        ),
    ),
}
# Limits read on every check. A missing one would stop the scheduler.
LIMITS = dict(
    focus=bool,
    autoIndex=bool,
    autoMedia=bool,
    quietStart=int,
    quietEnd=int,
    cpu=int,
    ram=int,
    gpu=int,
    temperature=int,
    processes=str,
)


# What Harbor reads from every entry of these lists and tables. Entries may hold
# more. An empty rule means any table, a plain type means a simple value.
NUMBER = (int, float)
EVENT = dict(at=NUMBER, text=str)
ENTRIES = {
    "state.json": dict(
        auth=dict(until=NUMBER),
        events=EVENT,
        members=dict(name=str, role=str),
        apps={},
        incidents=dict(text=str, ack=bool, sent=list),
        recentIncidents=dict(at=NUMBER, ack=bool, sent=list),
    ),
    "compute.json": dict(
        jobs=dict(
            id=str,
            kind=str,
            at=NUMBER,
            approved=bool,
            state=str,
            reason=str,
            priority=int,
        ),
        events=EVENT,
        rules={},
        failures=dict(at=NUMBER),
        fixes={},
        background=dict(name=str),
        workers=dict(name=str, secret=str),
        checks=dict(at=NUMBER, ok=bool),
        durations=list,
        drillPaths=str,
    ),
}
VIDEO = dict(path=str, stamp=list, recipe=dict, reserve=NUMBER)
POWER = dict(idle=NUMBER, busy=NUMBER, price=NUMBER, cheapStart=int, cheapEnd=int)
GUARD = dict(at=NUMBER, changed=int, missing=int, total=int, sampled=bool)


def typed(value, kinds):
    kinds = kinds if isinstance(kinds, tuple) else (kinds,)
    return type(value) in kinds  # True and False are not numbers here.


def fields_match(item, rule):
    return isinstance(item, dict) and all(
        typed(item.get(k), t) for k, t in rule.items()
    )


def valid_incidents(model):
    row = model.get("incident")
    common = {"at": NUMBER, "target": str, "condition": str, "name": str}
    if row is not None and not (
        fields_match(row, {**common, "end": NUMBER, "days": int})
        and row["condition"] in ("memory", "temperature", "cpu")
        and isinstance(row.get("peers", {}), dict)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in row.get("peers", {}).items())
        and all(typed(row.get(key, 0), NUMBER) for key in ("last", "samples", "session"))
    ):
        return False
    history = model.get("incidentHistory", [])
    return isinstance(history, list) and all(
        fields_match(item, {**common, "slot": int, "day": str})
        and item["condition"] in ("memory", "temperature", "cpu")
        and typed(item.get("until", 0), NUMBER)
        for item in history
    )


def entries_complete(name, data):
    """Check inside the lists and tables, where one bad entry could stop Harbor."""
    for key, rule in ENTRIES[name].items():
        rows = data.get(key) or ()
        for item in rows.values() if isinstance(rows, dict) else rows:
            if not (
                fields_match(item, rule)
                if isinstance(rule, dict)
                else typed(item, rule)
            ):
                return False
    if name == "state.json":
        return True
    power, learned = data.get("power", {}), data.get("learning", {})
    return (
        all(
            j["kind"] == "index"
            and typed(j.get("count", 0), int)
            or j["kind"] != "index"
            and fields_match(j, VIDEO)
            and typed(j.get("duration") or 1, NUMBER)
            for j in data["jobs"]
        )
        and all(
            typed(r, NUMBER)
            for rates in data.get("durations", {}).values()
            for r in rates
        )
        and all(power.get(k) is None or typed(power[k], t) for k, t in POWER.items())
        and valid_incidents(learned)
        and isinstance(learned.get("shortResults", []), list)
        and all(
            fields_match(item, dict(at=int, signal=str, misses=int))
            and 0 <= item["misses"] <= 2
            and 0 <= item["at"] <= 32503680000
            for item in learned.get("shortResults", [])
        )
        and isinstance(learned.get("results", []), list)
        and all(
            fields_match(row, dict(at=NUMBER)) for row in learned.get("results", [])
        )
        and (not data.get("guard") or fields_match(data["guard"], GUARD))
        and all(
            typed(data.get(k) or 0, NUMBER)
            for k in ("paused", "guardReviewed", "lastDailyIndex", "learningPaused")
        )
    )


def complete(name, data):
    """Report whether Harbor can run from this content, not only parse it."""
    if not isinstance(data, dict):
        return False
    needed, optional = SHAPE[name]
    if any(type(data.get(key)) is not kind for key, kind in needed.items()):
        return False
    if any(type(data.get(k, kind())) is not kind for k, kind in optional.items()):
        return False
    if not entries_complete(name, data):
        return False
    if name == "compute.json":
        return all(type(data["prefs"].get(k)) is kind for k, kind in LIMITS.items())
    # A named server without a password would have lost its owner.
    return bool(data["name"]) == bool(data.get("password"))


def digest(content):
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def settings(base):
    """Select durable owner settings from files that still parse."""
    content = {}
    for name, keys in FIELDS.items():
        try:
            data = json.loads((base / name).read_text("utf8"))
        except FileNotFoundError:
            content[name] = {}
            continue
        if not complete(name, data):
            raise ValueError("Settings are damaged")
        content[name] = {k: data[k] for k in keys if k in data}
    if not content["state.json"].get("name") or not content["state.json"].get(
        "password"
    ):
        raise ValueError("Finish owner setup first")
    return content


def points(base):
    """Return intact points, newest first. Damaged ones are never offered."""
    found = []
    for path in (base / "recovery-points").glob("*.json"):
        if not NAME.fullmatch(path.stem):
            continue
        try:
            item = json.loads(path.read_text("utf8"))
            if item["digest"] == digest(item["content"]) and type(item["at"]) is int:
                found.append(dict(item, id=path.stem))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(found, key=lambda p: (p["at"], p["id"]), reverse=True)


def capture(base, reason, now, force=False):
    content = settings(base)
    existing = points(base)
    if existing and not force and existing[0]["digest"] == digest(content):
        return None
    folder = base / "recovery-points"
    folder.mkdir(exist_ok=True, mode=0o700)
    # A point saved under a wrong clock must not outrank newer settings.
    now = max(int(now), existing[0]["at"] + 1 if existing else 0)
    name = f"{now}-{secrets.token_hex(4)}"
    write(
        folder / (name + ".json"),
        dict(
            at=now,
            reason=reason,
            version=VERSION,
            digest=digest(content),
            content=content,
        ),
    )
    saved = points(base)
    if not saved or name not in [p["id"] for p in saved]:
        raise ValueError("Recovery point could not be read back")
    for old in saved[KEEP:]:
        (folder / (old["id"] + ".json")).unlink(missing_ok=True)
    return name


def restore(name, point, default):
    """Combine a saved copy with today's defaults, or return None if unusable."""
    content = point["content"].get(name)
    if not content:
        return None
    data = default()
    data.update(content)
    if name == "compute.json" and isinstance(content.get("prefs"), dict):
        # Points from an older version may lack newer limits.
        data["prefs"] = {**default()["prefs"], **content["prefs"]}
    return data if complete(name, data) else None


# Holds that must outlive the settings file. Recovery points may be older than them.
HOLDS = "protection.json"
KEPT = ("guard", "paused", "guardReviewed", "indexed")


def held(state):
    return {k: state[k] for k in KEPT if state.get(k)}


def read_holds(base):
    """Return the saved holds, or None when they are missing or unreadable."""
    try:
        data = json.loads((base / HOLDS).read_text("utf8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not all(
        fields_match(data[k], GUARD) if k == "guard" else typed(data[k], NUMBER)
        for k in KEPT
        if k in data
    ):
        return None
    return data


def keep_holds(base, data, recovered=False, damaged=None):
    """Reconcile a live file conservatively, or supersede a stale snapshot."""
    saved = read_holds(base)
    if recovered and saved is not None:
        # A resume is recorded by removing paused from the current holds.
        data["paused"] = saved.get("paused")
    if recovered and saved is None:
        # Earlier versions kept holds only in the settings file. Ask when unsure.
        found = damaged if isinstance(damaged, dict) else {}
        guard = found.get("guard")
        saved = {}
        if fields_match(guard, GUARD):
            saved["guard"] = guard
        elif not found or guard:
            saved["guard"] = dict(
                at=int(time.time()),
                changed=0,
                missing=0,
                total=0,
                sampled=False,
                unknown=True,
            )
        if found.get("paused"):
            saved["paused"] = int(time.time())
    saved = saved or {}
    for key in KEPT if recovered else ("guard", "paused"):
        if saved.get(key) and not data.get(key):
            data[key] = saved[key]
    return data


def guarded(base):
    """Tell the separate sync command whether a hold is, or may be, active."""
    if (read_holds(base) or {}).get("guard"):
        return True
    try:
        data = json.loads((base / "compute.json").read_text("utf8"))
    except FileNotFoundError:
        return any((base / "recovery-points").glob("*.json"))
    except (OSError, ValueError):
        return True
    return bool(not isinstance(data, dict) or not data or data.get("guard"))


def load(base, name, default):
    """Read a settings file and keep any protection that was active."""
    data = load_settings(base, name, default)
    if name != "compute.json":
        return data
    before = held(data)
    keep_holds(base, data)
    if held(data) != before:
        write(base / name, data)
    if read_holds(base) != held(data):
        write(base / HOLDS, held(data))
    return data


def load_settings(base, name, default):
    """Read a settings file. Fall back to the last good copy if it is lost."""
    path = base / name
    missing = False
    damaged = None
    try:
        data = json.loads(path.read_text("utf8"))
        # An empty first-time setup is only believed while no owner was saved.
        if complete(name, data) and (
            name != "state.json"
            or data["name"]
            or not any((base / "recovery-points").glob("*.json"))
        ):
            return data
        damaged = data
    except FileNotFoundError:
        missing = True
        if not any((base / "recovery-points").glob("*.json")):
            return default()
    except ValueError:
        pass
    found = points(base)
    if not found:
        # Never fall back to an unprotected first-run setup.
        raise ValueError("Settings are lost and no intact recovery point exists")
    # An older version may have saved a point from settings that were damaged.
    saved = next((p for p in found if restore(name, p, default)), None)
    if not saved:
        if name == "state.json":
            raise ValueError("Settings are lost and no usable recovery point exists")
        if missing:
            return default()
        saved = found[0]
    now = int(time.time())
    kept = None
    if not missing:
        # Copy first. A power cut must leave either the damaged or restored file.
        kept = f"{path.stem}.damaged-{now}-{secrets.token_hex(3)}.json"
        shutil.copyfile(path, path.with_name(kept))
    data = restore(name, saved, default) or default()
    data["events"] = [
        dict(at=now, text="Settings recovered from the last good recovery point")
    ]
    data["recovered"] = dict(at=now, file=name, point=saved["at"], kept=kept)
    if name == "compute.json":
        # Sync can read this file immediately, even if startup is interrupted.
        keep_holds(base, data, recovered=True, damaged=damaged)
    write(path, data)
    return data


def read_sample(library, limit=12):
    """Open a small random sample of originals, read-only."""
    chosen = []
    for seen, path in enumerate(library.items(library.root, True)):
        if seen >= 20000:
            break
        if not path.is_file():
            continue
        if len(chosen) < limit:
            chosen.append(path)
        elif (slot := secrets.randbelow(seen + 1)) < limit:
            chosen[slot] = path
    for path in chosen:
        with path.open("rb") as stream:
            stream.read(65536)
            stream.seek(max(0, path.stat().st_size - 65536))
            stream.read(65536)
    return len(chosen)


def app_points(engine):
    """Describe the newest backup of each installed app without opening it."""
    rows = []
    for folder in sorted(engine.root.iterdir()):
        try:
            if not folder.is_dir() or not engine.active(folder.name):
                continue
            latest = max(
                folder.glob("snap-*/manifest.json"),
                key=lambda f: f.stat().st_mtime_ns,
                default=None,
            )
            rows.append(
                dict(
                    name=folder.name,
                    at=int(latest.stat().st_mtime) if latest else None,
                    path=latest.parent if latest else None,
                )
            )
        except (OSError, ValueError, HTTPException):
            rows.append(dict(name=folder.name, at=None, path=None))
    return rows


def gaps(base, engine, report, now):
    """List missing or outdated recovery points in plain language."""
    found = []
    if not points(base):
        found.append("No settings recovery point yet")
    if report["status"] == "Not configured":
        found.append("No independent backup of your files")
    elif report["status"] != "Verified":
        found.append("Files · " + report["status"].lower())
    for item in app_points(engine):
        if item["at"] is None:
            found.append(f"{item['name']} has no backup")
        elif now - item["at"] > OUTDATED:
            found.append(
                f"{item['name']} was last backed up {int((now - item['at']) // DAY)} days ago"
            )
    return found


def drill(base, library, engine, now, budget=4 * 1024**3):
    """Rehearse recovery in a temporary folder. The live server keeps running."""
    steps = []

    def step(name, check):
        try:
            ok, text = check()
        except Exception as error:  # Any surprise is a failed step, not a lost report.
            ok, text = (
                False,
                getattr(error, "description", None)
                or str(error)
                or type(error).__name__,
            )
        steps.append(dict(name=name, ok=ok, text=text))

    def startup():
        saved = next(iter(points(base)), None)
        if not saved:
            return False, "No recovery point to test"
        if os.getenv("HARBOR_MOUNT"):
            # A rehearsal would open the mounted library. Check only the saved copy.
            return None, "Settings copy intact. Startup test needs an internal library"
        with tempfile.TemporaryDirectory(prefix="harbor-drill-") as folder:
            stage = Path(folder) / "data"
            (stage / "Library").mkdir(parents=True)
            (stage / "Library" / "drill.txt").write_text("drill", "utf8")
            state = dict(
                saved["content"]["state.json"], auth={}, events=[], incidents={}
            )
            for key, empty in (("prefs", {}), ("apps", []), ("shares", [])):
                state.setdefault(key, empty)
            write(stage / "state.json", state)
            rehearse(stage)
            if (stage / "Library" / "drill.txt").read_text("utf8") != "drill":
                raise ValueError("Test file changed during the rehearsal")
        return True, "Dashboard started from the saved settings"

    def files():
        library.check()
        count = read_sample(library)
        return (
            True,
            f"{count} sample file{'s' * (count != 1)} opened"
            if count
            else "Library is empty",
        )

    def apps():
        rows = [a for a in app_points(engine) if a["path"]]
        if not rows:
            return None, "No app backups to check"
        spent = checked = 0
        for item in rows:
            total = sum(f.stat().st_size for f in item["path"].iterdir())
            if spent + total > budget:
                continue
            engine.verify(item["path"])
            spent += total
            checked += 1
        skipped = len(rows) - checked
        return True, f"{checked} app backups intact" + (
            f" · {skipped} large backups skipped" if skipped else ""
        )

    step("Startup", startup)
    step("Files", files)
    step("Apps", apps)
    passed = all(s["ok"] is not False for s in steps)
    report = dict(at=int(now), result="Passed" if passed else "Failed", steps=steps)
    write(base / "drill.json", report)
    with contextlib.suppress(OSError, ValueError):
        past = drills(base)
        write(
            base / "drill-history.json",
            [*past, dict(at=report["at"], ok=passed)][-26:],
        )
    return report


def drills(base):
    """Past drill results, so success is a record and not one lucky run."""
    try:
        rows = json.loads((base / "drill-history.json").read_text("utf8"))
        return [r for r in rows if type(r["at"]) is int and type(r["ok"]) is bool]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def last_drill(base):
    try:
        report = json.loads((base / "drill.json").read_text("utf8"))
        if (
            type(report["at"]) is int
            and report["result"] in ("Passed", "Failed")
            and isinstance(report["steps"], list)
        ):
            return report
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def drill_due(base, now):
    report = last_drill(base)
    if not report or report["at"] > now:
        return 0
    return report["at"] + (7 * DAY if report["result"] == "Passed" else DAY)
