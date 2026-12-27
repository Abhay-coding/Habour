"""Pair over Wi-Fi and set up outside access in a real browser. Run with python -m tests.browser.wifi"""

import os
import subprocess
import tempfile
import threading
from pathlib import Path

from waitress import create_server

from harbor import server, wifi
from tests.test_away import Fake
from tests.test_one_app import Controls

HOME = dict(id="{a}", name="Sample Home 5G", alias="Wi-Fi", address="127.0.0.1", gateway="127.0.0.1")

with tempfile.TemporaryDirectory() as directory:
    os.environ.pop("HARBOR_URL", None)
    os.environ.pop("HARBOR_MOUNT", None)
    app = server.create_app(Path(directory) / "home")
    link = Path(directory) / "link"
    make = server.segno.make

    def record(raw):
        link.write_text(raw)
        return make(raw)

    server.segno.make = record
    home, outside = app.extensions["wifi"], app.extensions["away"]
    home.port, home.look, home.mark = 0, lambda: HOME, lambda network: ("same", "router")
    # The second answer about the firewall says that Windows blocks Harbor.
    asked = []
    wifi.powershell = lambda *a, **k: asked.append(1) or ([0] if len(asked) > 1 else [])
    outside.tool, outside.offered, outside.pause = Fake(installed=False), True, 0.2
    outside.show = lambda url: None
    outside.probe = lambda origin: (Path(directory) / "agreed").exists()
    outside.tool.funnel = "print('https://login.tailscale.com/f/funnel?node=n1')"
    inner = app.extensions["private"]
    app.config["EXTERNAL_URL"] = ""
    inner.tool, inner.offered, inner.pause = Fake(), True, 0.2
    inner.show = lambda url: None
    inner.probe = lambda origin: (Path(directory) / "https").exists()
    inner.tool.start, begin = lambda *a: begin("funnel", *a[1:]), inner.tool.start
    inner.tool.funnel = "print('https://login.tailscale.com/f/serve?node=n1')"
    app.extensions["desktop"] = Controls()
    http = create_server(app, host="127.0.0.1", port=0, threads=8)
    threading.Thread(target=http.run, daemon=True).start()
    home.start()

    def signed_in():
        while not (Path(directory) / "signed").exists():
            if stop.wait(0.1):
                return
        outside.tool.backend = "Running"

    stop = threading.Event()
    threading.Thread(target=signed_in, daemon=True).start()
    try:
        subprocess.run(
            ["node", str(Path(__file__).with_name("wifi.cjs"))],
            check=True,
            timeout=120,
            env=dict(
                os.environ,
                PORT=str(http.effective_port),
                LINK=str(link),
                FOLDER=directory,
                NODE_TLS_REJECT_UNAUTHORIZED="0",
                TEST_SETUP_CODE=app.config["SETUP_CODE"],
            ),
        )
    finally:
        stop.set()
        outside.close()
        inner.close()
        home.close()
        app.extensions["compute"].db.close()
