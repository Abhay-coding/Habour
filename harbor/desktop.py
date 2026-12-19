"""Windows desktop entry point. All server state lives outside the bundle."""

import http.client
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox

from waitress import create_server

from harbor import startup, watchdog
from harbor.server import create_app
from harbor.worker import Denied, Worker

VERSION = "0.2.6-preview"
BG = "#101516"
PANEL = "#20292b"
TEXT = "#f2f8f6"
MUTED = "#b4c3c4"
MINT = "#74e6be"


def invitation(text):
    match = re.fullmatch(
        r"(https://[A-Za-z0-9.-]+(?::[0-9]+)?)/#worker/([A-Za-z0-9_-]{32})",
        text.strip(),
    )
    if not match:
        raise ValueError("Copy the complete invitation from Devices → Pair worker.")
    return match.groups()


def data_home():
    return Path(
        os.environ.get("HARBOR_HOME")
        or Path(os.environ["LOCALAPPDATA"]) / "Harbor" / "Data"
    ).resolve()


def standard_install():
    return (
        data_home() == (Path(os.environ["LOCALAPPDATA"]) / "Harbor" / "Data").resolve()
        and os.getenv("PORT", "8787") == "8787"
        and not os.getenv("HARBOR_URL")
        and not os.getenv("HARBOR_MOUNT")
    )


def server_link(app, port):
    url = f"http://127.0.0.1:{port}/"
    if app.test_client().get("/api/v1/status").json["setup"]:
        url += "#setup/" + app.config["SETUP_CODE"]
    return url


