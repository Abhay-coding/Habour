"""Windows desktop entry point. All server state lives outside the bundle."""

import ctypes
import http.client
import json
import os
import platform
import queue
import re
import shutil
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from ctypes import wintypes
from pathlib import Path
from tkinter import messagebox

from waitress import create_server

from harbor import VERSION, presence, probe, startup, tray, watchdog, window
from harbor.server import create_app
from harbor.updates import RESTART
from harbor.worker import Denied, Worker, keep_working

BG = "#101516"
PANEL = "#20292b"
TEXT = "#f2f8f6"
MUTED = "#b4c3c4"
MINT = "#74e6be"
# Every way to reach this PC from another device.
REACH = ("wifi", "away", "private")
FORM_OPEN = 5 * 60 * 1000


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


def running(port):
    """Tell whether a Harbor already answers here, and whether it has a window of its own."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/api/v1/status")
        found = json.loads(conn.getresponse().read(4096))
        if type(found.get("setup")) is bool:
            return "one" if found.get("desktop") else "old"
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return None


class Controls:
    """What the dashboard may ask of this app. Called from web threads."""

    def __init__(self, desktop):
        self.desktop = desktop
        self.jobs = queue.SimpleQueue()

    def ask(self, job):
        """Hand work to the window thread, the only one that may show windows."""
        self.jobs.put(job)

    def folder(self):
        os.startfile(self.desktop.home)

    def status(self):
        return dict(folder=str(self.desktop.home), **self.sign_in())

    def sign_in(self):
        if not getattr(sys, "frozen", False):
            return dict(startup=None, note="Available in the packaged app.")
        import winreg

        try:
            command = startup.command(sys.executable)
            return dict(startup=startup.registered(winreg, command), note="")
        except ValueError as exc:
            return dict(startup=None, note=str(exc))
        except OSError:
            return dict(startup=None, note="Windows startup settings unavailable.")

    def startup(self, wanted):
        if not getattr(sys, "frozen", False):
            raise ValueError("Available in the packaged app.")
        import winreg

        if wanted and not standard_install():
            raise ValueError(
                "Sign-in startup requires the default local data folder, port and network settings."
            )
        startup.configure(winreg, startup.command(sys.executable), wanted)


class Desktop:
    def __init__(self, root, marker=None):
        self.login = "--login" in sys.argv
        self.marker = marker
        self.restarting = marker is not None and marker.name != "0"
        self.updated = marker is not None and marker.name.startswith("update-")
        self.code = 0
        self.root = root
        self.app = None
        self.http = None
        self.tray = None
        self.form = None
        self.controls = Controls(self)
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
            found = running(int(os.getenv("PORT", "8787")))
            if found == "one":
                # Opening Harbor again just brings its window back.
                if "--no-browser" not in sys.argv:
                    window.show(f"http://127.0.0.1:{os.getenv('PORT', '8787')}/")
                raise SystemExit(0)
            messagebox.showerror(
                "Harbor is already open" if found else "Cannot start Harbor",
                "An older version is still running. Choose “Stop server and exit” in its small window, then open this one again."
                if found
                else "Check whether Harbor is already running or its data folder is unavailable.",
            )
            raise SystemExit(0)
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
        self.app.config["LOCAL_PORT"] = self.port
        if "--self-test" not in sys.argv:
            self.app.extensions["desktop"] = self.controls
            for name in REACH:
                self.app.extensions[name].start()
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
            if getattr(sys, "frozen", False):
                self.app.config["RESTART"] = lambda: self.root.after(0, self.update)
                self.app.config["PROGRAM"] = sys.executable
            if self.restarting:
                watchdog.record(
                    self.home,
                    "Server reopened after an update attempt"
                    if self.updated
                    else "Server restarted · local dashboard verified",
                )
        self.title(
            "Server running"
            if self.updated or not self.restarting
            else "Server recovered"
        )
        self.label(f"Local dashboard  ·  127.0.0.1:{self.port}", 11, MINT)
        self.button("Open dashboard", self.open_dashboard, True)
        self.button("Open data folder", lambda: os.startfile(self.home))
        self.info = self.label("Keep this window open while you use Harbor.")
        self.forgot = self.button("Forgot password", self.forgot_password)
        self.button("Stop Harbor", self.close)
        if "--self-test" in sys.argv:
            return
        self.root.after(100, self.listen)
        # The window stays only if Windows has no place for the icon.
        if self.add_tray():
            self.root.withdraw()
        elif self.login:
            self.root.iconify()
        if not self.login and "--no-browser" not in sys.argv:
            self.open_dashboard()

    def add_tray(self):
        image = Path(sys._MEIPASS) / "Harbor.ico" if getattr(sys, "frozen", False) else None
        self.tray = tray.Tray(
            "Harbor is running",
            image,
            [("open", "Open Harbor"), ("forgot", "Forgot password"), ("quit", "Stop Harbor")],
            self.controls.ask,
        )
        return self.tray.start()

    def listen(self):
        """Do what the dashboard or the icon asked for."""
        while not self.controls.jobs.empty():
            job = self.controls.jobs.get()
            if job == "stop":
                # The dashboard has asked already, and needs a moment to answer.
                self.root.after(500, self.shut_down)
            elif job == "quit":
                self.close()
            elif job == "forgot":
                self.forgot_password()
            elif job == "open":
                self.open_dashboard()
        try:
            self.root.after(100, self.listen)
        except tk.TclError:
            pass  # Closed by one of the jobs above.

    def update(self):
        """Hand over to the launcher, which replaces the package and starts it."""
        self.code = RESTART
        self.leave()
        self.http.close()
        self.root.destroy()

    def heartbeat(self):
        try:
            os.utime(self.marker)
        except OSError:
            self.info.config(
                text="Watchdog heartbeat unavailable. Restart Harbor to restore protection."
            )
            return
        self.root.after(5000, self.heartbeat)

    def open_dashboard(self):
        window.show(server_link(self.app, self.port))

    def forgot_password(self):
        """Let the person at this PC choose a new owner password."""
        if "#setup/" in server_link(self.app, self.port):
            messagebox.showinfo("Forgot password", "Create your owner account in Harbor first.")
            return
        if self.form and self.form.winfo_exists():
            self.form.lift()
            return
        box = self.form = tk.Toplevel(self.root, bg=BG, padx=28, pady=24)
        box.title("Forgot password")
        box.resizable(False, False)
        # Opened from a browser, so Windows would otherwise put it behind.
        box.attributes("-topmost", True)
        self.line(box, "Windows will ask who you are first.", TEXT, 13)
        self.line(box, "Use the password or PIN you sign in to this PC with.")
        self.press(box, "Cancel", box.destroy)
        box.update_idletasks()
        across = (box.winfo_screenwidth() - box.winfo_reqwidth()) // 2
        box.geometry(f"+{across}+{box.winfo_screenheight() // 5}")
        box.lift()
        box.focus_force()
        box.update()
        user = ctypes.WinDLL("user32")
        user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user.GetAncestor.restype = wintypes.HWND
        handle = user.GetAncestor(box.winfo_id(), 2)
        answers = []

        def ask():
            # A Windows dialog must not run inside a Tk callback.
            try:
                allowed = presence.confirm(
                    handle, "Confirm it’s you to choose a new Harbor password."
                )
                problem = None
            except presence.Refused as exc:
                allowed, problem = False, str(exc)
            except Exception:
                allowed = False
                problem = "Windows could not check who you are. Nothing was changed."
            answers.append((allowed, problem))

        def answered():
            if not box.winfo_exists():
                return
            if not answers:
                box.after(100, answered)
                return
            allowed, problem = answers[0]
            if allowed is True:
                self.new_password(box)
            elif problem:
                self.clear(box)
                self.line(box, "Your password was not changed.", TEXT, 13)
                self.line(box, problem)
                self.press(box, "Close", box.destroy, True)
            else:
                box.destroy()

        threading.Thread(target=ask, daemon=True).start()
        answered()

    def clear(self, box):
        for child in box.winfo_children():
            child.destroy()

    def line(self, box, text, color=MUTED, size=11):
        label = tk.Label(
            box,
            text=text,
            bg=BG,
            fg=color,
            justify="left",
            wraplength=400,
            font=("Segoe UI", size),
        )
        label.pack(anchor="w", pady=(0, 8))
        return label

    def field(self, box, **options):
        entry = tk.Entry(
            box,
            width=40,
            bg=PANEL,
            fg=TEXT,
            insertbackground=TEXT,
            readonlybackground=PANEL,
            relief="flat",
            font=("Segoe UI", 12),
            **options,
        )
        entry.pack(fill="x", ipady=7, pady=(0, 12))
        return entry

    def press(self, box, text, command, primary=False):
        tk.Button(
            box,
            text=text,
            command=command,
            bg=MINT if primary else PANEL,
            fg=BG if primary else TEXT,
            relief="flat",
            cursor="hand2",
            pady=8,
            font=("Segoe UI", 11, "bold"),
        ).pack(fill="x", pady=(0, 8))

    def new_password(self, box):
        self.clear(box)
        box.title("Choose a new password")
        # An unlocked form must not wait for the next person.
        timer = box.after(FORM_OPEN, box.destroy)
        self.line(
            box,
            "Your files, settings and household accounts stay. Every phone and "
            "browser is signed out, and shared links and worker PCs are removed.",
        )
        self.line(box, "New password · 12+ characters", TEXT)
        first = self.field(box, show="•")
        self.line(box, "Type it again", TEXT)
        second = self.field(box, show="•")
        note = self.line(box, "", "#ffb4a9")

        def save(_=None):
            if first.get() != second.get():
                note.config(text="The two passwords are different.")
                return
            try:
                key = self.app.extensions["reset_password"](first.get())
            except ValueError as exc:
                note.config(text=str(exc))
                return
            except OSError:
                note.config(
                    text="Harbor could not save this. Your old password still works. Check free space."
                )
                return
            # The key is shown only once, so this screen stays until it is closed.
            box.after_cancel(timer)
            self.show_key(box, key)

        self.press(box, "Set new password", save, True)
        self.press(box, "Cancel", box.destroy)
        first.bind("<Return>", lambda _: second.focus_set())
        second.bind("<Return>", save)
        first.focus_force()

    def show_key(self, box, key):
        self.clear(box)
        box.title("Save your recovery key")
        self.line(box, "Your new password is set.", MINT, 13)
        self.line(
            box,
            "Store this recovery key somewhere other than this PC. It is shown "
            "only once, and the old key no longer works.",
        )
        shown = self.field(box)
        shown.insert(0, key)
        shown.config(state="readonly")

        def copy():
            box.clipboard_clear()
            box.clipboard_append(key)
            state.config(text="Copied. Paste it somewhere safe now.")

        self.press(box, "Copy key", copy)
        state = self.line(box, "")
        self.press(box, "I’ve saved it", box.destroy, True)

    def leave(self):
        """Close the ways in from outside. The owner's choices stay for next time."""
        if self.app:
            for name in REACH:
                self.app.extensions[name].close()
        if self.tray:
            self.tray.close()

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

            def show(ok):
                text = (
                    f"Connected to {client.url.hostname} · Keep this window open."
                    if ok
                    else "The last check or video did not finish. Trying again…"
                )
                self.root.after(0, lambda: status.config(text=text))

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
                    keep_working(client, self.worker_stop, show)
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
            "Your phones and other devices can’t reach it until you open Harbor again.",
        ):
            return
        self.shut_down()

    def shut_down(self):
        if self.marker and self.http:
            self.marker.unlink(missing_ok=True)
        self.worker_stop.set()
        self.leave()
        if self.http:
            self.http.close()
        self.root.destroy()


