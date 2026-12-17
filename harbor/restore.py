"""Local recovery wizard. Keep repository credentials outside the dashboard."""

import argparse
import os
import secrets
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from flask import Flask, abort, jsonify, request
from waitress import serve
from werkzeug.exceptions import HTTPException

from harbor.backup import restore, snapshots
from harbor.transfer import transfer


def wizard(destination, secret, work):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 4096
    lock = threading.Lock()
    session = {}
    deadline = time.monotonic() + 3600

    @app.before_request
    def protect():
        if request.host.split(":")[0] != "127.0.0.1":
            abort(403)
        if request.method == "POST":
            if time.monotonic() >= deadline or not secrets.compare_digest(
                request.headers.get("X-Recovery", "").encode(), secret.encode()
            ):
                abort(
                    403,
                    "Reopen the private link from your terminal or restart the wizard.",
                )
            if request.headers.get("Origin") not in (
                None,
                request.host_url.rstrip("/"),
            ):
                abort(403)

    @app.after_request
    def private(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
                "X-Content-Type-Options": "nosniff",
            }
        )
        return response

    @app.errorhandler(HTTPException)
    def error(exc):
        return jsonify(error=exc.description), exc.code

    @app.get("/")
    def index():
        return app.send_static_file("restore.html")

    @app.post("/recover/<operation>")
    def recover(operation):
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        if not lock.acquire(blocking=False):
            abort(409, "Verification is still running.")
        try:
            if destination.exists() or destination.is_symlink():
                abort(409, "Destination already exists. Restart with a new directory.")
            if operation == "list":
                rows = [
                    {k: s[k] for k in ("id", "time", "hostname")} for s in snapshots()
                ]
                return jsonify(snapshots=rows, destination=str(destination))
            if operation == "preview":
                snapshot = data.get("id")
                if not isinstance(snapshot, str) or not any(
                    s["id"] == snapshot for s in snapshots()
                ):
                    abort(404, "Snapshot unavailable. Refresh the list.")
                previous = session.pop("stage", None)
                session.clear()
                if previous:
                    previous.cleanup()
                stage = tempfile.TemporaryDirectory(dir=work)
                session["stage"] = stage
                meta = restore(snapshot, Path(stage.name))
                files = [
                    p[8:]
                    for p in meta["files"]
                    if p.startswith("Library/") and not p.endswith("/")
                ]
                ticket = secrets.token_urlsafe(32)
                session.update(ticket=ticket, snapshot=snapshot)
                return jsonify(
                    ticket=ticket,
                    count=len(files),
                    files=files[:100],
                    apps=list(meta["apps"]),
                )
            if operation == "apply":
                if (
                    not session.get("ticket")
                    or session["ticket"] != data.get("ticket")
                    or session["snapshot"] != data.get("id")
                ):
                    abort(409, "Verify this snapshot before restoring.")
                del session["ticket"]
                stage = session.pop("stage")
                try:
                    transfer("restore", destination, Path(stage.name) / "kit")
                finally:
                    stage.cleanup()
                return jsonify(destination=str(destination))
            abort(404)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            abort(
                409,
                "Could not verify or copy this backup. Check repository access, integrity and disk space.",
            )
        finally:
            lock.release()

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    if (
        args.destination.is_symlink()
        or args.destination.exists()
        or not args.destination.parent.is_dir()
    ):
        parser.error("Choose a new directory under an existing parent")
    if os.name == "posix":
        os.umask(0o077)
    secret = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as work:
        app = wizard(args.destination.resolve(), secret, work)
        print(
            f"Private recovery link (one hour) http://127.0.0.1:{args.port}/#{secret}",
            flush=True,
        )
        serve(app, host="127.0.0.1", port=args.port, max_request_body_size=4096)


if __name__ == "__main__":
    main()
