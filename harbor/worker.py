"""Outbound-only Harbor video worker. Run with python -m harbor.worker."""

import argparse
import getpass
import http.client
import json
import os
import platform
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from harbor.background import HIDDEN
from harbor import playback

LIMIT = 1024**3 - 1


class Denied(Exception):
    pass


def telemetry():
    battery = psutil.sensors_battery()
    temp = getattr(psutil, "sensors_temperatures", lambda: {})()
    protected = {
        name.strip().lower()
        for name in os.getenv("HARBOR_YIELD_TO", "").split(",")
        if name.strip()
    }
    return dict(
        foreground=bool(protected)
        and any(
            (p.info["name"] or "").lower() in protected
            for p in psutil.process_iter(["name"])
        ),
        arch=platform.machine(),
        cores=psutil.cpu_count() or 1,
        cpu=int(psutil.cpu_percent()),
        ram=psutil.virtual_memory().available // 1024**2,
        free=shutil.disk_usage(tempfile.gettempdir()).free,
        battery=bool(battery and not battery.power_plugged),
        hot=any((item.current or 0) >= 85 for group in temp.values() for item in group),
        ffmpeg=bool(shutil.which("ffmpeg")),
    )


class Worker:
    def __init__(self, url, token=None):
        self.url = urlsplit(url)
        if (
            self.url.path not in ("", "/")
            or self.url.username
            or not self.url.hostname
            or self.url.query
            or self.url.fragment
        ):
            raise ValueError("Provide a server origin without a path or credentials.")
        self.connection = http.client.HTTPSConnection
        if self.url.scheme != "https":
            if self.url.scheme != "http" or self.url.hostname not in (
                "127.0.0.1",
                "localhost",
                "::1",
            ):
                raise ValueError("Use HTTPS outside loopback.")
            self.connection = http.client.HTTPConnection
        self.token = token

    def call(self, action, data=None, ticket=None, output=None, size=None):
        conn = self.connection(self.url.hostname, self.url.port, timeout=45)
        headers = {"X-Harbor": "1", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if ticket:
            headers["X-Assignment"] = ticket
        if action == "result":
            headers.update(
                {
                    "Content-Type": "video/mp4",
                    "Content-Length": str(os.fstat(data.fileno()).st_size),
                }
            )
            body = data
        else:
            body = json.dumps(data or {})
        try:
            conn.request("POST", "/api/v1/worker/" + action, body, headers)
            response = conn.getresponse()
            if response.status == 401:
                raise Denied("Worker authorization rejected.")
            if response.status != 200:
                raise OSError(f"{action} returned HTTP {response.status}")
            if output:
                if response.length != size or size > LIMIT:
                    raise ValueError("Unexpected source length")
                with output.open("wb") as stream:
                    shutil.copyfileobj(response, stream)
                if output.stat().st_size != size:
                    raise OSError("Incomplete video")
                return
            return json.loads(response.read(8192))
        finally:
            conn.close()

    def once(self):
        job = self.call("poll", telemetry())
        if "wait" in job:
            return False
        ticket = job["ticket"]
        done = threading.Event()

        def renew():
            while not done.wait(12):
                try:
                    self.call("renew", telemetry(), ticket)
                except (Denied, OSError, http.client.HTTPException, ValueError):
                    done.set()
                    return

        threading.Thread(target=renew, daemon=True).start()
        try:
            recipe = job["recipe"]
            if recipe["mode"] not in ("remux", "transcode"):
                raise ValueError("Unknown job")
            if recipe["mode"] == "transcode":
                for k, limit in (("width", 1920), ("height", 1080), ("kbps", 12000)):
                    if type(recipe[k]) != int or not 0 < recipe[k] <= limit:
                        raise ValueError("Invalid recipe")
            with tempfile.TemporaryDirectory(prefix="harbor-") as tmp:
                source = Path(tmp) / "input"
                result = Path(tmp) / "output.mp4"
                self.call("source", ticket=ticket, output=source, size=job["size"])
                if done.is_set():
                    raise OSError("Assignment lost")
                # No remote command strings or filesystem paths are executed.
                cmd = playback.command(source, recipe, result)
                with subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **HIDDEN,
                ) as process:
                    try:
                        while process.poll() is None:
                            if done.wait(0.5) or (
                                result.exists() and result.stat().st_size > LIMIT
                            ):
                                raise OSError("Assignment ended or output too large")
                    finally:
                        if process.poll() is None:
                            process.kill()
                if process.returncode:
                    raise OSError("Conversion failed")
                with result.open("rb") as file:
                    self.call("result", file, ticket)
                return True
        except (OSError, ValueError, http.client.HTTPException):
            try:
                self.call("fail", ticket=ticket)
            except (OSError, http.client.HTTPException):
                pass
            raise
        finally:
            done.set()


def keep_working(client, stop, report):
    """Serve jobs until stopped. Only a revoked worker gives up."""
    while not stop.is_set():
        try:
            client.once()
            report(True)
        except (OSError, ValueError, http.client.HTTPException):
            report(False)
        stop.wait(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pair", metavar="URL", help="Pair using the single-use code from Devices"
    )
    parser.add_argument("--name", default=platform.node())
    parser.add_argument(
        "--once", action="store_true", help="Check for one assignment and exit"
    )
    args = parser.parse_args()
    folder = Path.home() / ".harbor-worker"
    path = folder / "worker-credentials.json"
    if args.pair:
        if path.exists():
            parser.error(
                "Credentials already exist. Revoke the old worker and move its credentials first."
            )
        worker = Worker(args.pair)
        result = worker.call(
            "pair", dict(name=args.name, code=getpass.getpass("Pairing code: ").strip())
        )
        folder.mkdir(mode=0o700, exist_ok=True)
        with os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as output:
            json.dump(dict(url=args.pair, token=result["token"]), output)
    if not path.exists():
        parser.error("Pair this machine first using --pair.")
    worker = Worker(**json.loads(path.read_text()))
    print("Worker connected to", worker.url.hostname, flush=True)
    while True:
        try:
            if worker.once():
                print("Video delivered", flush=True)
        except Denied as exc:
            parser.error(str(exc))
        except (OSError, ValueError, http.client.HTTPException) as exc:
            print("Worker check failed:", type(exc).__name__, flush=True)
            if args.once:
                raise SystemExit(1)
        if args.once:
            return
        time.sleep(5)


if __name__ == "__main__":
    main()
