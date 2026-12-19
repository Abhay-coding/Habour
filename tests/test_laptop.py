import time

from harbor import laptop, playback
from tests.test_compute import HOST
from tests.test_server import client as client


def test_battery_report():
    xml = b"""<BatteryReport xmlns="test"><Batteries><Battery>
    <Id>private</Id><DesignCapacity>90001</DesignCapacity>
    <FullChargeCapacity>70418</FullChargeCapacity><CycleCount>0</CycleCount>
    </Battery></Batteries></BatteryReport>"""
    assert laptop.parse_report(xml) == dict(
        design=90001, full=70418, health=78, cycles=None
    )
    assert laptop.parse_report(xml.replace(b"90001", b"0")) is None
    assert laptop.parse_report(xml.replace(b"70418", b"4294967295")) is None
    assert (
        laptop.parse_report(xml.replace(b"<CycleCount>0", b"<CycleCount>202"))["cycles"]
        == 202
    )


def test_thermal_hold(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    for i, temp in enumerate([86, 84, None, 82]):
        q.observe(dict(HOST, temp=temp, at=now + i), now + i)
        assert "heat" in q.care.issues
    q.observe(dict(HOST, temp=80, at=now + 5), now + 5)
    assert q.care.reason == "Checking stability"
    for n in range(10, 70, 5):
        q.observe(dict(HOST, temp=76, at=now + n), now + n)
    assert not q.care.reason


def test_resource_scaling(client, tmp_path):
    q = client.application.extensions["compute"]
    job = q.enqueue("index")
    job.update(approved=True, state="Queued")
    for i in range(100):
        (tmp_path / "Library" / str(i)).touch()
    now = int(time.time())
    q.observe(dict(HOST, temp=79, at=now), now)
    q.tick(now)
    assert job["count"] == 16
    q.observe(dict(HOST, temp=55, at=now + 5), now + 5)
    q.tick(now + 5)
    assert job["count"] == 80
    assert q.view()["care"]["threads"] == 2
    q.observe(dict(HOST, battery=False, temp=None, at=now), now)
    assert q.view()["care"]["threads"] == 1
    q.observe(dict(HOST, cpu=69, temp=55, at=now), now)
    assert q.view()["care"]["threads"] == 1
    args = playback.command(
        "src", dict(mode="transcode", width=100, height=80, kbps=800), "dest", threads=1
    )
    assert [args[i + 1] for i, x in enumerate(args) if x == "-threads"] == ["1", "1"]
