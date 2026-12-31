"""Supervise one Windows desktop launch. Never attach to an existing process."""

import http.client
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from harbor import probe
from harbor.engine import write
from harbor.points import complete, points
from harbor.updates import RESTART, Swap, fresh_environment

DELAYS = (5, 15, 60)
# Windows ends programs with these codes at sign-out, shutdown and console close.
ENDED = (0, 0x40010004, 0xC000013A)
UNHEALTHY = 76  # Internal result: the updated server did not prove healthy.


def healthy(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", "/api/v1/status")
        response = conn.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(4096))
        return (
            isinstance(data, dict)
            and type(data.get("setup")) is bool
            and data.get("signed") is False
        )
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def enabled(home):
    missing = False
    try:
        data = json.loads((home / "compute.json").read_text("utf8"))
    except FileNotFoundError:
        data, missing = None, True
    except ValueError:
        data = None
    except OSError:
        return False
    if not complete("compute.json", data):
        # The next start restores these settings, so follow the same choice.
        saved = next(
            (p for p in points(home) if p["content"].get("compute.json")), None
        )
        if saved:
            data = saved["content"]["compute.json"]
        elif not isinstance(data, dict):
            return missing and home.is_dir()
    return data.get("care", True) is True


def history(home):
    try:
        entries = json.loads((home / "watchdog.json").read_text("utf8"))
        if isinstance(entries, list):
            return [
                item
                for item in entries[:20]
                if isinstance(item, dict)
                and type(item.get("at")) is int
                and isinstance(item.get("text"), str)
            ]
    except (ValueError, OSError):
        pass
    return []


def record(home, text):
    entry = dict(at=int(time.time()), text="Watchdog · " + text)
    write(home / "watchdog.json", [entry, *history(home)[:19]])


def note(home, text):
    """A full or missing drive must not stop the launcher itself."""
    try:
        record(home, text)
    except OSError:
        pass


def attempt_update(step, *args):
    """Whatever happens to an update, a server still has to be started."""
    try:
        return step(*args)
    except Exception:
        return False


def supervise(home, launch, sleep=time.sleep, updater=None):
    # Each child can arm only its own attempt, after the real HTTP check.
    with tempfile.TemporaryDirectory(prefix="harbor-watch-") as folder:
        attempt = changes = 0
        name = "0"
        while True:
            marker = Path(folder) / name
            try:
                code = launch(attempt, marker)
            except OSError:
                if attempt:
                    note(home, "Restart failed · open Harbor to check startup")
                return 1
            if code == 0:
                return 0
            replaced = False
            if updater and code == RESTART:
                # A rejected package also restarts the server that made room for it.
                attempt_update(updater.begin)
                replaced = True
            elif updater and code == UNHEALTHY:
                if not attempt_update(
                    updater.rollback, "The new version did not start correctly"
                ):
                    note(home, "Update needs review · open Harbor to check startup")
                    return code
                replaced = True
            elif updater and attempt == len(DELAYS):
                replaced = attempt_update(
                    updater.undo_recent, "The new version kept stopping"
                )
            if replaced:
                changes += 1
                attempt = 1
                name = f"update-{changes}"
                continue
            if not marker.exists():
                if attempt:
                    note(home, "Restart failed · check storage and port availability")
                return code
            if not enabled(home):
                return code
            if attempt == len(DELAYS):
                note(
                    home,
                    "Restart limit reached · inspect the server before starting again",
                )
                return code
            delay = DELAYS[attempt]
            note(
                home, f"Server exited unexpectedly · restart {attempt + 1} in {delay}s"
            )
            sleep(delay)
            if not enabled(home):
                return code
            attempt += 1
            name = f"{changes}-{attempt}" if changes else str(attempt)


def stop(child):
    """End one owned server, including the helper processes it started."""
    try:
        family = psutil.Process(child.pid).children(recursive=True)
    except (psutil.Error, TypeError):
        family = []
    child.kill()
    for process in family:
        try:
            process.kill()
        except psutil.Error:
            pass


def settle(child, marker, limit=180, steady=60, pause=2):
    """Return None when the new instance answers steadily and its monitor advances."""
    began = time.monotonic()
    first = since = None
    progress = probe.MonitorProgress()
    while True:
        try:
            code = child.wait(timeout=pause)
            # Closing the window is the owner's choice, not a failed update.
            return 0 if code in ENDED else UNHEALTHY
        except subprocess.TimeoutExpired:
            pass
        try:
            status = probe.read_status(int(marker.read_text("ascii")))
        except (OSError, ValueError, http.client.HTTPException):
            status = None
        now = time.monotonic()
        current = status[:2] if status else None
        if current != first:
            first = current
            since = now
            progress = probe.MonitorProgress()
        if status:
            progress.record(status[2], now)
            if now - since >= steady and progress.recent(now):
                return None
        if now - began >= limit + steady:
            stop(child)
            child.wait()
            return UNHEALTHY


class FreezeCheck:
    """Restart only after continuous failures of HTTP and the GUI heartbeat."""

    def __init__(self):
        self.last = self.beat = self.since = None

    def frozen(self, now, responding, beat):
        if self.last is None or not 0 <= now - self.last <= 25 or self.beat != beat:
            self.since = None
        self.last, self.beat = now, beat
        if responding:
            self.since = None
        elif self.since is None:
            self.since = now
        return self.since is not None and now - self.since >= 90


def monitor(home, child, marker, attempt):
    check = FreezeCheck()
    outage = FreezeCheck()
    reported = False
    while True:
        try:
            return child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        try:
            port = int(marker.read_text("ascii"))
            if not 1 <= port <= 65535:
                raise ValueError
            beat = marker.stat().st_mtime_ns
        except (OSError, ValueError):
            check = FreezeCheck()
            outage = FreezeCheck()
            continue
        responding = healthy(port)
        now = time.monotonic()
        frozen = check.frozen(now, responding, beat)
        offline = outage.frozen(now, responding, 0)
        if not frozen or attempt >= len(DELAYS) or not enabled(home):
            try:
                if offline and not reported:
                    record(home, "Dashboard unresponsive · automatic restart withheld")
                    reported = True
                elif responding and reported:
                    record(home, "Dashboard responding again")
                    reported = False
            except OSError:
                pass
            continue
        try:
            if marker.stat().st_mtime_ns != beat or child.poll() is not None:
                continue
            record(home, "Dashboard and desktop unresponsive for 90 seconds")
            if marker.stat().st_mtime_ns == beat and enabled(home):
                stop(child)
                return child.wait()
        except OSError:
            # A missing marker means shutdown. Never guess if the check failed.
            continue


def run(home):
    command = [sys.executable]
    packaged = getattr(sys, "frozen", False)
    if not packaged:
        command.extend(["-m", "harbor.desktop"])
    swap = Swap(home, Path(sys.executable)) if packaged else None

    if swap:
        attempt_update(swap.resume)

    def launch(attempt, marker):
        trial = swap.trial if swap else None
        options = ["--server", "--no-browser"] if attempt or trial else sys.argv[1:]
        child = subprocess.Popen(
            [*command, *options, "--desktop-child", str(marker)],
            env=fresh_environment() if swap and swap.fresh else None,
        )
        if trial:
            code = settle(child, marker)
            if code is not None:
                return code
            attempt_update(swap.commit)
        return monitor(home, child, marker, attempt)

    return supervise(home, launch, updater=swap)
