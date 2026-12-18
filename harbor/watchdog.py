"""Supervise one Windows desktop launch. Never attach to an existing process."""

import http.client
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from harbor.engine import write

DELAYS = (5, 15, 60)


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
    try:
        data = json.loads((home / "compute.json").read_text("utf8"))
    except FileNotFoundError:
        return home.is_dir()
    except (ValueError, OSError):
        return False
    return isinstance(data, dict) and data.get("care", True) is True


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


def supervise(home, launch, sleep=time.sleep):
    # Each child can arm only its own attempt, after the real HTTP check.
    with tempfile.TemporaryDirectory(prefix="harbor-watch-") as folder:
        for attempt in range(len(DELAYS) + 1):
            marker = Path(folder) / str(attempt)
            try:
                code = launch(attempt, marker)
            except OSError:
                if attempt:
                    record(home, "Restart failed · open Harbor to check startup")
                return 1
            if code == 0:
                return 0
            if not marker.exists():
                if attempt:
                    record(home, "Restart failed · check storage and port availability")
                return code
            if not enabled(home):
                return code
            if attempt == len(DELAYS):
                record(
                    home,
                    "Restart limit reached · inspect the server before starting again",
                )
                return code
            delay = DELAYS[attempt]
            record(
                home, f"Server exited unexpectedly · restart {attempt + 1} in {delay}s"
            )
            sleep(delay)
            if not enabled(home):
                return code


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
                child.kill()
                return child.wait()
        except OSError:
            # A missing marker means shutdown. Never guess if the check failed.
            continue


def run(home):
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command.extend(["-m", "harbor.desktop"])

    def launch(attempt, marker):
        options = ["--server", "--no-browser"] if attempt else sys.argv[1:]
        child = subprocess.Popen([*command, *options, "--desktop-child", str(marker)])
        return monitor(home, child, marker, attempt)

    return supervise(home, launch)
