"""Notice bulk file changes early and keep every way back open."""

import os
import secrets

from werkzeug.exceptions import HTTPException

from harbor import points

DAY = 86400
SAMPLE = 80
EVERY = 1800


def bulk(gone, total):
    """The same limit the backup uses: 20 files and a quarter of the library."""
    return gone >= 20 and gone * 4 >= total


def compare(db):
    """Compare a finished scan with the last one. Moved files are not losses."""
    total = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    changed = db.execute(
        "SELECT COUNT(*) FROM files f JOIN staging s ON s.path=f.path"
        " WHERE s.size<>f.size OR s.stamp<>f.stamp"
    ).fetchone()[0]
    missing = db.execute(
        "SELECT COUNT(*) FROM files f WHERE NOT EXISTS"
        " (SELECT 1 FROM staging s WHERE s.path=f.path)"
    ).fetchone()[0]
    moved = 0
    if missing:
        moved = db.execute(
            "SELECT COALESCE(SUM(MIN(a.n,b.n)),0) FROM"
            " (SELECT size,stamp,COUNT(*) n FROM files f WHERE NOT EXISTS"
            " (SELECT 1 FROM staging s WHERE s.path=f.path) GROUP BY size,stamp) a JOIN"
            " (SELECT size,stamp,COUNT(*) n FROM staging s WHERE NOT EXISTS"
            " (SELECT 1 FROM files f WHERE f.path=s.path) GROUP BY size,stamp) b"
            " ON a.size=b.size AND a.stamp=b.stamp"
        ).fetchone()[0]
    return dict(total=total, changed=changed, missing=missing - moved, moved=moved)


def describe(guard):
    if guard.get("unknown"):
        return (
            "Settings were damaged, so Harbor cannot tell whether this pause was active"
        )
    return (
        f"{guard['changed']} changed and {guard['missing']} missing of {guard['total']}"
        + (" checked files" if guard["sampled"] else " files")
    )


def raise_alarm(q, now, changed, missing, total, sampled=False):
    """Pause risky work once. Repeated findings never pile up."""
    if q.state.get("guard"):
        return False
    of = f"{total} checked files" if sampled else f"{total} files"
    q.state["guard"] = dict(
        at=int(now), changed=changed, missing=missing, total=total, sampled=sampled
    )
    q.explain(
        "Protection",
        "Paused folder sync and recycle bin cleanup",
        f"Many files changed at once: {changed} changed and {missing} missing of {of}.",
        now=now,
        action="Kept deleted files and stopped sync until you review it",
    )
    return True


class Watcher:
    """Look at a few indexed files now and then, without reading their content."""

    def __init__(self):
        self.next = 0
        self.index = self.base = None

    def step(self, q, now):
        if now < self.next <= now + EVERY:
            return
        self.next = now + EVERY
        with q.lock:
            indexed = q.state["indexed"]
            last = q.db.execute("SELECT MAX(rowid) FROM files").fetchone()[0] or 0
            if (
                q.state.get("guard")
                or indexed <= q.state.get("guardReviewed", 0)
                or q.metrics.get("battery")
                or q.metrics.get("offline")
                or last < 40
            ):
                self.index = None
                return
            picks = {1 + secrets.randbelow(last) for _ in range(SAMPLE)}
            rows = q.db.execute(
                f"SELECT path,size,stamp FROM files WHERE rowid IN ({','.join('?' * len(picks))})",
                tuple(picks),
            ).fetchall()
        changed = missing = 0
        try:
            q.library.check()
            for path, size, stamp in rows:
                try:
                    # Indexed paths are already checked and nothing is opened here.
                    stat = (q.library.root / path).lstat()
                    changed += (stat.st_size, stat.st_mtime_ns) != (size, stamp)
                except (FileNotFoundError, NotADirectoryError):
                    missing += 1
            q.library.check()  # A drive that vanished meanwhile is not a deletion.
        except (OSError, HTTPException):
            return
        share = (changed + missing) / max(1, len(rows))
        if self.index != indexed:
            # Ordinary edits since the scan are the starting point.
            self.index, self.base = (
                indexed,
                min(share, 0.5) if now - indexed > DAY else 0,
            )
        if share - self.base >= 0.25 and bulk(changed + missing, len(rows)):
            with q.lock:
                if raise_alarm(q, now, changed, missing, len(rows), True):
                    q.save()


def reviewed(q, now):
    with q.lock:
        if q.state.pop("guard", None):
            q.state["guardReviewed"] = int(now)
            q.save("File changes reviewed")
            q.explain(
                "Owner",
                "File changes reviewed",
                "Folder sync and cleanup may continue.",
                "Info",
                now=now,
            )


def active(home):
    """Used by the separate sync command, which has no running server to ask."""
    return points.guarded(home)


