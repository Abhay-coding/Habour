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
