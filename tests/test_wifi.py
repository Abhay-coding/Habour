"""Pairing over an approved home network, through the encrypted listener."""

import base64
import hashlib
import http.client
import json
import socket
import ssl
import threading
import time

import pytest

pytest.importorskip("cheroot")
x509 = pytest.importorskip("cryptography.x509")

from harbor import server, wifi  # noqa: E402
from tests.test_server import client as client  # noqa: E402
from tests.test_server import password  # noqa: E402

HOME = dict(id="{home}", name="Home", alias="Wi-Fi", address="127.0.0.1", gateway="127.0.0.1")
CAFE = dict(HOME, id="{cafe}", name="Cafe")


def wait(check, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if result := check():
            return result
        time.sleep(0.02)
    raise AssertionError("Timed out")


@pytest.fixture
def home(client, monkeypatch):
    """Harbor's Wi-Fi access on a network that the test controls."""
    access = client.application.extensions["wifi"]
    access.network_now = HOME
    access.port = 0
    access.look = lambda: access.network_now
    access.mark = lambda network: (json.dumps(access.network_now), "router")
    monkeypatch.setattr(wifi, "powershell", lambda *a, **k: [])
    access.start()
    wait(lambda: access.checked)
    yield access
    access.close()


@pytest.fixture
def code(client, home, monkeypatch):
    """Approve the network and make a code like the dashboard does."""
    seen = []
    make = server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda raw: seen.append(raw) or make(raw))
    assert client.post_json("wifi", op="allow", id="{home}").status_code == 200
    wait(lambda: home.listener)

    def new():
        reply = client.post_json("qr", wifi=True)
        assert reply.status_code == 200
        assert seen[-1].startswith(wifi.PAGE + "#pair/127.0.0.1:")
        new.id = reply.json["id"]
        return seen[-1].split("/")[-3]

    return new


def call(home, method, path, body=None, key=None, **headers):
    context = ssl._create_unverified_context()
    conn = http.client.HTTPSConnection("127.0.0.1", home.listener.port, timeout=10, context=context)
    headers = {k.replace("_", "-"): v for k, v in headers.items()} | {"X-Harbor": "1"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if isinstance(body, dict):
        body, headers["Content-Type"] = json.dumps(body), "application/json"
    try:
        conn.request(method, path, body, headers)
        reply = conn.getresponse()
        raw = reply.read()
        try:
            return reply.status, json.loads(raw)
        except ValueError:
            return reply.status, raw
    finally:
        conn.close()


def pair(home, secret, name="Pixel"):
    return call(home, "POST", "/api/v1/pair", dict(code=secret, name=name))


def test_pairs_once_and_answers_only_phone_requests(client, home, code):
    secret = code()
    status, reply = pair(home, secret)
    assert status == 200
    assert client.post_json("pair-status", id=code.id).json["name"] == "Pixel"
    assert pair(home, secret)[0] == 401
    key = reply["token"]
    assert call(home, "GET", "/api/v1/status", key=key) == (200, dict(setup=False, signed=True))
    status, metrics = call(home, "GET", "/api/v1/metrics", key=key)
    assert status == 200 and metrics["role"] == "viewer"
    assert call(home, "GET", "/api/v1/manage", key=key)[0] == 403
    device = client.get("/api/v1/home").json["phones"][0]
    assert device["role"] == "viewer" and not device["browser"]
    client.post_json("revoke", id=device["id"])
    assert call(home, "GET", "/api/v1/status", key=key)[0] == 401


def test_owner_pages_and_sign_in_stay_unreachable(client, home, code):
    key = pair(home, code())[1]["token"]
    rules = client.application.url_map.iter_rules()
    paths = {r.rule.replace("<path:filename>", "app.js") for r in rules}
    paths |= {"/", "/static/app.js", "/api/v1/home", "/api/v1/files", "/api/v1/readiness", "/api/v1/phone-checks"}
    actions = ("login", "setup", "recover", "app-pair", "qr", "revoke", "permissions", "wifi", "away")
    paths |= {"/api/v1/" + a for a in actions}
    checked = 0
    for path in paths:
        if "<" in path or wifi.PHONE.fullmatch(path):
            continue
        for method in ("GET", "POST"):
            if (method, path) == ("POST", "/api/v1/pair"):
                continue
            body = dict(password=password, code="x") if method == "POST" else None
            assert call(home, method, path, body)[0] in (401, 403, 429), (method, path)
            assert call(home, method, path, body, key=key)[0] == 403, (method, path)
            checked += 1
    assert checked >= 30


def test_owner_cookie_and_other_sites_are_ignored(client, home, code):
    cookie = "harbor=" + client.get_cookie("harbor").value
    assert call(home, "GET", "/api/v1/metrics", Cookie=cookie)[0] == 401
    secret = code()
    body = dict(code=secret, name="x")
    assert call(home, "POST", "/api/v1/pair", body, Origin="https://evil.example")[0] == 403
    # A caller cannot name the listener or a browser session itself.
    assert call(home, "GET", "/api/v1/home", harbor_route="")[0] == 401
    status, reply = call(home, "POST", "/api/v1/pair", dict(body, browser=True))
    assert status == 200 and "token" in reply


def test_codes_expire_and_belong_to_one_route(client, home, code, monkeypatch):
    secret = code()
    assert client.post_json("pair", code=secret).status_code == 401
    waiting = client.post_json("pair-status", id=code.id).json
    assert waiting["status"] == "waiting" and 890 < waiting["remaining"] <= 900
    now = time.time
    monkeypatch.setattr(server.time, "time", lambda: now() + 901)
    assert pair(home, secret)[0] == 401
    monkeypatch.undo()


def test_tailscale_code_is_refused_over_wifi(client, home, code, monkeypatch):
    code()
    seen = []
    make = server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda raw: seen.append(raw) or make(raw))
    client.post_json("qr", browser=True)
    assert pair(home, seen[-1].split("/")[-1])[0] == 401


