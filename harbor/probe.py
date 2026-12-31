"""Check consecutive responses from one Harbor instance on loopback."""

import argparse
import http.client
import json
import re
import time

MONITOR_MAX_GAP = 6  # The local scheduler normally completes a pass every two seconds.


def read_status(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/api/v1/status")
        reply = connection.getresponse()
        instance = reply.getheader("X-Harbor-Instance", "")
        data = json.loads(reply.read(4096))
        if (
            reply.status != 200
            or not re.fullmatch("[0-9a-f]{32}", instance)
            or not isinstance(data, dict)
            or type(data.get("setup")) is not bool
            or data.get("signed") is not False
        ):
            raise ValueError("Invalid Harbor response")
        tick = reply.getheader("X-Harbor-Monitor")
        if tick is not None and not re.fullmatch("[0-9]{1,20}", tick):
            raise ValueError("Invalid Harbor monitor response")
        return instance, data["setup"], int(tick) if tick is not None else None
    finally:
        connection.close()


def sample(port):
    return read_status(port)[:2]


class MonitorProgress:
    """Require a recent increase observed by the verifier itself."""

    def __init__(self):
        self.tick = self.advanced = None

    def record(self, tick, now):
        if tick is None or self.tick is None or tick < self.tick:
            self.advanced = None
        elif tick > self.tick:
            self.advanced = now
        self.tick = tick

    def recent(self, now):
        return self.advanced is not None and now - self.advanced <= MONITOR_MAX_GAP


def observe(port, checks, interval, previous=None, retries=0, *, monitor=None):
    first = None
    progress = MonitorProgress()
    supported = None
    for index in range(checks):
        while True:
            try:
                if monitor:
                    instance, setup, tick = read_status(port)
                    current = (instance, setup)
                else:
                    current = sample(port)
                break
            except (OSError, ValueError, http.client.HTTPException):
                if first or retries <= 0:
                    raise RuntimeError(
                        "Harbor did not answer the local status check"
                    ) from None
                retries -= 1
                time.sleep(1)
        if previous and (current[0] == previous[0] or (not previous[1] and current[1])):
            raise RuntimeError("Expected a new instance with the existing setup")
        if first and current != first:
            raise RuntimeError("Harbor restarted or setup changed during observation")
        if monitor:
            has_tick = tick is not None
            if (monitor == "required" and not has_tick) or (supported is not None and supported != has_tick):
                raise RuntimeError("Harbor did not report background monitor progress")
            supported = has_tick
            progress.record(tick, time.monotonic())
        first = current
        if index + 1 < checks:
            time.sleep(interval)
    if supported and not progress.recent(time.monotonic()):
        raise RuntimeError("Harbor's background monitor did not advance")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--checks", type=int, default=4)
    parser.add_argument("--interval", type=int, default=2)
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--previous", default="")
    parser.add_argument("--monitor", choices=("required", "if-present"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.checks < 1 or args.interval < 1:
        parser.error("Choose a valid port, positive check count and interval")
    if args.capture:
        try:
            print(json.dumps(sample(args.port)))
        except (OSError, ValueError, http.client.HTTPException):
            pass
        return
    try:
        observe(
            args.port,
            args.checks,
            args.interval,
            json.loads(args.previous) if args.previous else None,
            10 if args.startup else 0,
            monitor=args.monitor,
        )
    except RuntimeError as error:
        parser.exit(1, str(error) + "\n")
    print(f"Harbor passed {args.checks} consecutive checks")


if __name__ == "__main__":
    main()
