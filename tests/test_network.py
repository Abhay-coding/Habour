from unittest.mock import Mock

from harbor import network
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


def session(client, monkeypatch):
    app = client.application
    app.config["PRIVATE_URL"] = ""
    start = Mock(side_effect=lambda: Mock(poll=Mock(return_value=None)))
    link = network.Session(app, "https://host", start, Mock())
    monkeypatch.setattr(link.stop, "wait", lambda delay: link.stop.is_set())
    return link, start


def test_retry_budget(client, monkeypatch):
    link, start = session(client, monkeypatch)
    attempts = []

    def wait(delay):
        if delay in network.DELAYS:
            attempts.append(delay)
        return False

    link.stop.wait = wait
    checks = iter([True, False, False, False])
    monkeypatch.setattr(network, "probe", lambda *_: next(checks, False))
    link.run()
    assert start.call_count == 4
    assert attempts == list(network.DELAYS)
    assert not client.application.config["PRIVATE_URL"]
    assert client.get("/api/v1/compute").json["network"]["outage"]
    client.application.extensions["monitor"]()
    assert "network" in client.get("/api/v1/manage").json["incidents"]


def test_disable_during_retry(client, monkeypatch):
    link, start = session(client, monkeypatch)

    def wait(delay):
        if delay in network.DELAYS:
            link.close()
        return link.stop.is_set()

    link.stop.wait = wait
    monkeypatch.setattr(network, "probe", Mock(side_effect=[True, False, False, False]))
    link.run()
    assert start.call_count == 1
    assert not client.application.config["PRIVATE_URL"]
    assert not client.application.config["NETWORK"]["outage"]


def test_transient_failure_and_recovery(client, monkeypatch):
    link, start = session(client, monkeypatch)
    checks = iter([True, False, False, True, False, False, False, True])

    def probe(*args):
        result = next(checks, None)
        if result is None:
            assert client.application.config["PRIVATE_URL"] == "https://host"
            link.close()
        return result

    monkeypatch.setattr(network, "probe", probe)
    link.run()
    assert start.call_count == 2
    assert any(
        "restored" in e["text"] for e in client.get("/api/v1/compute").json["events"]
    )


def test_recovery_disabled(client, monkeypatch):
    link, start = session(client, monkeypatch)
    client.post_json("compute", op="care", enabled=False)
    checks = iter([True, False, False, False, True])

    def probe(*args):
        result = next(checks, None)
        if result is None:
            assert not client.application.config["NETWORK"]["outage"]
            assert link.process.poll() is None
            link.close()
        return result

    monkeypatch.setattr(network, "probe", probe)
    link.run()
    assert start.call_count == 1
    assert link.stop.is_set()
    assert any(
        "restored" in e["text"] for e in client.get("/api/v1/compute").json["events"]
    )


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


def test_changed_address_blocks_retry(client, monkeypatch):
    link, start = session(client, monkeypatch)
    link.preflight = Mock(side_effect=[None, ValueError(), ValueError(), ValueError()])
    monkeypatch.setattr(network, "probe", Mock(side_effect=[True, False, False, False]))
    link.run()
    assert start.call_count == 1
    assert not client.application.config["PRIVATE_URL"]