def test_closing_the_screen_cancels_the_code(client, home, code):
    secret = code()
    client.post_json("pair-status", id=code.id, cancel=True)
    assert pair(home, secret)[0] == 401


def test_wrong_codes_do_not_lock_the_owner_out(client, home, code):
    secret = code()
    answers = [pair(home, "x" * 32)[0] for _ in range(14)]
    assert answers[:10] == [401] * 10 and answers[-1] == 429
    fresh = client.application.test_client()
    reply = fresh.post(
        "/api/v1/login", json=dict(password=password), headers={"X-Harbor": "1"}
    )
    assert reply.status_code == 200
    # The code is still good for the phone it was made for.
    assert pair_from("127.0.0.2", home, secret) == 200


def test_attempts_use_limited_memory():
    counter = wifi.Attempts(limit=2, window=60, callers=3)
    for i in range(50):
        counter.add(i, 0)
    assert len(counter.seen) == 3
    counter.add(49, 1)
    assert counter.full(49, 2) and not counter.full(49, 61)


def test_nothing_listens_before_approval_or_elsewhere(client, home):
    assert home.listener is None
    assert client.post_json("qr", wifi=True).status_code == 409
    assert client.post_json("wifi", op="allow", id="{cafe}").status_code == 409
    client.post_json("wifi", op="allow", id="{home}")
    wait(lambda: home.listener)
    home.network_now = CAFE
    home.wake.set()
    wait(lambda: not home.listener and home.checked)
    status = client.post_json("wifi").json
    assert status["on"] and not status["approved"] and not status["live"]
    home.network_now = None
    home.wake.set()
    wait(lambda: client.post_json("wifi").json["network"] is None)
    home.network_now = HOME
    home.wake.set()
    wait(lambda: home.listener)
    client.post_json("wifi", op="off")
    wait(lambda: not home.listener)
    home.wake.set()
    time.sleep(0.2)
    assert not home.listener


def test_same_address_behind_another_router_is_another_network(home):
    calls = []
    home.look = lambda: calls.append(1) or HOME
    readings = iter([("same", "aa"), ("same", None), ("same", "aa"), ("same", "bb"), ("same", "bb")])
    home.mark = lambda network: next(readings)
    seen = ("same", "aa")
    seen = home.follow(seen)
    seen = home.follow(seen)  # The router did not answer. That is not a move.
    assert seen == ("same", "aa") and not calls
    home.follow(home.follow(seen))
    assert calls == [1]


def test_only_the_owner_at_the_server_can_change_it(client, home):
    remote = client.application.test_client()
    cookie = client.get_cookie("harbor").value
    remote.set_cookie("harbor", cookie, domain="harbor.example")
    there = dict(base_url="https://harbor.example", headers={"X-Harbor": "1"})
    assert remote.post("/api/v1/wifi", json={}, **there).status_code == 200
    assert remote.post("/api/v1/wifi", json=dict(op="off"), **there).status_code == 403
    guest = client.application.test_client()
    headers = {"X-Harbor": "1"}
    assert guest.post("/api/v1/wifi", json={}, headers=headers).status_code == 401


