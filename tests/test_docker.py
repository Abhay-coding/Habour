"""Opt-in integration tests using only random, disposable Compose projects."""

import json
import os
import secrets
import socket
import subprocess
import time

import pytest
import yaml
from werkzeug.exceptions import HTTPException

from harbor import recovery
from harbor.engine import Engine, docker
from harbor.transfer import transfer


def test_health_recovery(engine):
    name = "harbor-" + secrets.token_hex(8)
    folder = engine.root / "disposable" / name
    folder.mkdir(parents=True)
    (folder.parent / "current.json").write_text(json.dumps(name))
    (folder / "compose.json").write_text(
        json.dumps({"services": {"app": {"image": "alpine:3.22"}}})
    )
    cid = docker(
        "run",
        "-d",
        "--network",
        "none",
        "--label",
        "com.docker.compose.project=" + name,
        "--label",
        "com.docker.compose.service=app",
        "--health-cmd",
        "exit 1",
        "--health-interval",
        "1s",
        "--health-retries",
        "1",
        "alpine:3.22",
        "sleep",
        "300",
    )
    try:
        from harbor.storage import Library

        lib = Library(engine.base)
        rules = {cid: dict(attempts=0, due=0)}
        for _ in range(15):
            if recovery.classification(cid)[0] == "failure":
                break
            time.sleep(1)
        assert recovery.classification(cid)[0] == "failure"
        before = recovery.inspect(cid)[0]["StartedAt"]
        recovery.recover(engine, lib, rules, engine.overview(False), lambda msg: None)
        assert rules[cid]["attempts"] == 1
        assert recovery.inspect(cid)[0]["StartedAt"] != before
        docker("stop", "-t", "1", cid)
        assert recovery.classification(cid)[0] == "held"
    finally:
        docker("rm", "-f", cid)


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
    if app == "navidrome":
        base = engine.base
        (base / "Library").mkdir()
        (base / "state.json").write_text('{"auth":{}}')
        kit = base.with_name(base.name + "-kit")
        clean = base.with_name(base.name + "-restore")
        # The failed update also took a newer snapshot after marker removal.
        newest = transfer("backup", base, kit)["apps"][app]
        assert newest != saved
        assert (kit / "data" / "projects" / app / saved / "manifest.json").is_file()
        transfer("restore", clean, kit)
        call("uninstall")
        restored = Engine(clean)
        restored.enabled = True
        try:
            restored.perform(dict(op="restore", name=app, backup=saved), True)
            instance = restored.overview(False)["projects"][0]["containers"][0]
            docker("exec", instance["id"], "test", "-f", "/data/marker")
        finally:
            for folder in restored.root.glob("*/harbor-*"):
                if not (engine.root / app / folder.name).exists():
                    restored.compose(folder, "down", "-v")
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
