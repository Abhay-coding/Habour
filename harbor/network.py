"""Private HTTPS checks."""

import http.client
import json
import threading
import time

from harbor import probe as local_probe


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


class PhoneChecks:
    """Run owner-requested probes without taking up an HTTP worker."""

    def __init__(self, instance):
        self.instance = instance
        self.lock = threading.Lock()
        self.worker = None
        self.target = None
        self.results = None

    def read(self, port, origin, start=False):
        target = (port, origin)
        with self.lock:
            if self.worker is None and (start or self.target != target):
                self.worker = threading.Thread(
                    target=self.check, args=(target,), name="harbor-phone-checks", daemon=True,
                )
                try:
                    self.worker.start()
                except RuntimeError:
                    self.worker = None
                    raise
            if self.worker is not None:
                return dict(pending=True)
            return dict(pending=False, **self.results)

    def check(self, target):
        port, origin = target
        local, private = None, None
        local_at = None
        try:
            try:
                local = local_probe.sample(port) == (self.instance, False)
            except (OSError, ValueError, http.client.HTTPException):
                local = False
            local_at = int(time.time())
            if origin:
                private = probe(origin, self.instance)
        finally:
            with self.lock:
                old = self.results or {}
                old_port, old_origin = self.target or (None, None)
                self.results = dict(
                    local=self.result(local, local_at,
                                      old.get("local") if port == old_port else None),
                    private=self.result(private, int(time.time()) if private is not None else None,
                                        old.get("private") if origin == old_origin else None),
                )
                self.target = target
                self.worker = None

    @staticmethod
    def result(ok, checked, previous):
        return dict(ok=ok, checked=checked, last_ok=checked if ok else (previous or {}).get("last_ok"))