def test_a_silent_caller_does_not_hold_up_a_phone(home, code):
    secret = code()
    where = ("127.0.0.1", home.listener.port)
    silent = [socket.create_connection(where) for _ in range(20)]
    try:
        started = time.time()
        assert pair_from("127.0.0.2", home, secret) == 200
        assert time.time() - started < 5
    finally:
        for s in silent:
            s.close()


def pair_from(source, home, secret):
    context = ssl._create_unverified_context()
    conn = http.client.HTTPSConnection(
        "127.0.0.1", home.listener.port, timeout=10, context=context, source_address=(source, 0)
    )
    body = json.dumps(dict(code=secret, name="x"))
    conn.request("POST", "/api/v1/pair", body, {"X-Harbor": "1", "Content-Type": "application/json"})
    status = conn.getresponse().status
    conn.close()
    return status


def test_broken_and_oversized_requests_leave_it_running(home, code):
    secret = code()
    where = ("127.0.0.1", home.listener.port)
    for raw in (b"GET / HTTP/1.1\r\n\r\n", b"\x16\x03\x01\xff\xff" + b"x" * 300, b""):
        with socket.create_connection(where, timeout=5) as s:
            s.sendall(raw)
    context = ssl._create_unverified_context()
    with context.wrap_socket(socket.create_connection(where, timeout=5)) as s:
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nX: " + b"a" * 100000 + b"\r\n\r\n")
        # Closing with unread bytes can reset the connection before the answer arrives.
        try:
            answer = s.recv(4096)
        except ConnectionResetError:
            answer = b""
        assert not answer or b" 413 " in answer
    big = json.dumps(dict(code="x" * 3_000_000))
    try:
        assert call(home, "POST", "/api/v1/pair", big, Content_Type="application/json")[0] in (400, 413)
    except (OSError, http.client.HTTPException):
        pass  # Closing the connection is also a refusal.
    old = ssl._create_unverified_context()
    old.maximum_version = ssl.TLSVersion.TLSv1_1
    with pytest.raises(OSError):
        old.wrap_socket(socket.create_connection(where, timeout=5))
    assert home.listener.alive() and pair(home, secret)[0] == 200


def test_key_matches_the_code_and_survives_restarts(home, code, tmp_path):
    code()
    pin = home.listener.pin
    raw = ssl.get_server_certificate(("127.0.0.1", home.listener.port))
    cert = x509.load_pem_x509_certificate(raw.encode())
    from cryptography.hazmat.primitives import serialization as ser

    public = cert.public_key().public_bytes(ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)
    assert base64.urlsafe_b64encode(hashlib.sha256(public).digest()).decode().rstrip("=") == pin
    assert wifi.identity(tmp_path)[2] == pin
    (tmp_path / "wifi.crt").unlink()
    assert wifi.identity(tmp_path)[2] == pin
    (tmp_path / "wifi.key").write_bytes(b"damaged")
    home.drop()
    home.wake.set()
    wait(lambda: "damaged" in home.problem)
    assert (tmp_path / "wifi.key").read_bytes() == b"damaged"


def test_a_phone_can_find_a_moved_server(home, code):
    code()
    where = ("127.0.0.1", home.listener.port)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.5)
        for other in (b"", b"harbor? ", b"harbor? " + b"0" * 32, b"x" * 1000):
            s.sendto(other, where)
        with pytest.raises(OSError):
            s.recvfrom(100)
        s.sendto(wifi.ASK + wifi.tag(home.listener.pin), where)
        s.settimeout(5)
        reply = s.recvfrom(100)[0]
        assert reply == wifi.REPLY + str(home.listener.port).encode()


def test_a_stopped_listener_comes_back(home, code):
    code()
    first = home.listener
    threading.Thread(target=first.server.stop).start()
    wait(lambda: not first.alive())
    home.wake.set()
    wait(lambda: home.listener and home.listener is not first)


def test_a_busy_port_is_explained(client, home):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        home.port = busy.getsockname()[1]
        client.post_json("wifi", op="allow", id="{home}")
        wait(lambda: "Another program" in home.problem)
    assert client.post_json("wifi").json["live"] is False


def test_hidden_without_the_extra_libraries(client, monkeypatch):
    monkeypatch.setattr(wifi, "available", lambda: False)
    client.application.extensions["wifi"].start()
    assert client.post_json("pair-ready").json["wifi"] is None
    assert client.post_json("wifi").status_code == 409


def test_damaged_settings_mean_off(client, home):
    for value in ([], dict(on="yes"), dict(on=True, networks=5), dict(networks=[1, {}])):
        home.state["wifi"] = value
        home.decide()
        assert home.listener is None
