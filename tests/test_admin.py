import json
import socket

import pytest
import yaml
from werkzeug.exceptions import HTTPException, ServiceUnavailable

from harbor import admin, engine, server
from harbor.catalog import parse, preflight
from tests.test_server import client as client
from tests.test_server import password


def manage(c, op, **data):
    meta = c.get("/api/v1/manage").json
    return c.post(
        "/api/v1/manage",
        json=dict(host=meta["host"], ticket=meta["ticket"], op=op, **data),
    )


@pytest.fixture
def phone(client, monkeypatch):
    qr = server.segno.make
    payload = {}

    def capture(data):
        payload.update(json.loads(data))
        return qr(data)

    monkeypatch.setattr(server.segno, "make", capture)
    client.post_json("qr")
    p = client.application.test_client()
    p.environ_base["HTTP_X_HARBOR"] = "1"
    resp = p.post("/api/v1/pair", json=payload)
    p.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + resp.json["token"]
    p.device = client.get("/api/v1/home").json["phones"][0]["id"]
    assert p.get("/api/v1/manage").status_code == 403
    client.post_json("permissions", id=p.device, control=True)
    return p


def test_review_is_private_and_read_only(client, phone, tmp_path):
    data = dict(name="demo", compose="services: {web: {image: 'nginx:1', environment: {KEY: secret}}}")
    assert manage(phone, "review", **data).status_code == 403
    response = manage(client, "review", **data)
    assert response.json["services"][0]["variables"] == ["KEY"]
    assert b"secret" not in response.data
    assert not (tmp_path / "projects" / "demo").exists()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        data["compose"] = f"services:\n  web:\n    image: nginx:1\n    ports: ['{sock.getsockname()[1]}:80']"
        assert manage(client, "review", **data).status_code == 409


@pytest.mark.parametrize(
    "enabled, installed, reachable, expected",
    [
        (False, False, False, "missing"),
        (True, False, False, "missing"),
        (False, True, False, "disabled"),
        (True, True, False, "unreachable"),
        (True, True, True, "connected"),
    ],
)
def test_app_install_and_server_checks_share_docker_readiness(
    client, monkeypatch, enabled, installed, reachable, expected
):
    client.application.extensions["engine"].enabled = enabled
    which = engine.shutil.which

    def locate(name):
        if name == "docker":
            return name if installed else None
        return which(name)

    def docker(*args, **options):
        assert enabled
        assert args[0] == "ps"
        if not reachable:
            raise ServiceUnavailable()
        return ""

    monkeypatch.setattr(engine.shutil, "which", locate)
    monkeypatch.setattr(engine, "docker", docker)
    apps = client.get("/api/v1/manage").json
    checks = client.get("/api/v1/readiness").json
    assert apps["docker_status"] == checks["docker_status"] == expected
    assert apps["online"] is checks["docker"] is reachable
    assert "navidrome" in apps["catalog"]


def test_phone_scope(client, phone, monkeypatch):
    engine = client.application.extensions["engine"]
    summary = phone.get("/api/v1/manage").json
    assert "catalog" not in summary
    assert set(summary["health"]) == {"score", "status"}
    assert (
        summary["health"]["score"]
        == client.get("/api/v1/compute").json["health"]["score"]
    )
    assert manage(phone, "install").status_code == 403
    assert manage(phone, "terminal").status_code == 403
    engine.enabled = True
    monkeypatch.setattr(
        engine, "inventory", lambda: [dict(id="a" * 64, project="external")]
    )
    assert manage(phone, "stop", id="a" * 64).status_code == 403
    client.post_json("revoke", id=phone.device)
    assert phone.get("/api/v1/manage").status_code == 401


def test_power_target_and_replay(client, phone, monkeypatch):
    called = []
    monkeypatch.setattr(admin, "power_action", called.append)
    client.application.extensions["engine"].power = True
    assert manage(phone, "reboot", password="bad").status_code == 403
    assert manage(phone, "poweroff", password=password).status_code == 403
    meta = phone.get("/api/v1/manage").json
    request = dict(ticket=meta["ticket"], host="other", op="reboot", password=password)
    assert phone.post("/api/v1/manage", json=request).status_code == 409
    request["host"] = meta["host"]
    assert phone.post("/api/v1/manage", json=request).status_code == 200
    assert phone.post("/api/v1/manage", json=request).status_code == 409
    assert called == ["reboot"]