def note_check(q, report, now):
    """Remember each finished restore check once."""
    if not report.get("checked") or report.get("recheck") not in ("Passed", "Failed"):
        return
    with q.lock:
        rows = q.state.setdefault("checks", [])
        if any(r["at"] == report["checked"] for r in rows):
            return
        rows.append(dict(at=report["checked"], ok=report["recheck"] == "Passed"))
        del rows[:-20]
        q.save()


def footprint(base, limit=50000):
    """Measure the space recovery copies use, looking at names and sizes only."""
    total = seen = 0
    folders = [base / "recovery-points", base / ".harbor-history"]
    projects = base / "projects"
    if projects.is_dir():
        folders += [
            s for p in projects.iterdir() if p.is_dir() for s in p.glob("snap-*")
        ]
    for folder in folders:
        for where, _, names in os.walk(folder):
            for name in names:
                seen += 1
                if seen > limit:
                    return None
                try:
                    total += os.lstat(os.path.join(where, name)).st_size
                except OSError:
                    continue
    return total


def growth(rows, capacity):
    """Warn when recovery copies take a large or fast-growing share."""
    values = [
        r["stats"]["copies"]
        for r in rows
        if r["stats"] and r["stats"].get("copies") is not None
    ]
    if not values:
        return dict(bytes=None, text="Not measured yet", warning=False)
    latest = values[-1]
    month = values[-30] if len(values) >= 30 else None
    text = f"{latest / 1024**3:.1f} GB in recovery copies on this server"
    if capacity and latest >= 0.2 * capacity:
        return dict(
            bytes=latest,
            text=text + ". That is over a fifth of the drive.",
            warning=True,
        )
    if month and latest - month >= 5 * 1024**3 and latest >= 2 * month:
        return dict(bytes=latest, text=text + ". It doubled in a month.", warning=True)
    return dict(bytes=latest, text=text, warning=False)


def readiness(q, base, engine, report, now):
    """List what would be available after a disaster, as facts to check."""
    saved = points.points(base)
    drill = points.last_drill(base)
    apps = points.app_points(engine)
    age = (now - report["verified"]) / DAY if report.get("verified") else None
    checks = q.state.get("checks", [])
    rehearsals = points.drills(base)
    chosen = report.get("selected") or {}
    absent = [p for p in q.state.get("drillPaths", []) if not chosen.get(p)]
    rows = [
        dict(
            name="Settings copy",
            ok=bool(saved),
            text=f"{len(saved)} intact cop{'y' if len(saved) == 1 else 'ies'}"
            if saved
            else "Saved after five healthy minutes",
        ),
        dict(
            name="Independent backup",
            ok=report["status"] == "Verified",
            text=report["status"]
            + (f" · {age:.0f} days old" if age and age >= 1 else ""),
        ),
        dict(
            name="Restore check",
            ok=report.get("recheck") == "Passed"
            and now - report.get("checked", 0) < 14 * DAY,
            text=f"{sum(c['ok'] for c in checks)} of {len(checks)} checks passed"
            if checks
            else "No backup has been restored for testing yet",
        ),
        dict(
            name="Recovery drill",
            ok=bool(
                drill and drill["result"] == "Passed" and now - drill["at"] < 14 * DAY
            ),
            text=f"{drill['result']} · {sum(r['ok'] for r in rehearsals)} of {len(rehearsals)} recent drills passed"
            if drill and rehearsals
            else drill["result"]
            if drill
            else "Runs in the next idle window",
        ),
    ]
    if apps:
        good = sum(
            a["at"] is not None and now - a["at"] <= points.OUTDATED for a in apps
        )
        rows.append(
            dict(
                name="App backups",
                ok=good == len(apps),
                text=f"{good} of {len(apps)} apps have a recent backup",
            )
        )
    if q.state.get("drillPaths"):
        known = report.get("checked")
        rows.append(
            dict(
                name="Files you chose",
                ok=bool(known and not absent),
                text="Checked at the next restore check"
                if not known
                else f"{absent[0]} was not in the last checked backup"
                if absent
                else f"{len(chosen)} found and compared in the last restore check",
            )
        )
    return dict(ready=sum(r["ok"] for r in rows), total=len(rows), rows=rows)


def before(base, reason, now):
    """Save settings ahead of an approved change that could need undoing."""
    try:
        points.capture(base, reason, now)
    except (OSError, ValueError):
        pass  # An unfinished setup has nothing to protect yet.


def choose(q, library, paths):
    """Remember which files every restore check must contain."""
    from flask import abort

    if (
        not isinstance(paths, list)
        or len(paths) > 5
        or not all(isinstance(p, str) and 0 < len(p) <= 512 for p in paths)
    ):
        abort(400, "Choose up to five files or folders.")
    clean = []
    for path in paths:
        found = library.path(path.strip().strip("/"))
        if not found.exists():
            abort(404, f"{path} is not in your library.")
        clean.append(found.relative_to(library.root).as_posix())
    with q.lock:
        q.state["drillPaths"] = sorted(set(clean))
        q.save("Files for restore checks updated")