def tailscale_info(exe):
    def query(*args):
        result = subprocess.run(
            [exe, *args, "--json"],
            capture_output=True,
            check=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return json.loads(result.stdout or b"{}")

    status = query("status")
    if status.get("BackendState") != "Running":
        raise ValueError("Sign in to Tailscale on both devices and try again.")
    name = status.get("Self", {}).get("DNSName", "").rstrip(".")
    if not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", name, re.I):
        raise ValueError("Enable MagicDNS and HTTPS in your Tailscale network.")
    routes = query("serve", "status") or {}
    if "443" in routes.get("TCP", {}) or any(routes.get("AllowFunnel", {}).values()):
        raise ValueError(
            "Port 443 is already configured. Existing routes were left unchanged."
        )
    return "https://" + name


class Desktop:
    def __init__(self, root, marker=None):
        self.login = "--login" in sys.argv
        self.marker = marker
        self.restarting = marker is not None and marker.name != "0"
        self.root = root
        self.app = None
        self.proxy = None
        self.http = None
        self.worker_stop = threading.Event()
        self.home = data_home()
        self.credentials = (
            self.home.parent / "worker-credentials.json"
            if not os.getenv("HARBOR_HOME")
            else self.home / "worker-credentials.json"
        )
        root.title("Harbor")
        if getattr(sys, "frozen", False):
            root.iconbitmap(str(Path(sys._MEIPASS) / "Harbor.ico"))
        root.configure(bg=BG)
        root.geometry("510x620")
        root.minsize(480, 600)
        root.protocol("WM_DELETE_WINDOW", self.close)
        logo = tk.Canvas(root, width=34, height=34, bg=BG, highlightthickness=0)
        logo.place(x=30, y=26)
        for points in [
            (1, 24, 17, 1, 17, 24),
            (20, 7, 20, 24, 34, 24),
            (1, 27, 34, 27, 29, 33, 6, 33),
        ]:
            logo.create_polygon(*points, fill=MINT)
        tk.Label(
            root, text="Harbor", bg=BG, fg=TEXT, font=("Segoe UI", 17, "bold")
        ).place(x=73, y=22)
        tk.Label(
            root, text="v" + VERSION, bg=BG, fg=MUTED, font=("Segoe UI", 10)
        ).place(relx=1, x=-32, y=32, anchor="ne")
        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=32, pady=(83, 22))
        self.welcome()

    def label(self, text, size=11, color=MUTED):
        widget = tk.Label(
            self.body,
            text=text,
            fg=color,
            bg=BG,
            justify="left",
            wraplength=425,
            font=("Segoe UI", size, "bold" if size >= 16 else "normal"),
        )
        widget.pack(anchor="w", pady=(0, 12))
        return widget

    def button(self, text, command, primary=False):
        widget = tk.Button(
            self.body,
            text=text,
            command=command,
            bg=MINT if primary else PANEL,
            fg=BG if primary else TEXT,
            relief="flat",
            activebackground="#aceedb",
            activeforeground=BG,
            cursor="hand2",
            pady=9,
            font=("Segoe UI", 11, "bold"),
        )
        widget.pack(fill="x", pady=(0, 10))
        return widget

    def title(self, text):
        for child in self.body.winfo_children():
            child.destroy()
        self.label(text, 19, TEXT)

    def welcome(self):
        self.title("What will this PC do?")
        self.label(
            "Run your home server here, or help another Harbor server process videos."
        )
        self.button("Start my server", self.start, True)
        self.button("Join as worker", self.worker)
        self.label(
            "No administrator access needed. Your files and settings stay on this PC."
        )

    def start(self):
        import msvcrt

        try:
            self.home.mkdir(parents=True, exist_ok=True)
            guard = (self.home / "desktop.lock").open("a+b")
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            self.guard = guard
        except OSError:
            if self.restarting or self.login:
                raise SystemExit(1)
            messagebox.showerror(
                "Cannot start Harbor",
                "Check whether Harbor is already running or its data folder is unavailable.",
            )
            return
        try:
            os.environ["HARBOR_HOME"] = str(self.home)
            self.app = create_app()
            self.http = create_server(
                self.app,
                host="127.0.0.1",
                port=int(os.getenv("PORT", "8787")),
                max_request_body_size=1024**3,
            )
        except Exception as exc:
            if self.restarting or self.login:
                raise SystemExit(1)
            messagebox.showerror(
                "Harbor could not start",
                f"Check the data folder and port 8787.\n{self.home}\n{type(exc).__name__}",
            )
            self.root.destroy()
            return
        threading.Thread(target=self.http.run, daemon=True).start()
        self.port = self.http.effective_port
        if self.marker:
            if not watchdog.healthy(self.port):
                self.http.close()
                if not self.restarting and not self.login:
                    messagebox.showerror(
                        "Startup check failed",
                        "The local dashboard did not respond. Please start Harbor again.",
                    )
                raise SystemExit(1)
            with self.marker.open("x", encoding="ascii") as stream:
                stream.write(str(self.port))
            self.root.after(5000, self.heartbeat)
            self.app.config["WATCHDOG"] = True
            if self.restarting:
                watchdog.record(
                    self.home, "Server restarted · local dashboard verified"
                )
        self.title("Server recovered" if self.restarting else "Server running")
        self.label(f"Local dashboard  ·  127.0.0.1:{self.port}", 11, MINT)
        self.button("Open dashboard", self.open_dashboard, True)
        self.button("Open data folder", lambda: os.startfile(self.home))
        self.connect = self.button("Enable private pairing", self.pair)
        self.info = self.label(
            "Local dashboard verified. Recheck private access before connecting other devices."
            if self.restarting
            else "Keep this window open. Finish setup in your browser, then enable pairing to connect a phone or another PC."
        )
        if getattr(sys, "frozen", False) and "--self-test" not in sys.argv:
            self.login_control()
        self.button("Stop server and exit", self.close)
        if self.login:
            self.root.iconify()
        elif "--no-browser" not in sys.argv and "--self-test" not in sys.argv:
            self.open_dashboard()

    def heartbeat(self):
        try:
            os.utime(self.marker)
        except OSError:
            self.info.config(
                text="Watchdog heartbeat unavailable. Restart Harbor to restore protection."
            )
            return
        self.root.after(5000, self.heartbeat)

    def login_control(self):
        import winreg

        try:
            command = startup.command(sys.executable)
            checked = tk.BooleanVar(value=startup.registered(winreg, command))
        except (OSError, ValueError) as exc:
            self.label(
                str(exc)
                if isinstance(exc, ValueError)
                else "Windows startup settings unavailable."
            )
            return

        def change():
            wanted = checked.get()
            try:
                if wanted and not startup.configured(self.home):
                    raise ValueError(
                        "Finish owner setup first, then enable sign-in startup."
                    )
                if wanted and not standard_install():
                    raise ValueError(
                        "Sign-in startup requires the default local data folder, port and network settings."
                    )
                startup.configure(winreg, command, wanted)
            except (OSError, ValueError) as exc:
                checked.set(not wanted)
                messagebox.showerror(
                    "Windows startup",
                    str(exc)
                    if isinstance(exc, ValueError)
                    else "Windows could not change this startup setting.",
                )

        tk.Checkbutton(
            self.body,
            text="Start Harbor at Windows sign-in",
            variable=checked,
            command=change,
            bg=BG,
            fg=TEXT,
            selectcolor=PANEL,
            activebackground=BG,
            activeforeground=MINT,
            font=("Segoe UI", 11),
        ).pack(anchor="w", pady=(0, 10))

    def open_dashboard(self):
        webbrowser.open(server_link(self.app, self.port))

    def pair(self):
        if self.proxy:
            self.stop_proxy()
            return
        if self.app.config["PRIVATE_URL"]:
            self.info.config(
                text="Use Devices → Pair phone or Pair worker in the dashboard."
            )
            return
        if "#setup/" in server_link(self.app, self.port):
            self.info.config(text="Create your owner account in the dashboard first.")
            return
        exe = Path(os.environ["ProgramFiles"]) / "Tailscale" / "tailscale.exe"
        if not exe.is_file():
            if messagebox.askyesno(
                "Connect privately",
                "Install Tailscale on both devices and sign in to the same private network. Open the official download page?",
            ):
                webbrowser.open("https://tailscale.com/download")
            return
        if not messagebox.askokcancel(
            "Enable private pairing",
            "Allow devices permitted on your Tailscale network to reach the Harbor sign-in page while this server runs? Only pair devices you trust.",
        ):
            return
        self.connect.config(state="disabled")
        self.info.config(text="Checking Tailscale and private HTTPS…")

        def start_proxy():
            try:
                origin = tailscale_info(str(exe))
                self.root.after(0, self.enable_proxy, str(exe), origin)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                self.root.after(
                    0,
                    self.proxy_error,
                    str(e)
                    if type(e) is ValueError
                    else "Check Tailscale sign-in and HTTPS settings.",
                )

        threading.Thread(target=start_proxy, daemon=True).start()

    def proxy_error(self, message):
        self.connect.config(state="normal")
        self.info.config(text=message)

    def enable_proxy(self, exe, origin):
        self.app.config["PROBE_URL"] = origin
        try:
            process = subprocess.Popen(
                [exe, "serve", "--https=443", f"http://127.0.0.1:{self.port}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            self.app.config["PROBE_URL"] = ""
            self.proxy_error("Unable to start Tailscale Serve.")
            return
        self.proxy = process
        self.connect.config(text="Disable private access", state="normal")
        self.info.config(
            text="Checking the private address. Enable HTTPS and Serve in Tailscale if prompted."
        )

        def watch():
            if self.proxy is not process:
                return
            if process.poll() is not None:
                self.stop_proxy()
                self.proxy_error(
                    "Serve stopped. Check Tailscale permissions and HTTPS."
                )
                return
            self.root.after(2000, watch)

        def verify():
            for _ in range(12):
                time.sleep(1)
                if self.proxy is not process:
                    return
                conn = http.client.HTTPSConnection(origin[8:], timeout=3)
                try:
                    conn.request("GET", "/api/v1/status")
                    response = conn.getresponse()
                    if (
                        response.status == 200
                        and json.loads(response.read(4096)).get("setup") is False
                    ):
                        self.root.after(0, ready)
                        return
                except (OSError, http.client.HTTPException, ValueError, AttributeError):
                    pass
                finally:
                    conn.close()
            self.root.after(0, timeout)

        def ready():
            if self.proxy is process:
                self.app.config["PRIVATE_URL"] = origin
                self.app.config["PROBE_URL"] = ""
                self.info.config(
                    text="Private access ready. Open Devices → Pair phone or Pair worker in the dashboard."
                )

        def timeout():
            if self.proxy is process:
                self.stop_proxy()
                self.proxy_error(
                    "Cannot reach the private address. Enable HTTPS and Serve in Tailscale, then retry."
                )

        watch()
        threading.Thread(target=verify, daemon=True).start()

    def stop_proxy(self):
        if self.proxy:
            self.app.config["PROBE_URL"] = ""
            self.app.config["PRIVATE_URL"] = ""
            self.proxy.terminate()
            self.proxy.wait(timeout=5)
            self.proxy = None
            self.connect.config(text="Enable private pairing")
            self.info.config(text="Local access only. Remote connections are disabled.")

    def worker(self):
        self.title("Join as worker")
        self.label(
            "On the server, choose Devices → Pair worker. Paste the single-use invitation below."
        )
        entry = tk.Entry(self.body, font=("Segoe UI", 11), show="•")
        entry.pack(fill="x", ipady=8, pady=(0, 12))
        status = self.label(
            "FFmpeg found"
            if shutil.which("ffmpeg")
            else "Install FFmpeg on this PC before processing videos."
        )

        def connect():
            try:
                saved = self.credentials.exists()
                if saved:
                    config = json.loads(self.credentials.read_text())
                    client = Worker(**config)
                else:
                    url, code = invitation(entry.get())
                    client = Worker(url)
                if not messagebox.askokcancel(
                    "Connect to server",
                    "Accept video conversions from "
                    + client.url.hostname
                    + "? Connect only to a server you trust.",
                ):
                    return
            except (ValueError, OSError, TypeError):
                status.config(text="Check the invitation or saved connection.")
                return
            for child in self.body.winfo_children():
                if isinstance(child, tk.Button):
                    child.config(state="disabled")
            entry.delete(0, "end")
            status.config(text="Connecting…")

            def run():
                try:
                    if not saved:
                        result = client.call(
                            "pair", dict(code=code, name=platform.node())
                        )
                        self.credentials.parent.mkdir(parents=True, exist_ok=True)
                        client.token = result["token"]
                        with self.credentials.open("x") as stream:
                            json.dump(dict(url=url, token=client.token), stream)
                    while not self.worker_stop.is_set():
                        client.once()
                        self.root.after(
                            0,
                            lambda: status.config(
                                text="Connected to "
                                + client.url.hostname
                                + " · Keep this window open."
                            ),
                        )
                        self.worker_stop.wait(5)
                except (Denied, OSError, ValueError, http.client.HTTPException):
                    self.root.after(0, failed)

            def failed():
                messagebox.showerror(
                    "Connection stopped",
                    "Check the private network and use a fresh invitation if the server revoked this PC.",
                )
                self.worker()

            threading.Thread(target=run, daemon=True).start()

        if not shutil.which("ffmpeg"):
            self.button(
                "Get FFmpeg",
                lambda: webbrowser.open("https://ffmpeg.org/download.html"),
            )
        if self.credentials.exists():
            entry.pack_forget()

            def forget():
                if messagebox.askyesno(
                    "Forget server",
                    "Remove this PC’s saved connection? Also revoke this worker on the old server.",
                ):
                    self.credentials.unlink()
                    self.worker()

            self.button("Connect to saved server", connect, True)
            self.button("Forget server", forget)
        else:
            self.button("Connect", connect, True)
        self.button("Back", self.welcome)

    def close(self):
        if self.app and not messagebox.askyesno(
            "Stop Harbor?",
            "The server will go offline. Minimize this window to keep it running.",
        ):
            return
        if self.marker and self.http:
            self.marker.unlink(missing_ok=True)
        self.worker_stop.set()
        self.stop_proxy()
        if self.http:
            self.http.close()
        self.root.destroy()


def main():
    if "--login" in sys.argv and (
        not standard_install() or not startup.configured(data_home())
    ):
        return
    if "--desktop-child" not in sys.argv and "--self-test" not in sys.argv:
        raise SystemExit(watchdog.run(data_home()))
    root = tk.Tk()
    if "--self-test" in sys.argv:
        root.withdraw()
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(
                HARBOR_HOME=tmp,
                HARBOR_MOUNT="",
                HARBOR_URL="",
                PORT="0",
                HARBOR_DOCKER="0",
            )
            desktop = Desktop(root)
            desktop.worker()
            desktop.welcome()
            desktop.start()
            app = desktop.app
            conn = http.client.HTTPConnection("127.0.0.1", desktop.port, timeout=8)
            conn.request("GET", "/api/v1/status")
            if not json.loads(conn.getresponse().read())["setup"]:
                raise RuntimeError("First run failed")
            conn.close()
            c = app.test_client()
            c.environ_base["HTTP_X_HARBOR"] = "1"
            for path in (
                "/",
                "/static/app.js",
                "/static/ui.woff2",
                "/static/restore.html",
            ):
                with c.get(path) as response:
                    if response.status_code != 200:
                        raise RuntimeError(path)
            if (
                c.post(
                    "/api/v1/setup",
                    json=dict(
                        name="Test",
                        password="temporary password",
                        code=app.config["SETUP_CODE"],
                    ),
                ).status_code
                != 200
            ):
                raise RuntimeError("Setup failed")
            app.config["PRIVATE_URL"] = "https://test.invalid"
            if c.post("/api/v1/qr", json=dict(browser=True)).status_code != 200:
                raise RuntimeError("QR generation failed")
            if "#setup" in server_link(app, desktop.port):
                raise RuntimeError("Setup did not persist")
            desktop.http.close()
            app.extensions["compute"].db.close()
            desktop.guard.close()
        root.destroy()
        return
    marker = Path(sys.argv[sys.argv.index("--desktop-child") + 1])
    desktop = Desktop(root, marker)
    if "--server" in sys.argv or desktop.login:
        desktop.start()
    root.mainloop()


if __name__ == "__main__":
    main()