def test_push(client, phone, monkeypatch):
    sent = []
    monkeypatch.setattr(admin, "push", lambda device, key: sent.append(key) or True)
    monkeypatch.setattr(
        admin.psutil, "disk_usage", lambda _: type("Disk", (), {"percent": 95})()
    )
    monitor = client.application.extensions["monitor"]
    monitor()
    assert not sent
    assert (
        manage(
            phone, "alerts", profile="server123", push="ExpoPushToken[example]"
        ).status_code
        == 200
    )
    monitor()
    monitor()
    assert sent == ["disk"]
    manage(phone, "ack", incident="disk")
    assert phone.get("/api/v1/manage").json["incidents"]["disk"]["ack"]


def test_custom_source(client):
    raw = "services:\n  app:\n    image: alpine:3.22\n    mem_limit: 64m\n    cpus: 0.5"
    assert manage(client, "source", compose=raw, name="custom").status_code == 200
    assert "custom" in client.get("/api/v1/manage").json["catalog"]
    assert manage(client, "source", compose=raw, name="custom").status_code == 400


@pytest.mark.parametrize(
    "field",
    [
        "privileged: true",
        "build: .",
        "volumes: ['/etc:/data']",
        "env_file: .env",
        "environment: [PATH]",
        "image: bad",
        "ports: ['80:80','80:81']",
        "environment: {KEY: '$HOME'}",
    ],
)
def test_rejected_fields(field):
    with pytest.raises(HTTPException):
        parse("services:\n  web:\n    image: nginx\n    " + field)


def test_conflict():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        with pytest.raises(HTTPException) as exc:
            preflight(
                parse(
                    yaml.safe_dump(
                        {
                            "services": {
                                "app": {"image": "nginx", "ports": [f"{port}:80"]}
                            }
                        }
                    )
                )
            )
        assert exc.value.code == 409


def test_corrupt_backup(client, tmp_path):
    engine = client.application.extensions["engine"]
    (tmp_path / "manifest.json").write_text('{"music.tar":"invalid"}')
    (tmp_path / "music.tar").write_bytes(b"bad")
    with pytest.raises(HTTPException) as exc:
        engine.verify(tmp_path)
    assert exc.value.code == 409


def test_operator_phone(client, phone):
    client.post_json("permissions", id=phone.device, role="operator")
    assert phone.get("/api/v1/metrics").json["role"] == "operator"
    assert manage(phone, "logs").status_code == 403
    assert manage(phone, "reboot", password=password).status_code == 403
    client.post_json("permissions", id=phone.device, role="viewer")
    assert phone.get("/api/v1/manage").status_code == 403


def test_emergency_controls(client, phone):
    assert manage(phone, "hold", scope="sharing", enabled=True).status_code == 200
    assert client.get("/api/v1/manage").json["sharingPaused"]
    assert client.post_json("links", path="f", hours=1).status_code == 409
    assert manage(phone, "hold", scope="compute", enabled=True).status_code == 200
    assert client.get("/api/v1/compute").json["prefs"]["focus"]
    client.post_json("permissions", id=phone.device, role="operator")
    assert manage(phone, "hold", scope="sharing", enabled=False).status_code == 403
    assert manage(client, "hold", scope="sharing", enabled=False).status_code == 200


def test_app_health_is_fresh_and_scoped_to_authorized_roles(client, phone):
    import time

    app = client.application
    app.extensions["engine"].enabled = True

    def services(who):
        return who.get("/api/v1/metrics").json["services"]

    assert services(client)[-1]["status"] == "Awaiting check"
    snapshot = app.extensions["app_health"] = dict(
        at=time.time(), online=True, issues=["Photo library"]
    )
    assert services(phone)[-1] == dict(name="Photo library", status="Needs attention")
    client.post_json("permissions", id=phone.device, role="viewer")
    assert all(s["name"] != "Photo library" for s in services(phone))
    snapshot["online"] = False
    assert services(client)[-1] == dict(name="Docker", status="Unavailable")
    snapshot["at"] -= 181
    assert services(client)[-1]["status"] == "Awaiting check"
