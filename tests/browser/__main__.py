import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from waitress import create_server

from harbor import restore
from harbor.server import create_app
from harbor.transfer import transfer

with tempfile.TemporaryDirectory() as directory:
    os.environ.pop("HARBOR_URL", None)
    os.environ.pop("HARBOR_MOUNT", None)
    app = create_app(directory)
    app.config["PRIVATE_URL"]="https://harbor.example"
    media = shutil.which("ffmpeg") and shutil.which("ffprobe")
    if media:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=240x160:rate=12",
                "-t",
                "2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(Path(directory) / "Library" / "sample.mp4"),
            ],
            check=True,
        )
    # A private disposable kit exercises the browser without real backup credentials.
    source = Path(directory) / "mock-source"
    (source / "Library").mkdir(parents=True)
    (source / "state.json").write_text("{}")
    (source / "Library" / "holiday.jpg").write_bytes(b"sample")
    restore.snapshots = lambda: [
        dict(id="a" * 64, hostname="Studio", time="2026-01-01T12:00:00Z")
    ]
    restore.restore = lambda snapshot, stage: transfer("backup", source, stage / "kit")
    wizard = restore.wizard(Path(directory) / "clean", "test-only", directory)
    local = create_server(wizard, host="127.0.0.1", port=0)
    threading.Thread(target=local.run, daemon=True).start()
    http = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=http.run, daemon=True).start()
    try:
        subprocess.run(
            ["node", str(Path(__file__).with_name("check.cjs"))],
            check=True,
            env=dict(
                os.environ,
                PORT=str(http.effective_port),
                WIZARD_PORT=str(local.effective_port),
                TEST_SETUP_CODE=app.config["SETUP_CODE"],
                TEST_PLAY="yes" if media else "",
            ),
        )
    finally:
        app.extensions["compute"].db.close()
