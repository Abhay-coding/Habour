import json
import time
from unittest.mock import MagicMock

import pytest

from harbor import admin, observer, quiet
from tests.test_admin import manage
from tests.test_admin import phone as phone
from tests.test_monitoring import disk
from tests.test_server import client as client


def test_daily_delivery(client, phone, monkeypatch):
    disk(monkeypatch, 50)
    app = client.application
    monitor = app.extensions["monitor"]
    now = time.time()
    noon = time.mktime((*time.localtime(now)[:3], 12, 0, 0, 0, 0, -1))
    clock = [noon]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    sent = []

    def deliver(device, key):
        sent.append(key)
        if sent == ["digest"]:
            raise OSError("Offline")
        return True

    monkeypatch.setattr(admin, "push", deliver)
    manage(
        phone, "alerts", profile="server123", push="ExpoPushToken[example]", quiet=True
    )
    assert "digest" not in phone.get("/api/v1/manage").json
    monitor()
    assert not sent
    assert manage(phone, "digest", enabled="yes").status_code == 400
    assert manage(phone, "digest", enabled=True).status_code == 200
    monitor()
    monitor()
    assert sent == ["digest"]
    clock[0] += 901
    monitor()
    monitor()
    assert sent == ["digest", "digest"]
    assert phone.get("/api/v1/manage").json["digest"]["days"][0]["observed"]
    assert manage(phone, "digest", enabled=False).status_code == 200
    assert "digest" not in phone.get("/api/v1/manage").json


def test_priority_ack_and_revocation(client, phone, monkeypatch):
    monitor = client.application.extensions["monitor"]
    sent = []
    monkeypatch.setattr(admin, "push", lambda device, key: sent.append(key) or True)

    def warnings(q, now, window):
        window["ready"] = False
        return {"predicted-load": "Expected load", "disk-health": "Inspect drive"}

    monkeypatch.setattr(admin.maintenance, "alerts", warnings)
    manage(phone, "alerts", profile="server123", push="ExpoPushToken[example]")
    manage(phone, "digest", enabled=True)
    monitor()
    monitor()
    assert sent.count("disk-health") == 1 and "predicted-load" not in sent
    for _ in range(2):
        manage(phone, "ack", incident="disk-health", unnecessary=True)
    assert phone.get("/api/v1/manage").json["digest"]["days"][0]["unnecessary"] == 1
    client.post_json("permissions", id=phone.device, control=False)
    assert phone.get("/api/v1/manage").status_code == 403
    client.post_json("permissions", id=phone.device, control=True)
    assert not phone.get("/api/v1/manage").json["digestEnabled"]


def test_summary_retention_and_schedule(client):
    q = client.application.extensions["compute"]
    now = time.time()
    noon = time.mktime((*time.localtime(now)[:3], 12, 0, 0, 0, 0, -1))
    phone = dict(quiet=True, digest=True)
    assert quiet.muted(phone, noon + 11 * 3600)
    assert not quiet.muted(phone, noon)
    assert not quiet.due(phone, noon - 5 * 3600)
    assert quiet.due(phone, noon - 4 * 3600)
    phone["digestDay"] = quiet.day(noon)
    assert not quiet.due(phone, noon)
    for n in range(10, -1, -1):
        quiet.bump(q.state, noon - n * 86400, manual=1)
    assert len(q.state["careDays"]) == 7
    client.post_json("compute", op="heartbeat", stall=True)
    assert client.get("/api/v1/compute").json["pilot"]["days"][0]["stalls"] == 1


def test_observer(tmp_path, monkeypatch):
    path = tmp_path / "home.json"
    url = "https://home.example"
    request = MagicMock(side_effect=OSError)
    monkeypatch.setattr(observer, "urlopen", request)
    with pytest.raises(ValueError):
        observer.sample("https://secret@home.example", path, 50)
    for now in [100, 110, 160, 220]:
        observer.sample(url, path, now)
    assert request.call_count == 3
    assert json.loads(path.read_text()) == dict(at=220, misses=3)
    observer.sample(url, path, 500)
    assert json.loads(path.read_text())["misses"] == 1
    request.side_effect = None
    response = request.return_value.__enter__.return_value
    response.geturl.return_value = url + "/api/v1/status"
    response.read.return_value = b'{"setup":false}'
    observer.sample(url, path, 560)
    assert json.loads(path.read_text()) == dict(at=560, misses=0)


def test_wait_count_once_per_job_and_day(client):
    q = client.application.extensions["compute"]
    q.state["prefs"]["autoIndex"] = True
    q.enqueue("index")
    now = int(time.time())
    q.tick(now)
    q.tick(now)
    assert quiet.summary(q, {}, now)["days"][0]["deferred"] == 1


def test_recovery_count_once(client, monkeypatch):
    app = client.application
    q = app.extensions["compute"]
    q.state["rules"] = {
        "one": dict(name="music", attempts=1, status="Verifying stability")
    }
    monkeypatch.setattr(
        app.extensions["engine"],
        "overview",
        lambda owner: dict(online=True, projects=[]),
    )

    def recover(engine, library, rules, inventory, record, **limits):
        rules["one"]["report"] = dict(attempts=1, started=100, resolved=530)
        record("Stable")

    monkeypatch.setattr(admin, "recover", recover)
    for _ in range(2):
        app.extensions["monitor"]()
    row = quiet.summary(q, {}, time.time())["days"][0]
    assert row["recovered"] == 1 and row["seconds"] == 430


def test_simulated_week_with_offline_mornings(client, phone, monkeypatch):
    base = time.mktime((*time.localtime()[:3], 12, 0, 0, 0, 0, -1))
    clock = [base]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    accepted = []

    def provider(device, key):
        if key != "digest" or time.localtime(clock[0]).tm_hour < 10:
            return False
        accepted.append(quiet.day(clock[0]))
        return True

    monkeypatch.setattr(admin, "push", provider)
    manage(
        phone, "alerts", profile="server123", push="ExpoPushToken[example]", quiet=True
    )
    manage(phone, "digest", enabled=True)
    for i in range(7):
        for hour in [7, 8, 9, 10, 12, 15, 23]:
            clock[0] = base + i * 86400 + (hour - 12) * 3600
            client.application.extensions["monitor"]()
    assert len(accepted) == len(set(accepted)) == 7
    assert len(phone.get("/api/v1/manage").json["digest"]["days"]) == 7


def test_notification_contains_no_report_or_ack(monkeypatch):
    request = MagicMock()
    request.return_value.__enter__.return_value.read.return_value = (
        b'{"data":{"status":"ok"}}'
    )
    monkeypatch.setattr(admin, "urlopen", request)
    assert admin.push(
        dict(push="token", profile="server123", name="private name"), "digest"
    )
    payload = json.loads(request.call_args.args[0].data)
    assert payload["data"] == dict(profile="server123", incident="digest")
    assert "private name" not in str(payload) and "categoryId" not in payload
