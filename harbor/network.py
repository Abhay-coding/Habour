"""Private HTTPS checks and bounded recovery of a user-started Serve process."""

import http.client
import json
import subprocess
import threading
import time

DELAYS = (15, 45, 120)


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


class Session:
    def __init__(self, app, origin, start, notify, preflight=lambda: None):
        self.preflight = preflight
        self.app = app
        self.origin = origin
        self.start = start
        self.notify = notify
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.process = None
        self.attempt = 0
        self.checked = 0
        self.verified = False

    def show(self, message, outage=False):
        with self.lock:
            if self.stop.is_set():
                return
            update(self.app, state(message, outage, self.attempt, self.checked))
        self.notify(message)

    def disconnect(self, closing=False):
        with self.lock:
            if self.stop.is_set() and not closing:
                return
            self.app.config.update(PRIVATE_URL="", PROBE_URL="")
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()
                self.process.wait(timeout=5)
            self.process = None

    def close(self):
        self.stop.set()
        self.disconnect(closing=True)
        update(self.app, state("Local only"))

    def allowed(self):
        return self.app.extensions["compute"].state["care"]

    def watch(self):
        misses = 0
        live = False
        while not self.stop.wait(1):
            if live:
                for _ in range(29):
                    with self.lock:
                        if self.stop.is_set() or self.process.poll() is not None:
                            return
                    if self.stop.wait(1):
                        return
            with self.lock:
                if self.stop.is_set() or self.process.poll() is not None:
                    return
            ok = probe(self.origin, self.app.config["INSTANCE"])
            with self.lock:
                if self.stop.is_set() or self.process.poll() is not None:
                    return
                self.checked = int(time.time())
                if ok:
                    self.app.config.update(PRIVATE_URL=self.origin, PROBE_URL="")
                if live:
                    self.app.config["NETWORK"] = dict(
                        self.app.config["NETWORK"], checked=self.checked
                    )
            if ok:
                misses = 0
                text = "Connection restored" if self.attempt else "Connected"
                if not live:
                    self.show(text)
                elif self.app.config["NETWORK"]["outage"]:
                    self.show("Connection restored")
                live = self.verified = True
            else:
                misses += 1
                if misses >= (3 if live else 12):
                    if live and not self.allowed():
                        if not self.app.config["NETWORK"]["outage"]:
                            self.show("Private address unreachable · recovery off", True)
                        continue
                    return

    def run(self):
        for attempt in range(len(DELAYS) + 1):
            if attempt:
                delay = DELAYS[attempt - 1]
                if not self.allowed():
                    break
                self.attempt = attempt
                self.show(
                    f"Private access interrupted · retry {attempt} in {delay}s", True
                )
                if self.stop.wait(delay):
                    return
                if not self.allowed():
                    break
            try:
                with self.lock:
                    if self.stop.is_set():
                        return
                    self.app.config["PROBE_URL"] = self.origin
                self.preflight()
                with self.lock:
                    if self.stop.is_set() or (attempt and not self.allowed()):
                        break
                    self.process = self.start()
                if self.stop.is_set():
                    return
                self.show("Verifying private address", self.verified)
                self.watch()
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            finally:
                self.disconnect()
            if self.stop.is_set():
                return
            if not self.verified:
                self.show("Check Tailscale sign-in, HTTPS and Serve permissions")
                return
        self.show("Private access unavailable · check Tailscale and reconnect", True)
