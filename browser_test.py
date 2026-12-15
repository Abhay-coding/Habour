import os
import subprocess
import tempfile
import threading

from waitress import create_server

from server import create_app

with tempfile.TemporaryDirectory() as directory:
    os.environ.pop("HARBOR_URL", None)
    os.environ.pop("HARBOR_MOUNT", None)
    app = create_app(directory)
    http = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=http.run, daemon=True).start()
    subprocess.run(
        ["node", "check.cjs"],
        check=True,
        env=dict(
            os.environ,
            PORT=str(http.effective_port),
            TEST_SETUP_CODE=app.config["SETUP_CODE"],
        ),
    )
