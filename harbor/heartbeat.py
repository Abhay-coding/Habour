"""Run independently of Harbor. Notify a private webhook on state transitions."""

import argparse
import http.client
import json
import os
import time
from urllib.parse import urlsplit


def endpoint(url):
    target = urlsplit(url)
    if (
        target.scheme != "https"
        or not target.hostname
        or target.username is not None
        or target.fragment
    ):
        raise ValueError("Use an HTTPS address without embedded credentials")
    return http.client.HTTPSConnection(target.hostname, target.port, timeout=8)


def check(url):
    conn = endpoint(url)
    try:
        conn.request("GET", "/api/v1/status")
        response = conn.getresponse()
        return (
            response.status == 200
            and json.loads(response.read(4096)).get("setup") is False
        )
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        conn.close()


def notify(hook, server, status):
    target = urlsplit(hook)
    conn = endpoint(hook)
    try:
        path = target.path or "/"
        if target.query:
            path += "?" + target.query
        conn.request(
            "POST",
            path,
            json.dumps(dict(server=server, status=status)),
            {"Content-Type": "application/json"},
        )
        return 200 <= conn.getresponse().status < 300
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def monitor(url, hook):
    failures = 0
    unavailable = False
    while True:
        failures = 0 if check(url) else failures + 1
        if failures >= 3 and not unavailable:
            unavailable = notify(hook, url, "unreachable")
        elif failures == 0 and unavailable:
            unavailable = not notify(hook, url, "recovered")
        yield failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    args = parser.parse_args()
    hook = os.environ.get("HARBOR_ALERT_WEBHOOK")
    target = urlsplit(args.origin)
    if not hook or target.path not in ("", "/") or target.query:
        parser.error("Set HARBOR_ALERT_WEBHOOK and pass an HTTPS server origin")
    endpoint(hook)
    endpoint(args.origin)
    for failures in monitor(args.origin, hook):
        print("Unreachable" if failures else "Online", flush=True)
        time.sleep(30)


if __name__ == "__main__":
    main()
