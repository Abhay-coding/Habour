"""Pair phones with one code in real browsers. Run with python -m tests.browser.phone"""

import os
import subprocess
import tempfile
import threading
from pathlib import Path

from waitress import create_server

from harbor import server

with tempfile.TemporaryDirectory() as directory:
    os.environ.pop("HARBOR_URL", None)
    os.environ.pop("HARBOR_MOUNT", None)
    app = server.create_app(Path(directory) / "home")
    app.config["PRIVATE_URL"] = "https://den.tail1.ts.net"
    link = Path(directory) / "link"
    make = server.segno.make

    def record(raw):
        if "/#pair/" in raw:
            link.write_text(raw)
        return make(raw)

    server.segno.make = record
    http = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=http.run, daemon=True).start()
    try:
        for published in ("", "https://github.com/Abhay-coding/Habour/releases/download/v0/Harbor.apk"):
            app.extensions["phone_release"].url = published or None
            subprocess.run(
                ["node", str(Path(__file__).with_name("phone.cjs"))],
                check=True,
                timeout=120,
                env=dict(
                    os.environ,
                    PORT=str(http.effective_port),
                    LINK=str(link),
                    APP=published,
                    TEST_SETUP_CODE=app.config["SETUP_CODE"],
                ),
            )
    finally:
        app.extensions["compute"].db.close()
