"""Tell a crash apart from a normal stop, a reboot or a sleeping laptop."""

import atexit
import json
import time

import psutil

from harbor import quiet
from harbor.engine import write

QUICK = 600


def classify(previous, boot, now):
    if (
        not isinstance(previous, dict)
        or previous.get("clean") is not False
        or type(previous.get("at")) is not int
        or type(previous.get("boot")) not in (int, float)
    ):
        return None
    # A changed boot time or a long gap points to power, not to Harbor.
    if abs(previous["boot"] - boot) > 120 or not 0 <= now - previous["at"] <= QUICK:
        return "interruptions"
    return "crashes"


def begin(q, base, now=None, boot=None):
    now = int(time.time() if now is None else now)
    boot = psutil.boot_time() if boot is None else boot
    path = base / "session.json"
    try:
        previous = json.loads(path.read_text("utf8"))
    except (OSError, ValueError):
        previous = None
    kind = classify(previous, boot, now)
    if kind:
        with q.lock:
            quiet.bump(q.state, now, **{kind: 1})
            q.save()
        crash = kind == "crashes"
        q.explain(
            "Reliability",
            "Harbor stopped unexpectedly"
            if crash
            else "Harbor was interrupted by power, sleep or a restart",
            "Settings and queued work were kept. Interrupted jobs resume from saved progress.",
            "Failed" if crash else "Info",
            now=now,
        )

    def beat(clean=False):
        try:
            write(path, dict(at=int(time.time()), boot=boot, clean=clean))
        except OSError:
            pass  # A missing drive is reported by the monitor.

    beat()
    atexit.register(beat, True)
    q.beat = beat
