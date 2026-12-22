"""Run once a minute on another machine. Publish only the result via private HTTPS."""

import argparse
import json
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

from harbor.engine import write


def sample(origin, output, now):
    url = urlsplit(origin)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ValueError("Use the private HTTPS server origin without credentials")
    if output.suffix != ".json" or output.is_symlink():
        raise ValueError("Use a dedicated JSON output file")
    previous = {}
    if output.exists():
        previous = json.loads(output.read_text("utf8"))
        if (
            not isinstance(previous, dict)
            or set(previous) != {"at", "misses"}
            or type(previous["at"]) is not int
        ):
            raise ValueError("Output already contains unrelated data")
        if not 0 <= now - previous["at"] <= 150:
            previous = {}
    if previous and now - previous["at"] < 30:
        return
    endpoint = origin.rstrip("/") + "/api/v1/status"
    try:
        with urlopen(endpoint, timeout=8) as response:
            data = json.loads(response.read(4096))
            online = (
                response.geturl() == endpoint
                and isinstance(data, dict)
                and data.get("setup") is False
            )
    except (OSError, ValueError):
        online = False
    misses = previous.get("misses", 0)
    if type(misses) is not int or not 0 <= misses <= 3:
        misses = 0
    write(output, dict(at=int(now), misses=0 if online else min(3, misses + 1)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    sample(args.origin, args.output, time.time())