def check_wifi(folder):
    """Prove that the package can encrypt a phone connection."""
    import ssl

    from harbor.wifi import Listener

    def hello(environ, start):
        start("200 OK", [("Content-Type", "text/plain"), ("Content-Length", "2")])
        return [b"ok"]

    listener = Listener(hello, "127.0.0.1", 0, folder)
    try:
        conn = http.client.HTTPSConnection(
            "127.0.0.1",
            listener.port,
            timeout=8,
            context=ssl._create_unverified_context(),
        )
        conn.request("GET", "/")
        if conn.getresponse().read() != b"ok":
            raise RuntimeError("Wi-Fi listener failed")
        conn.close()
    finally:
        listener.close()


def main():
    if "--verify-due" in sys.argv:
        from harbor.backup import scheduled

        scheduled(data_home())
        return
    if "--login" in sys.argv and (
        not standard_install() or not startup.recoverable(data_home())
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
            check_wifi(tmp)
            if "#setup" in server_link(app, desktop.port):
                raise RuntimeError("Setup did not persist")
            probe.observe(desktop.port, 4, 2, monitor="required")
            desktop.http.close()
            app.extensions["compute"].db.close()
            desktop.guard.close()
        root.destroy()
        return
    marker = Path(sys.argv[sys.argv.index("--desktop-child") + 1])
    # A home server opens straight to its dashboard. Only a new PC is asked.
    server = "--server" in sys.argv or "--login" in sys.argv or startup.recoverable(data_home())
    if server:
        root.withdraw()
    desktop = Desktop(root, marker)
    if server:
        desktop.start()
    elif desktop.credentials.exists():
        desktop.worker()
    root.mainloop()
    raise SystemExit(desktop.code)


if __name__ == "__main__":
    main()
