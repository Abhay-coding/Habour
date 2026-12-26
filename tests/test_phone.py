"""Pairing with one code, then moving the pairing to an app."""

import json
import time

import pytest

from harbor import VERSION, phone, server
from tests.test_server import client as client
from tests.test_server import password

BASE = f"https://github.com/Abhay-coding/Habour/releases/download/v{VERSION}/"


@pytest.fixture
def pair(client, monkeypatch):
    """Pair a browser with a scanned link and return its client."""
    seen = []
    make = server.segno.make
    monkeypatch.setattr(server.segno, "make", lambda raw: seen.append(raw) or make(raw))

    def run(name="Pixel", browser=True):
        client.post_json("qr", browser=True)
        guest = client.application.test_client()
        guest.environ_base["HTTP_X_HARBOR"] = "1"
        guest.post_json = lambda route, **data: guest.post("/api/v1/" + route, json=data)
        guest.reply = guest.post_json(
            "pair", code=seen[-1].split("/")[-1], browser=browser, name=name
        )
        assert guest.reply.status_code == 200
        return guest

    return run


def phones(client):
    return client.get("/api/v1/home").json["phones"]


def test_ticket_moves_the_browser_to_the_android_app(client, pair):
    guest = pair()
    before = phones(client)[0]
    client.post_json("permissions", role="operator", id=before["id"])
    reply = guest.post_json("app-ticket").json
    assert reply["url"] == "https://harbor.example"
    app = client.application.test_client()
    app.environ_base["HTTP_X_HARBOR"] = "1"
    token = app.post("/api/v1/app-pair", json=dict(ticket=reply["ticket"])).json["token"]
    after = phones(client)
    assert [p["name"] for p in after] == ["Pixel"]
    assert after[0]["id"] != before["id"] and not after[0].get("browser")
    headers = {"Authorization": "Bearer " + token}
    seen = app.get("/api/v1/metrics", headers=headers).json
    assert seen["role"] == "viewer" and not seen["control"]
    assert app.get("/api/v1/manage", headers=headers).status_code == 403
    assert guest.get("/api/v1/metrics").status_code == 401
    # Once only.
    assert app.post("/api/v1/app-pair", json=dict(ticket=reply["ticket"])).status_code == 401


def test_ticket_gives_a_home_screen_app_its_own_cookie(client, pair):
    ticket = pair("iPhone").post_json("app-ticket").json["ticket"]
    icon = client.application.test_client()
    reply = icon.post(
        "/api/v1/app-pair", json=dict(ticket=ticket, browser=True), headers={"X-Harbor": "1"}
    )
    assert reply.json == {"ok": True} and "Secure" in reply.headers["Set-Cookie"]
    assert "HttpOnly" in reply.headers["Set-Cookie"]
    assert icon.get("/api/v1/home").json["role"] == "viewer"
    assert [p["name"] for p in phones(client)] == ["iPhone"]


def test_only_a_paired_browser_gets_a_ticket(client, pair):
    anon = client.application.test_client()
    for action in ("app-ticket", "app-offer"):
        assert anon.post("/api/v1/" + action, json={}, headers={"X-Harbor": "1"}).status_code == 401
        assert client.post_json(action).status_code == 403
    token = pair(browser=False).reply.json["token"]
    reply = anon.post(
        "/api/v1/app-ticket",
        json={},
        headers={"X-Harbor": "1", "Authorization": "Bearer " + token},
    )
    assert reply.status_code == 403


@pytest.mark.parametrize("ending", ["expired", "replaced", "revoked", "moved", "recovered"])
def test_ticket_stops_working(client, pair, monkeypatch, ending):
    guest = pair()
    ticket = guest.post_json("app-ticket").json["ticket"]
    base = "https://harbor.example"
    if ending == "expired":
        now = time.time()
        monkeypatch.setattr(server.time, "time", lambda: now + phone.TICKET + 1)
    elif ending == "replaced":
        guest.post_json("app-ticket")
    elif ending == "revoked":
        client.post_json("revoke", id=phones(client)[0]["id"])
    elif ending == "moved":
        base = client.application.config["PRIVATE_URL"] = "https://new.example"
    else:
        client.post_json("recover", password=password, code=client.recovery)
    reply = client.application.test_client().post(
        "/api/v1/app-pair", json=dict(ticket=ticket), headers={"X-Harbor": "1"}, base_url=base
    )
    assert reply.status_code == 401 and "new code" in reply.json["error"]


@pytest.mark.parametrize("ticket", [None, 5, [], {}, "", "x" * 5000])
def test_wrong_tickets_are_refused_and_limited(client, ticket):
    guest = client.application.test_client()
    codes = [
        guest.post(
            "/api/v1/app-pair", json=dict(ticket=ticket), headers={"X-Harbor": "1"}
        ).status_code
        for _ in range(14)
    ]
    assert set(codes) == {401, 429} and codes[-1] == 429


def test_app_scanner_accepts_the_same_code(client, pair):
    guest = pair("Android phone", browser=False)
    assert guest.reply.json["token"]
    assert not phones(client)[0].get("browser")


def test_tailscale_step_only_for_tailscale_addresses(client):
    assert client.post_json("pair-ready").json == dict(ready=True, network=None, wifi=None)
    client.application.config["PRIVATE_URL"] = "https://den.tail1.ts.net"
    reply = client.post_json("pair-ready").json
    assert reply["ready"] and reply["network"].startswith("data:image/png")


def test_offer_reports_the_published_app(client, pair):
    guest = pair()
    assert guest.post_json("app-offer").json == dict(app=None)
    client.application.extensions["phone_release"].url = BASE + "Harbor.apk"
    assert guest.post_json("app-offer").json == dict(app=BASE + "Harbor.apk")


def release(*links):
    return json.dumps(
        dict(assets=[dict(name="Harbor.apk", browser_download_url=x) for x in links])
    ).encode()


@pytest.mark.parametrize(
    "answer, expected",
    [
        (release(BASE + "Harbor.apk"), BASE + "Harbor.apk"),
        (release(), None),
        (release("https://elsewhere.example/Harbor.apk"), None),
        (b"[]", None),
        (b"not json", None),
        (OSError("offline"), None),
    ],
)
def test_release_lookup(monkeypatch, answer, expected):
    def fetch(url):
        assert url.endswith("/releases/tags/v" + VERSION)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(phone.updates, "fetch", fetch)
    found = phone.Release()
    found.look()
    assert found.url == expected


def test_release_lookup_never_delays_pairing(monkeypatch):
    calls = []

    def slow(url):
        calls.append(url)
        time.sleep(1)
        raise OSError

    monkeypatch.setattr(phone.updates, "fetch", slow)
    found = phone.Release()
    start = time.monotonic()
    assert [found.link() for _ in range(5)] == [None] * 5
    assert time.monotonic() - start < 0.5
    time.sleep(0.2)
    assert len(calls) == 1
    assert phone.Release(enabled=False).link() is None and len(calls) == 1
