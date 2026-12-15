"""Opt-in integration tests using only random, disposable Compose projects."""

import os
import socket
import subprocess
import time

import pytest
import yaml
from werkzeug.exceptions import HTTPException

from engine import Engine, docker

pytestmark = pytest.mark.skipif(
    os.getenv("HARBOR_TEST_DOCKER") != "1", reason="Needs isolated Docker engine"
)


@pytest.fixture
def engine(tmp_path):
    manager = Engine(tmp_path)
    manager.enabled = True
    try:
        yield manager
    finally:
        for folder in manager.root.glob("*/harbor-*"):
            subprocess.run(
                [
                    "docker",
                    "compose",
                    "-p",
                    folder.name,
                    "-f",
                    str(folder / "compose.json"),
                    "down",
                    "-v",
                ],
                check=True,
            )


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("app", ["navidrome", "database"])
def test_roundtrip(engine, app):
    config = engine.overview(True)["catalog"][app]
    config = config.replace("127.0.0.1:4533:", f"127.0.0.1:{free()}:").replace(
        "127.0.0.1:8088:", f"127.0.0.1:{free()}:"
    )

    def call(op, **kw):
        return engine.perform(dict(op=op, name=app, **kw), True)

    call("install", compose=config)

    def container():
        project = engine.overview(True)["projects"][0]
        return next(
            i["id"]
            for i in project["containers"]
            if ("music" if app == "navidrome" else "-db-") in i["name"]
        )

    cid = container()
    if app == "navidrome":
        docker("exec", cid, "touch", "/data/marker")
        engine.terminal = True
        assert "harbor" in call("terminal", id=cid, command="echo harbor")["output"]
        assert "output" in call("logs", id=cid)
        call("stop", id=cid)
        call("start", id=cid)
        call("restart", id=cid)
    else:
        for _ in range(30):
            try:
                docker(
                    "exec",
                    cid,
                    "psql",
                    "-U",
                    "postgres",
                    "-c",
                    "CREATE TABLE harbor_test(id int)",
                )
                break
            except HTTPException:
                time.sleep(1)
        else:
            pytest.fail("Database never started")
    saved = call("backup")["backup"]
    if app == "navidrome":
        docker("exec", cid, "rm", "/data/marker")
        bad = yaml.safe_load(config)
        bad["services"]["music"]["command"] = ["--invalid-harbor-test-flag"]
        bad["services"]["music"]["restart"] = "no"
        with pytest.raises(HTTPException):
            call("update", compose=yaml.safe_dump(bad))
        assert container() == cid
        assert docker("inspect", "--format", "{{.State.Running}}", cid) == "true"
    else:
        assert (engine.root / app / saved / "db.sql").stat().st_size > 0
    call("restore", backup=saved)
    if app == "navidrome":
        docker("exec", container(), "test", "-f", "/data/marker")
        call("update", compose=call("export")["compose"])
        docker("exec", container(), "test", "-f", "/data/marker")
    else:
        docker(
            "exec",
            container(),
            "psql",
            "-U",
            "postgres",
            "-c",
            "SELECT * FROM harbor_test",
        )
    call("uninstall")
    assert not engine.active(app)
