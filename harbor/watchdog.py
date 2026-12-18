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


def run(home):
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command.extend(["-m", "harbor.desktop"])

    def launch(attempt, marker):
        options = ["--server", "--no-browser"] if attempt else sys.argv[1:]
        return subprocess.run(
            [*command, *options, "--desktop-child", str(marker)],
            check=False,
        ).returncode

    return supervise(home, launch)
