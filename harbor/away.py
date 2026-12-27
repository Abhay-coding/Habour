"""Let paired phones reach Harbor from anywhere, through Tailscale Funnel.

Harbor prepares each step and waits where only the owner can agree: installing
Tailscale, signing in, and allowing outside access. The public address leads to
the same small set of phone actions as home Wi-Fi, never to the dashboard.
"""

import ctypes
import hashlib
import http.client
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from harbor import network, wifi

PORT = 8443
SITE = "https://pkgs.tailscale.com/stable/"
LINK = re.compile(r"https://login\.tailscale\.com/[A-Za-z0-9/?=&._%-]+")
NAME = re.compile(r"[a-z0-9.-]+\.ts\.net", re.I)
WAITS = (15, 45, 120, 600)

SIGNED = """
$ErrorActionPreference='Stop'
$s=Get-AuthenticodeSignature -LiteralPath $env:HARBOR_FILE
ConvertTo-Json @{status=[string]$s.Status;name=if($s.SignerCertificate){$s.SignerCertificate.GetNameInfo('SimpleName',$false)}else{''}} -Compress
"""


class Trouble(Exception):
    """Something the owner should read. Final ones are not tried again."""

    def __init__(self, text, final=False):
        super().__init__(text)
        self.final = final


def tie(process):
    """Have Windows end this process if Harbor itself is ended abruptly."""
    if sys.platform != "win32":
        return process
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [
            ("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD),
            ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", w.DWORD),
            ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD),
        ]

    class Limits(ctypes.Structure):
        _fields_ = [
            ("basic", Basic), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
    if tie.job is None:
        tie.job = kernel.CreateJobObjectW(None, None)
        limits = Limits()
        limits.basic.flags = 0x2000  # End members when the last handle closes.
        kernel.SetInformationJobObject(tie.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel.AssignProcessToJobObject(tie.job, int(process._handle))
    return process


tie.job = None


def fetch(url, limit, output=None, progress=None, stop=None):
    """Read from Tailscale's own site, over a checked connection."""
    end = time.monotonic() + 3600
    parts, received = [], 0
    with urlopen(Request(url, headers={"User-Agent": "Harbor"}), timeout=30) as reply:
        final = urlsplit(reply.url)
        if final.scheme != "https" or not (final.hostname or "").endswith(".tailscale.com"):
            raise Trouble("The download came from an unexpected address.", True)
        size = int(reply.headers.get("Content-Length") or 0)
        while chunk := reply.read(262144):
            received += len(chunk)
            if received > limit or time.monotonic() > end:
                raise Trouble("The download did not look right. Nothing was installed.", True)
            if stop and stop.is_set():
                raise Trouble("Stopped.", True)
            output.write(chunk) if output else parts.append(chunk)
            if progress:
                progress(received, size)
    if size and received != size:
        raise OSError("The download was cut short")
    return b"".join(parts)


class Reading:
    """Hold a file open so that nothing can replace it between check and use."""

    def __init__(self, path):
        import _winapi

        # Others may read it, but not write, rename or delete it.
        self.handle = _winapi.CreateFile(str(path), 0x80000000, 1, 0, 3, 0, 0)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        import _winapi

        _winapi.CloseHandle(self.handle)


def genuine(path, checksum):
    """Check Tailscale's published checksum and its signature in Windows."""
    found = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1024**2):
            found.update(chunk)
    if not secrets.compare_digest(found.hexdigest(), checksum):
        return False
    signed = wifi.powershell(SIGNED, HARBOR_FILE=str(path))
    return signed["status"] == "Valid" and signed["name"].rstrip(".") == "Tailscale Inc"


class Tailscale:
    """The Tailscale program on this computer."""

    def path(self):
        exe = Path(os.environ.get("ProgramFiles", ""), "Tailscale", "tailscale.exe")
        return str(exe) if sys.platform == "win32" and exe.is_file() else None

    def query(self, *args):
        result = subprocess.run(
            [self.path(), *args, "--json"],
            capture_output=True,
            check=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return json.loads(result.stdout or b"{}") or {}

    def start(self, *args):
        return tie(
            subprocess.Popen(
                [self.path(), *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        )

    def install(self, folder, progress, stop):
        kind = {"AMD64": "amd64", "ARM64": "arm64", "X86": "x86"}.get(platform.machine().upper())
        name = json.loads(fetch(SITE + "?mode=json", 1024**2)).get("MSIs", {}).get(kind, "")
        if not re.fullmatch(r"tailscale-setup-[0-9.]+-" + str(kind) + r"\.msi", name):
            raise Trouble("Tailscale has no installer for this computer.", True)
        checksum = fetch(SITE + name + ".sha256", 1024).decode("ascii", "replace").split()[0]
        folder = Path(folder) / "tailscale-setup"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        try:
            target = folder / name
            with target.open("wb") as stream:
                fetch(SITE + name, 500 * 1024**2, stream, progress, stop)
            with Reading(target):
                if not genuine(target, checksum.lower()):
                    raise Trouble(
                        "Harbor could not confirm that the installer is from Tailscale. Nothing was installed.",
                        True,
                    )
                progress(1, 1)
                # Windows asks for permission here and names Tailscale as the publisher.
                code = subprocess.run(
                    [
                        Path(os.environ["SystemRoot"], "System32", "msiexec.exe"),
                        "/i",
                        target,
                        "/passive",
                        "/norestart",
                        "TS_NOLAUNCH=1",
                    ],
                    stdin=subprocess.DEVNULL,
                ).returncode
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        if code == 1602:
            raise Trouble("The installation was cancelled. You can try again.", True)
        if code not in (0, 3010) or not self.path():
            raise Trouble(f"Windows could not install Tailscale (code {code}).", True)


class Away:
    pause = 2
    settle = 180
    key, label = "away", "Access away from home"
    command, port = "funnel", PORT

    def __init__(self, app, base, state, guard, save, tool=None, show=webbrowser.open):
        self.app, self.base, self.state = app, base, state
        self.guard, self.save, self.show = guard, save, show
        self.tool = tool or Tailscale()
        self.offered = False
        self.stop = threading.Event()
        self.thread = None
        self.lock = threading.RLock()
        self.view = dict(step="off", text="", link="", done=0)

    def settings(self):
        saved = self.state.get(self.key)
        saved = saved if isinstance(saved, dict) else {}
        url = saved.get("url")
        return dict(on=saved.get("on") is True, url=url if isinstance(url, str) else "")

    def address(self):
        """What paired phones should remember, or nothing while it is off."""
        saved = self.settings()
        return saved["url"] if saved["on"] else ""

    def status(self):
        with self.lock:
            return dict(self.view, offered=self.offered, **self.settings())

    def tell(self, step, text="", link="", done=0):
        with self.lock:
            self.view = dict(step=step, text=text, link=link, done=done)

    def remember(self, event=None, **changes):
        with self.guard:
            if "on" not in changes and not self.settings()["on"]:
                return  # Turned off while the last step was finishing.
            self.state[self.key] = dict(self.settings(), **changes)
            self.save(event)

    # Switching

    def start(self):
        self.offered = sys.platform == "win32"
        if self.offered and self.settings()["on"]:
            self.begin(False, False)

    def turn_on(self, install=False):
        if not self.settings()["on"]:
            self.remember(self.label + " turned on", on=True)
        self.begin(True, install)

    def turn_off(self):
        self.remember(self.label + " turned off", on=False, url="")
        self.close()

    def begin(self, attended, install):
        self.close()
        with self.lock:
            self.stop = threading.Event()
            self.tell("checking")
            self.thread = threading.Thread(
                target=self.run, args=(self.stop, attended, install), daemon=True
            )
            self.thread.start()

    def close(self):
        with self.lock:
            self.stop.set()
            thread, self.thread = self.thread, None
            self.tell("off")
        if thread and thread is not threading.current_thread():
            thread.join(10)

    # The steps

    def listen(self):
        """Only this computer can reach it. Tailscale passes phones on to it."""
        from waitress import create_server

        server = create_server(
            wifi.marked(self.app, "away"),
            host="127.0.0.1",
            port=0,
            max_request_body_size=13 * 1024**2,
            connection_limit=40,
        )
        threading.Thread(target=server.run, daemon=True).start()
        return server, server.effective_port

    def origin(self, name):
        return f"https://{name.lower()}:{self.port}"

    def opening(self, origin):
        """Called before Tailscale is asked to open an address."""

    def opened_up(self, origin):
        """Called each time the address answered."""

    def shut(self, why=""):
        """Called when the address stops being available."""

    def run(self, stop, attended, install):
        def tell(*args, **kwargs):
            with self.lock:
                if not stop.is_set():
                    self.tell(*args, **kwargs)

        server = None
        tries = 0
        self.lived = False
        try:
            server, port = self.listen()
            while not stop.is_set():
                began = time.monotonic()
                try:
                    if not self.tool.path():
                        if not install:
                            return tell("install")
                        install = False
                        self.fetch_tool(stop, tell)
                    # Later, never open pages or undo the owner's changes unasked.
                    attended = attended and not self.lived
                    self.connect(stop, attended, tell, port)
                    text = "The connection was interrupted."
                except Trouble as error:
                    if error.final:
                        return tell("failed", str(error))
                    text = str(error)
                except (OSError, URLError, ValueError, KeyError, subprocess.SubprocessError):
                    text = "Check the internet connection and Tailscale."
                if time.monotonic() - began > 900:
                    tries = 0
                wait = WAITS[min(tries, len(WAITS) - 1)]
                tries += 1
                tell("retry", text)
                stop.wait(wait)
        except Exception:
            self.app.logger.exception(self.label + " stopped")
            tell("failed", "Something unexpected happened. Try again.")
        finally:
            if server:
                server.close()

    def fetch_tool(self, stop, tell):
        def progress(received, size):
            done = int(100 * received / size) if size else 0
            tell("approve-install" if done >= 100 else "download", done=min(done, 100))

        tell("download")
        self.tool.install(self.base, progress, stop)

    def follow(self, process):
        """Collect what Tailscale prints without waiting for it to finish."""
        lines = []

        def read():
            for raw in process.stdout:
                lines.append(raw.decode("utf8", "replace").strip()[:400])
                del lines[:-40]

        threading.Thread(target=read, daemon=True).start()
        return lines

    def found(self, lines):
        return next((m[0] for x in list(lines) if (m := LINK.search(x))), "")

    def finish(self, process):
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()

    def sign_in(self, stop, attended, tell):
        """Wait until this computer belongs to the owner's Tailscale network."""
        process, lines, shown, plain = None, [], "", False
        began = time.monotonic()
        try:
            while not stop.is_set():
                status = self.tool.query("status")
                now = status.get("BackendState")
                if now == "Running":
                    return status
                if now == "NeedsMachineAuth":
                    raise Trouble("Approve this computer in your Tailscale admin console.")
                if now in ("NeedsLogin", "Stopped"):
                    if not attended:
                        raise Trouble(
                            "Sign in to Tailscale again on this computer."
                            if now == "NeedsLogin"
                            else "Tailscale is switched off on this computer.",
                            True,
                        )
                    if process and process.poll() not in (None, 0):
                        if plain:
                            raise Trouble("Open Tailscale on this computer, sign in, then try again.", True)
                        # It has settings from before. Leave those as they are.
                        self.finish(process)
                        process, plain = None, True
                    if not process:
                        new = now == "NeedsLogin" and not plain
                        # The name becomes public, so do not use the computer's own.
                        extra = ["--unattended", "--hostname=harbor"] if new else []
                        process = self.tool.start("up", *extra)
                        lines = self.follow(process)
                    link = self.found(lines)
                    if link and link != shown:
                        shown = link
                        self.show(link)
                    tell("signin", link=shown)
                elif time.monotonic() - began > 90:
                    raise Trouble("Tailscale is not responding.")
                stop.wait(self.pause)
        finally:
            if process:
                self.finish(process)
        raise Trouble("Stopped.", True)

    def taken(self):
        routes = self.tool.query("serve", "status")
        every = [routes, *(routes.get("Foreground") or {}).values()]
        return any(str(self.port) in (r.get("TCP") or {}) for r in every)

    def connect(self, stop, attended, tell, port):
        """Open the public address and stay until it stops working."""
        name = self.sign_in(stop, attended, tell).get("Self", {}).get("DNSName", "").rstrip(".")
        if not NAME.fullmatch(name):
            raise Trouble("Turn on MagicDNS at login.tailscale.com/admin/dns, then try again.", True)
        if self.taken():
            raise Trouble(
                f"Tailscale already uses port {self.port} for something else. It was left unchanged."
            )
        origin = self.origin(name)
        tell("connecting", origin)
        self.opening(origin)
        process = self.tool.start(self.command, f"--https={self.port}", f"http://127.0.0.1:{port}")
        lines, shown, live, misses = self.follow(process), "", False, 0
        began = time.monotonic()
        try:
            while not stop.is_set():
                if process.poll() is not None:
                    if live:
                        return
                    raise Trouble("Tailscale could not open the public address. Check that Tailscale is up to date.")
                link = "" if live else self.found(lines)
                ok = self.probe(origin)
                if stop.is_set():
                    return
                if ok:
                    misses = 0
                    self.opened_up(origin)
                    if not live:
                        live = self.lived = True
                        if self.settings() != dict(on=True, url=origin):
                            self.remember(self.label + " connected", url=origin)
                    tell("on", origin)
                elif live:
                    misses += 1
                    if misses >= 3:
                        raise Trouble("The public address stopped answering.")
                elif "Available on the internet" in " ".join(list(lines)):
                    tell("connecting", origin)
                elif link:
                    # Tailscale waits here until the owner agrees on its page.
                    if link != shown:
                        shown, began = link, time.monotonic()
                        if attended:
                            self.show(link)
                    tell("approve", link=link)
                if not live and time.monotonic() - began > (900 if link else self.settle):
                    raise Trouble("The public address is not ready yet.")
                for _ in range(15 if live else 1):
                    if stop.wait(self.pause) or process.poll() is not None:
                        break
        finally:
            self.shut("" if stop.is_set() else "Private address unreachable" if live else "")
            self.finish(process)

    def probe(self, origin):
        """Ask through the public name whether it leads to this very server."""
        where = urlsplit(origin)
        conn = http.client.HTTPSConnection(where.hostname, where.port, timeout=8)
        try:
            conn.request("GET", "/api/v1/status", headers={"X-Harbor-Probe": self.app.config["PROBE"]})
            reply = conn.getresponse()
            return (
                reply.status == 200
                and reply.getheader("X-Harbor-Instance") == self.app.config["INSTANCE"]
            )
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()


class Private(Away):
    """The whole dashboard, for iPhones and PCs signed in to the owner's Tailscale.

    Nobody outside that private network can open this address.
    """

    key, label = "private", "Private access"
    command, port = "serve", 443

    def start(self):
        # An address set by hand is monitored, never replaced.
        if not self.app.config["EXTERNAL_URL"]:
            super().start()

    def listen(self):
        return None, self.app.config["LOCAL_PORT"]

    def origin(self, name):
        return "https://" + name.lower()

    def opening(self, origin):
        if self.lived and not self.app.extensions["compute"].state["care"]:
            raise Trouble("The connection was lost. Automatic recovery is off.", True)
        self.app.config["PROBE_URL"] = origin

    def opened_up(self, origin):
        self.app.config.update(PRIVATE_URL=origin, PROBE_URL="")
        network.update(self.app, network.state("Connected", checked=int(time.time())))

    def shut(self, why=""):
        self.app.config.update(PRIVATE_URL="", PROBE_URL="")
        network.update(self.app, network.state(why or "Local only", bool(why)))

    def probe(self, origin):
        return network.probe(origin, self.app.config["INSTANCE"])
