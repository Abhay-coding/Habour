"""Private HTTPS checks."""

import http.client
import json
import time


def probe(origin, instance):
    conn = http.client.HTTPSConnection(origin[8:], timeout=5)
    try:
        conn.request("GET", "/api/v1/status")
        response = conn.getresponse()
        return (
            response.status == 200
            and response.getheader("X-Harbor-Instance") == instance
            and json.loads(response.read(4096)).get("setup") is False
        )
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def state(text, outage=False, attempts=0, checked=0):
    return dict(status=text, outage=outage, attempts=attempts, checked=checked)


def update(app, result):
    previous = app.config["NETWORK"]
    app.config["NETWORK"] = result
    if previous["status"] != result["status"]:
        q = app.extensions["compute"]
        with q.lock:
            try:
                q.save("Private access · " + result["status"])
            except OSError:
                app.logger.warning("Unable to save network event")


def check_external(app):
    # Manually configured HTTPS endpoints are monitored, never reconfigured.
    origin = app.config.get("EXTERNAL_URL")
    if not origin:
        return
    ok = probe(origin, app.config["INSTANCE"])
    misses = 0 if ok else app.config.get("NETWORK_MISSES", 0) + 1
    app.config["NETWORK_MISSES"] = misses
    if ok or misses >= 3:
        update(
            app,
            state(
                "Connected" if ok else "Private address unreachable",
                not ok,
                checked=int(time.time()),
            ),
        )
