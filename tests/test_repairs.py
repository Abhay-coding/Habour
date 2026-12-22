import time

from harbor import recovery, repairs
from tests.test_recurring import inventory
from tests.test_recurring import service as service
from tests.test_server import client as client

DAY = 86400


def attempt(q, at, outcome, name="music", problem="Failed health check"):
    key = repairs.begin(q, at, name, problem, "Restarted the app", ["memory"], 1)
    repairs.finish(q, key, at + 600, outcome)
    return key


def test_temporary_fix_is_marked_when_the_problem_returns(client):
    q = client.application.extensions["compute"]
    now = time.time()
    attempt(q, now - 3 * DAY, "Verified")
    attempt(q, now - DAY, "Verified")
    rows = repairs.rows(q, now)
    assert rows[1]["returned"] and not rows[0]["returned"]
    assert rows[0]["conditions"] == ["memory"]
    lesson = repairs.lessons(q, now)[0]
    assert (lesson["tries"], lesson["lasted"], lesson["temporary"]) == (2, 1, 1)
    assert lesson["returns"] == round((2 * DAY - 600) / 3600, 1)
    # A return after more than a week is a new problem.
    attempt(q, now - 30 * DAY, "Verified", "db")
    attempt(q, now - 10 * DAY, "Verified", "db")
    assert not any(r["returned"] for r in repairs.rows(q, now) if r["name"] == "db")


def test_learning_only_makes_recovery_more_careful(client):
    q = client.application.extensions["compute"]
    now = time.time()
    text = "Docker health check failed. Check app logs."
    assert repairs.advice(q, "music", text, now) == {}
    for offset in range(3):
        attempt(q, now - (offset + 1) * 3600, "Failed")
    lesson = repairs.advice(q, "music", text, now)
    assert lesson["limit"] == 1 and "0 of 3" in lesson["text"]
    for offset in range(20):
        attempt(q, now - 20 * DAY - offset * 60, "Verified", "good")
    assert "limit" not in repairs.advice(q, "good", text, now)
    # Even a wrong lesson cannot add attempts or shorten the wait.
    rule = dict(attempts=3)
    assert (
        recovery.decide(rule, "failure", 1000, dict(limit=99, wait=0))
        == recovery.EXHAUSTED
    )
    rule = dict(attempts=0)
    recovery.decide(rule, "failure", 1000, dict(limit=99, wait=0))
    assert rule["due"] == 1000 + recovery.BACKOFF[0]


def run(s, now, **kw):
    return recovery.recover(
        None, None, {"one": s.rule}, inventory(), lambda msg: None, now, **kw
    )


def test_learned_limit_stops_after_one_restart(service):
    s = service
    advise = lambda name, text: dict(limit=1, text="Rarely helps")  # noqa: E731
    for now in (0, 60):
        run(s, now, advise=advise)
    assert len(s.calls) == 1
    s.healthy = False
    for now in (120, 180, 400, 800):
        alerts = run(s, now, advise=advise)
    assert len(s.calls) == 1 and "limit" in alerts["recovery-one"]
    assert s.rule["report"]["lesson"] == "Rarely helps"


def test_restart_waits_while_the_cause_remains(service):
    holds = {"one": "Storage is nearly full"}
    for now in (0, 60, 120, 400):
        run(service, now, holds=holds)
    assert not service.calls
    assert "Storage is nearly full" in service.rule["status"]
    run(service, 460)
    assert len(service.calls) == 1


def test_observation_period_delays_the_verdict(service):
    for now in (0, 60, 210, 360):
        run(service, now, observe=900)
    assert not service.rule["report"].get("resolved")
    for now in range(420, 961, 60):
        run(service, now, observe=900)
    assert service.rule["report"]["resolved"] == 960


def test_reports_become_records_once(client):
    q = client.application.extensions["compute"]
    now = int(time.time())
    rule = dict(
        name="music",
        report=dict(
            started=now - 600, attempts=0, diagnosis="Docker health check failed."
        ),
    )
    repairs.follow(q, "one", rule, now - 600)
    rule["report"].update(attempts=2)
    repairs.follow(q, "one", rule, now - 300)
    rule["report"]["resolved"] = now
    for _ in range(3):
        repairs.follow(q, "one", rule, now)
    (row,) = repairs.rows(q, now)
    assert row["outcome"] == "Verified" and row["attempts"] == 2
    assert row["action"] == "Restarted the app"
    # A fix by the owner is never credited to Harbor.
    rule["report"] = dict(
        started=now, attempts=0, diagnosis="Unexpected exit", owner=True, resolved=now
    )
    rule["report"].pop("resolved")
    repairs.follow(q, "one", rule, now)
    rule["report"]["resolved"] = now
    repairs.follow(q, "one", rule, now)
    assert repairs.rows(q, now)[0]["action"] == "Fixed by you"
    assert repairs.totals(q, now)["tries"] == 1


def test_unfinished_records_become_unknown(client):
    q = client.application.extensions["compute"]
    now = time.time()
    repairs.begin(q, now - 3 * DAY, "music", "x", "Restarted the app")
    repairs.abandon(q, now)
    assert repairs.rows(q, now)[0]["outcome"] == "Unknown"
    assert repairs.totals(q, now)["rate"] is None


def test_observation_choice_is_bounded(client):
    def post(value):
        return client.post(
            "/api/v1/autonomy", json=dict(action="observe", value=value)
        ).status_code

    assert post(900) == 200
    assert post(0) == 400 and post(True) == 400 and post("900") == 400
