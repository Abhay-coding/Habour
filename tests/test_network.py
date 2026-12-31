import json
import threading
import time
from unittest.mock import Mock

from harbor import network, server
from tests.test_server import client as client


def test_verifies_same_server(client, monkeypatch):
    conn = Mock()
    response = conn.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"setup":false}'
    monkeypatch.setattr(network.http.client, "HTTPSConnection", lambda *a, **kw: conn)
    instance = client.get("/api/v1/status").headers["X-Harbor-Instance"]
    response.getheader.return_value = "another"
    assert not network.probe("https://host", instance)
    response.getheader.return_value = instance
    assert network.probe("https://host", instance)
    conn.close.assert_called()


def test_external_monitor_only(client, monkeypatch):
    app = client.application
    monkeypatch.setattr(network, "probe", Mock(side_effect=[False, False, False, True]))
    for _ in range(2):
        network.check_external(app)
        assert not app.config["NETWORK"]["outage"]
    network.check_external(app)
    assert app.config["NETWORK"]["outage"]
    network.check_external(app)
    assert not app.config["NETWORK"]["outage"]
    assert app.config["PRIVATE_URL"] == "https://harbor.example"


def finished_checks(client):
    for _ in range(200):
        reply = client.get("/api/v1/phone-checks")
        assert reply.status_code == 200
        if not reply.json["pending"]:
            return reply.json
        time.sleep(0.01)
    raise AssertionError("Phone checks did not finish")


def test_phone_checks_do_not_interrupt_pairing(client, monkeypatch):
    app = client.application
    app.config["LOCAL_PORT"] = 9876
    instance = app.config["INSTANCE"]
    observed = app.config["NETWORK"].copy()
    local = Mock(return_value=(instance, False))
    monkeypatch.setattr(network.local_probe, "sample", local)
    started, release = threading.Event(), threading.Event()

    def slow_private(origin, current):
        assert (origin, current) == ("https://harbor.example", instance)
        started.set()
        return release.wait(5)

    private = Mock(side_effect=slow_private)
    monkeypatch.setattr(network, "probe", private)
    scan = []
    make = server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda text: scan.append(json.loads(text)) or make(text))
    qr = client.post_json("qr")
    assert qr.status_code == 200
    phone = app.test_client()
    phone.environ_base["HTTP_X_HARBOR"] = "1"
    assert phone.get("/api/v1/phone-checks?start=1").status_code == 401
    private.assert_not_called()
    try:
        assert client.get("/api/v1/phone-checks?start=1").json["pending"]
        assert started.wait(5)
        assert client.get("/api/v1/phone-checks?start=1").json["pending"]
        paired = phone.post("/api/v1/pair", json=scan[0])
        assert paired.status_code == 200
        phone.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + paired.json["token"]
        assert phone.get("/api/v1/metrics").status_code == 200
        assert phone.get("/api/v1/phone-checks").status_code == 401
    finally:
        release.set()
    first = finished_checks(client)
    local.assert_called_once_with(9876)
    private.assert_called_once()
    assert first["local"]["ok"] and first["private"]["ok"]

    private.side_effect = None
    private.return_value = False
    assert client.get("/api/v1/phone-checks?start=1").json["pending"]
    failed = finished_checks(client)
    assert failed["local"]["ok"] and not failed["private"]["ok"]
    assert failed["private"]["last_ok"] == first["private"]["checked"]
    assert app.config["NETWORK"] == observed
    assert phone.get("/api/v1/metrics").status_code == 200

    app.config["PRIVATE_URL"] = "https://replacement.example"
    replacement = finished_checks(client)
    assert replacement["private"]["last_ok"] is None
    private.assert_called_with("https://replacement.example", instance)


def test_phone_checks_report_local_failure_and_unconfigured_private_access(client, monkeypatch):
    app = client.application
    app.config.update(PRIVATE_URL="", EXTERNAL_URL="")
    local = Mock(side_effect=[OSError, ("another-instance", False)])
    monkeypatch.setattr(network.local_probe, "sample", local)
    private = Mock()
    monkeypatch.setattr(network, "probe", private)
    for _ in range(2):
        assert client.get("/api/v1/phone-checks?start=1").json["pending"]
        checks = finished_checks(client)
        assert checks["local"]["ok"] is False
        assert checks["local"]["last_ok"] is None
        assert checks["private"] == dict(ok=None, checked=None, last_ok=None)
        assert checks["private_enabled"] is False
    private.assert_not_called()


def test_phone_checks_recheck_the_saved_managed_address(client, monkeypatch):
    app = client.application
    app.config.update(PRIVATE_URL="", EXTERNAL_URL="")
    instance = app.config["INSTANCE"]
    saved = app.extensions["private"].state["private"] = dict(on=True, url="https://server.example.ts.net")
    monkeypatch.setattr(network.local_probe, "sample", Mock(return_value=(instance, False)))
    private = Mock(return_value=False)
    monkeypatch.setattr(network, "probe", private)

    checks = finished_checks(client)
    assert checks["private_enabled"] and checks["private"]["ok"] is False
    private.assert_called_once_with(saved["url"], instance)
    assert app.config["PRIVATE_URL"] == ""

    saved["url"] = "https://unrecognized.example"
    checks = finished_checks(client)
    assert checks["private_enabled"] and checks["private"]["ok"] is None
    private.assert_called_once()
