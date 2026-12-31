import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from waitress import create_server

from harbor import network, restore
from harbor.server import create_app
from harbor.transfer import transfer
from tests.browser.sample import fill

with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as peer:
    os.environ.pop("HARBOR_URL", None)
    os.environ.pop("HARBOR_MOUNT", None)
    os.environ.pop("HARBOR_DOCKER", None)
    which = shutil.which
    shutil.which = lambda name, *args, **kw: None if name == "docker" else which(name, *args, **kw)
    os.environ["HARBOR_SYNC_PEERS"] = json.dumps({"Test peer": str(Path(peer).resolve())})
    app = create_app(directory)
    app.config["PRIVATE_URL"]="https://harbor.example"
    phone_check_results = iter([False])
    network.probe = lambda origin, instance: next(phone_check_results, True)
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
    # A second server with months of readings shows the full Autonomy page.
    filled = Path(directory) / "filled"
    rich = create_app(filled)
    client = rich.test_client()
    client.environ_base["HTTP_X_HARBOR"] = "1"
    client.post(
        "/api/v1/setup",
        json=dict(
            name="Tester", password="test-only-password", code=rich.config["SETUP_CODE"]
        ),
    )
    fill(rich, filled)
    sample = Path(directory) / "autonomy.json"
    sample.write_text(json.dumps(client.get("/api/v1/autonomy").json), "utf8")
    http = create_server(app, host="127.0.0.1", port=0)
    app.config["LOCAL_PORT"] = http.effective_port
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
                AUTONOMY_SAMPLE=str(sample),
                TEST_PLAY="yes" if media else "",
            ),
        )
    finally:
        app.extensions["compute"].db.close()
        rich.extensions["compute"].db.close()
