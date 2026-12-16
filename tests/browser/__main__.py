import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from waitress import create_server

from harbor.server import create_app

with tempfile.TemporaryDirectory() as directory:
    os.environ.pop("HARBOR_URL", None)
    os.environ.pop("HARBOR_MOUNT", None)
    app = create_app(directory)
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
    http = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=http.run, daemon=True).start()
    try:
        subprocess.run(
            ["node", str(Path(__file__).with_name("check.cjs"))],
            check=True,
            env=dict(
                os.environ,
                PORT=str(http.effective_port),
                TEST_SETUP_CODE=app.config["SETUP_CODE"],
                TEST_PLAY="yes" if media else "",
            ),
        )
    finally:
        app.extensions["compute"].db.close()
