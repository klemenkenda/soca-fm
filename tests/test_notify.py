"""Notifications (plan 11, part C): who is told what, once, within limits."""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import http.server
import json
import threading

import psycopg
import pytest
from test_rules import MIN, T0, Store

from soca_fm.rules import notify
from soca_fm.store import jobs


@pytest.fixture
def store(db_schema, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCA_FM_RULES_OUTBOUND", "")  # whatever this machine's secrets say
    s = Store(db_schema, tmp_path / "plain_rules.csv")
    try:
        yield s
    finally:
        s.conn.close()


class Outbox:
    """Stands for the channels: what would have been sent, and to whom."""

    def __init__(self, failing=()):
        self.sent: list[tuple[str, str, str, dict]] = []
        self.failing = set(failing)

    def __call__(self, sub, subject, body, payload):
        if sub.recipient in self.failing:
            raise ConnectionError("refused")
        self.sent.append((sub.recipient, subject, body, payload))

    def to(self):
        return sorted(r for r, *_ in self.sent)


def raise_one(store, key, value=300, minute=0):
    """A dose rate above the warning level (or the alarm level), and the engine's pass over it."""
    store.series(key, "radioaktivnost", "dose_rate")
    store.put(key, [(minute, 90), (minute + 30, value)])
    store.run(minute + 31)


def work(store, send, **kw):
    """Every job of the queue, as the worker does them."""
    out = []
    while (job := jobs.claim(notify.QUEUE, "test", conn=store.conn)) is not None:
        told = notify.handle(store.conn, job, send=send, site=kw.get("site", ""))
        (jobs.fail if told.failed else jobs.finish)(job["job_id"], *(["x"] if told.failed else []), conn=store.conn)
        out.append(told)
    return out


def statuses(store):
    q = "SELECT recipient, what, status FROM notification ORDER BY notification_id"
    return [tuple(r) for r in store.conn.execute(q)]


def test_a_hazard_goes_to_the_team_until_outbound_is_switched_on(store, monkeypatch):
    c = store.conn
    notify.subscribe(c, "team@example.org", team=True)
    notify.subscribe(c, "public@example.org", lang="en")
    notify.subscribe(c, "data@example.org", classes=("data",), team=True)
    notify.subscribe(c, "alarms@example.org", min_level="alarm", team=True)
    notify.subscribe(c, "pm@example.org", quantities=("pm10",), team=True)
    raise_one(store, "rad:1")
    out = Outbox()
    work(store, out)
    assert out.to() == ["team@example.org"]
    _, subject, body, payload = out.sent[0]
    assert subject == "[SOCA-DT] Opozorilo: Station rad:1: Dose rate: opozorilna raven"
    assert "Meja: 250" in body and "(opozorilna raven)" in body and "Poskusno delovanje" in body
    assert payload["what"] == "opened" and payload["alert"]["rule"] == "dose_rate_warning"
    # the same job once more (a worker that stopped before it finished it): nobody is told twice
    store.conn.execute("UPDATE job SET status = 'queued' WHERE queue = 'notify'")
    assert [t.skipped for t in work(store, out)] == [1] and len(out.sent) == 1
    monkeypatch.setenv("SOCA_FM_RULES_OUTBOUND", "1")
    store.conn.execute("UPDATE job SET status = 'queued' WHERE queue = 'notify'")
    work(store, out)
    assert out.to() == ["public@example.org", "team@example.org"]
    assert out.sent[1][1].startswith("[SOCA-DT] Warning: Station rad:1: Dose rate above the warning level")


def test_what_failed_is_tried_again_and_only_that(store):
    notify.subscribe(store.conn, "a@example.org", team=True)
    notify.subscribe(store.conn, "b@example.org", team=True)
    raise_one(store, "rad:1")
    out = Outbox(failing={"b@example.org"})
    (told,) = work(store, out)
    assert told.sent == 1 and told.failed and out.to() == ["a@example.org"]
    row = store.conn.execute("SELECT status, attempts FROM job WHERE queue = 'notify'").fetchone()
    assert row[0] == "queued"  # back in the queue, after a wait
    store.conn.execute("UPDATE job SET run_after = now() WHERE queue = 'notify'")
    out.failing.clear()
    work(store, out)
    assert out.to() == ["a@example.org", "b@example.org"]
    assert {s for *_, s in statuses(store)} == {"sent"}


def test_ten_an_hour_then_one_digest(store):
    notify.subscribe(store.conn, "team@example.org", team=True)
    for i in range(12):
        raise_one(store, f"rad:{i}")
    out = Outbox()
    work(store, out)
    assert len(out.sent) == notify.PER_HOUR and [s for *_, s in statuses(store)].count("held") == 2
    assert notify.digests(store.conn, send=out, site="") == 0  # the hour is still full
    store.conn.execute("UPDATE notification SET sent_at = sent_at - interval '61 minutes'")
    assert notify.digests(store.conn, send=out, site="https://example.org") == 1
    recipient, subject, body, payload = out.sent[-1]
    assert subject == "[SOCA-DT] še 2 opozoril" and body.count("https://example.org/alerts/") == 2
    assert payload["what"] == "digest" and len(payload["alerts"]) == 2
    assert [s for *_, s in statuses(store)].count("digest") == 2


def test_quiet_hours_let_only_alarms_through(store):
    notify.subscribe(store.conn, "night@example.org", team=True, quiet=("00:00", "23:59"))
    raise_one(store, "rad:1", 300)
    raise_one(store, "rad:2", 600)
    out = Outbox()
    work(store, out)
    assert [s[1] for s in out.sent] == ["[SOCA-DT] ALARM: Station rad:2: Dose rate: alarmna raven"]
    assert ("night@example.org", "opened", "quiet") in statuses(store)


def test_an_open_alarm_is_recalled_daily_until_somebody_acknowledges_it(store):
    notify.subscribe(store.conn, "team@example.org", team=True)
    raise_one(store, "rad:1", 600)
    out = Outbox()
    work(store, out)
    assert notify.reminders(store.conn) == 0  # told just now
    store.conn.execute("UPDATE notification SET sent_at = sent_at - interval '25 hours'")
    assert notify.reminders(store.conn) == 1 and notify.reminders(store.conn) == 0  # one job a day
    work(store, out)
    assert out.sent[-1][1].startswith("[SOCA-DT] ALARM: še vedno: ")
    store.conn.execute("UPDATE notification SET sent_at = sent_at - interval '25 hours'")
    alert_id = store.conn.execute("SELECT alert_id FROM alert WHERE level = 'alarm'").fetchone()[0]
    assert notify.acknowledge(store.conn, alert_id, "on duty", "looked at it")
    assert not notify.acknowledge(store.conn, alert_id, "on duty")  # once
    assert notify.reminders(store.conn) == 0
    a = store.alerts("a.level = 'alarm'")[0]
    assert a["state"] == "acknowledged"
    store.put("rad:1", [(60, 610)])  # the engine goes on with an acknowledged alert, and keeps the state
    store.run(61)
    assert store.alerts("a.level = 'alarm'")[0]["state"] == "acknowledged"


def test_a_webhook_is_signed_with_the_subscriptions_secret(store):
    got = {}

    class Hook(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            got["signature"] = self.headers["X-Soca-Signature"]
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.handle_request, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/hook"
        sid, secret = notify.subscribe(store.conn, url, channel="webhook", team=True, lang="en")
        assert len(secret) == 64
        raise_one(store, "rad:1")
        (told,) = work(store, notify.deliver)
    finally:
        server.server_close()
    assert told.sent == 1
    expected = hmac.new(secret.encode(), got["body"], hashlib.sha256).hexdigest()
    assert got["signature"] == f"sha256={expected}"
    body = json.loads(got["body"])
    assert (
        body["what"] == "opened" and body["alert"]["level"] == "warning" and body["alert"]["place"] == "Station rad:1"
    )
    sub = next(s for s in notify.subscriptions(store.conn) if s.subscription_id == sid)
    with pytest.raises(RuntimeError, match="SMS"):
        notify.deliver(dataclasses.replace(sub, channel="sms"), "s", "b", {})


def test_the_end_of_an_alert_is_news_too(store):
    notify.subscribe(store.conn, "team@example.org", team=True, lang="en")
    raise_one(store, "rad:1")
    store.put("rad:1", [(m, 90) for m in range(60, 121, 10)])
    store.run(121)
    out = Outbox()
    work(store, out)
    assert [s[1].split(":")[1].strip() for s in out.sent] == ["Station rad", "ended"]
    assert "Ended: " in out.sent[1][2] and "Began: 19 Dec 2026 11:30" in out.sent[1][2]


def test_the_subscriptions_are_checked():
    with pytest.raises(ValueError):
        notify.subscribe(None, "x", channel="pigeon")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        notify.subscribe(None, "x", classes=("weather",))  # type: ignore[arg-type]


def test_render_without_a_place_or_a_value():
    a = {
        "alert_id": 9, "class": "system", "level": "alarm", "title": "arso_live: no new data in 1 of 3 feeds",
        "text": "air: nothing for 25 min.", "opened_at": T0 - 20 * MIN, "closed_at": None, "evidence": {},
        "label_en": "collection problem", "label_sl": "težava pri zbiranju", "basis": "Own rule of the project (plan 11)",
        "basis_url": None,
    }  # fmt: skip
    subject, body = notify.render(a, "opened", "sl", "https://example.org")
    assert subject == "[SOCA-DT] ALARM: arso_live: no new data in 1 of 3 feeds"
    assert "Začetek: 19. 12. 2026 10:40" in body and body.rstrip().endswith("https://example.org/alerts/9")
    assert "Poskusno" not in body  # only hazards carry the word of test operation


@pytest.mark.parametrize("name", ["expected", "expected_values"])  # as stored until 28 December 2026, and since
def test_a_message_about_a_gap_is_not_one_about_a_forecast(name):
    a = {
        "alert_id": 9, "class": "data", "level": "warning", "title": "Station: PM10: more than half missing", "text": None,
        "opened_at": T0, "closed_at": None, "evidence": {"values": 9, name: 24.0}, "place": "Station",
        "quantity_en": "PM10", "quantity_sl": "delci PM10", "label_en": "gap", "label_sl": "vrzel", "basis": None,
    }  # fmt: skip
    assert notify.title(a, "en") == a["title"] and notify.title(a, "sl") == "Station: delci PM10: vrzel"
    assert "Station: delci PM10: vrzel" in notify.render(a, "opened", "sl")[0]
    ahead = {**a, "evidence": {"expected": {"label_sl": "dnevna meja"}}}
    assert notify.title(ahead, "sl") == "Station: delci PM10: napovedano nad pragom (dnevna meja)"


# ------------------------------------------------------------------ the assistant's assessment (D-203)
ANSWER = {
    "what": {"en": "Sensors are silent.", "sl": "Senzorji molčijo."}, "cause": None, "sure": "unknown", "urgency": "watch",
    "passes": "yes", "next": {"en": "Wait an hour.", "sl": "Počakajte eno uro."}, "command": None,
}  # fmt: skip


@pytest.fixture
def assisted(store, monkeypatch):
    """The assistant is on, and nobody works: the tests answer themselves. A silent sensor, and who hears of it."""
    from soca_fm.jobs import report

    for k, v in {"ON": "1", "MODEL": "some/model"}.items():
        monkeypatch.setenv(f"SOCA_FM_ASSIST_{k}", v)
    monkeypatch.setenv("SOCA_FM_OPENROUTER_KEY", "sk-invented")
    monkeypatch.setattr(report, "machines", lambda: [])
    c = store.conn
    notify.subscribe(c, "team@example.org", classes=("data", "hazard"), team=True)
    notify.subscribe(c, "english@example.org", classes=("data",), team=True, lang="en")
    notify.subscribe(c, "outside@example.org", classes=("data",))
    notify.subscribe(c, "https://hook.example", "webhook", classes=("data",), team=True)
    out = Outbox()
    monkeypatch.setattr(notify, "deliver", out)
    monkeypatch.setattr(notify.handle, "__defaults__", (out, "", None))
    return store, out


def silent(store, key, rule="stale", tell=True):
    store.series(key, "arso_live", "air_temperature")
    alert = store.conn.execute(
        "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title) "
        "SELECT r.rule_id, r.class, 'warning', s.series_id, s.entity_id, 'series:' || s.series_id, now(), 'Silent ' || s.key "
        "FROM rule r, series s WHERE r.code = %s AND s.key = %s RETURNING alert_id",
        [rule, key],
    ).fetchone()[0]
    if tell:
        jobs.enqueue(notify.QUEUE, "alert_opened", {"alert_id": alert, "what": "opened"}, conn=store.conn)
    return alert


def answer(store, **changes):
    row = {"state": "done", "answer": json.dumps(ANSWER), "error": None, **changes}
    store.conn.execute(
        "UPDATE assessment SET state = %s, answer = %s, error = %s, made_at = now()",
        [row["state"], row["answer"], row["error"]],
    )


def asked(store):
    return store.conn.execute("SELECT count(*), bool_and(for_mail) FROM assessment").fetchone()


def test_the_mail_to_the_team_carries_the_assessment(assisted):
    store, out = assisted
    silent(store, "t:1")
    waiting: list = []
    assert notify._queue(store.conn, "w", waiting) == 1 and len(waiting) == 1 and not out.sent
    assert notify._queue(store.conn, "w", waiting) == 0 and not out.sent  # still no answer
    answer(store)
    notify._queue(store.conn, "w", waiting)
    body = {to: text for to, _, text, _ in out.sent}
    assert len(out.sent) == 4 and not waiting and asked(store) == (1, True)
    assert "Senzorji molčijo." in body["team@example.org"] and "Počakajte eno uro." in body["team@example.org"]
    assert "Wait an hour." in body["english@example.org"] and "no new values: arso_live" in body["english@example.org"]
    assert "ni novih vrednosti: arso_live" in body["team@example.org"]
    for other in ("outside@example.org", "https://hook.example"):  # the assessment is for the team, in mails
        assert "pomočnik" not in body[other] and "assistant" not in body[other]
    assert store.conn.execute("SELECT status FROM job").fetchall() == [("done",)]


def test_a_storm_is_one_question_and_holds_nobody_up(assisted):
    store, out = assisted
    for n in range(4):
        silent(store, f"t:{n}")
    raise_one(store, "rad:1", minute=0)  # a hazard comes after them
    waiting: list = []
    notify._queue(store.conn, "w", waiting)
    assert asked(store)[0] == 1 and len(waiting) == 4
    assert [s for _, s, *_ in out.sent if "Station rad:1" in s]  # it did not wait for the others
    silent(store, "t:late")
    answer(store)
    notify._queue(store.conn, "w", waiting)
    assert not waiting and asked(store)[0] == 1
    team = [body for to, _, body, _ in out.sent if to == "team@example.org" and "Senzorji molčijo." in body]
    assert len(team) == 5 and all("arso_live (4)" in body for body in team)


def test_a_message_goes_without_an_assessment_when_none_comes(assisted, monkeypatch):
    store, out = assisted
    monkeypatch.setattr(notify, "ASSESS_S", 0.0)
    silent(store, "t:1")
    notify._queue(store.conn, "w", waiting := [])
    assert (
        not waiting and "odgovora ni bilo pravočasno" in dict((to, b) for to, _, b, _ in out.sent)["team@example.org"]
    )
    # a limit that is reached is said, and not asked again for the next alert of the storm
    answer(store, state="failed", answer=None, error="limit_day")
    silent(store, "t:2")
    notify._queue(store.conn, "w", waiting)
    assert "dosežena je meja stroškov" in [b for to, _, b, _ in out.sent if to == "team@example.org"][-1]
    assert asked(store)[0] == 1


def tell(store, alert, what):
    jobs.enqueue(notify.QUEUE, f"alert_{what}", {"alert_id": alert, "what": what}, conn=store.conn)


def test_the_end_does_not_overtake_the_beginning(assisted):
    store, out = assisted
    alert, other = silent(store, "t:1"), silent(store, "t:2")
    notify._queue(store.conn, "w", waiting := [])
    assert len(waiting) == 2 and not out.sent
    store.conn.execute("UPDATE alert SET state = 'closed', closed_at = now() WHERE alert_id = %s", [alert])
    tell(store, alert, "closed")
    notify._queue(store.conn, "w", waiting)
    got = [(payload["what"], body) for to, _, body, payload in out.sent if to == "team@example.org"]
    assert [what for what, _ in got] == ["opened", "closed"] and "odgovora ni bilo pravočasno" in got[0][1]
    assert [w.job["payload"]["alert_id"] for w in waiting] == [other]  # the other one still waits


def test_a_higher_level_does_not_overtake_the_lower_one(assisted):
    store, out = assisted
    notify.subscribe(store.conn, "system@example.org", classes=("system",), team=True)
    low, high = (
        store.conn.execute(
            "INSERT INTO alert (rule_id, class, level, subject, opened_at, title) SELECT rule_id, class, level, "
            "'scheduler:stale:x', now(), code FROM rule WHERE code = %s RETURNING alert_id",
            [code],
        ).fetchone()[0]
        for code in ("scheduler_warning", "scheduler_alarm")
    )
    tell(store, high, "escalated")
    low_job = {"job_id": 0, "kind": "alert_opened", "payload": {"alert_id": low, "what": "opened"}}
    notify._queue(store.conn, "w", waiting := [notify.Waiting(low_job, 999, float("inf"))])
    assert [payload["alert"]["alert_id"] for *_, payload in out.sent] == [low, high] and not waiting


def test_a_slow_query_of_the_assistant_does_not_stop_the_worker(assisted, monkeypatch):
    store, out = assisted

    def slow(conn, _):
        raise psycopg.errors.QueryCanceled("statement timeout")

    monkeypatch.setattr(notify.message, "ready", slow)
    silent(store, "t:1")
    notify._queue(store.conn, "w", waiting := [])
    assert len(out.sent) == 4 and not waiting

    def lost(conn, _):
        conn.close()
        raise psycopg.OperationalError("gone")

    monkeypatch.setattr(notify.message, "ready", lost)
    silent(store, "t:2")
    with pytest.raises(psycopg.OperationalError):  # then the worker connects anew and takes the job up again
        notify._queue(store.conn, "w", waiting)
    assert len(out.sent) == 4


@pytest.mark.parametrize("broken", ["begin", "ready", "text"])
def test_whatever_breaks_in_the_assistant_the_message_goes(assisted, monkeypatch, broken):
    store, out = assisted

    def fail(*_):
        raise ValueError("odd")

    monkeypatch.setattr(notify.message, broken, fail)
    monkeypatch.setattr(notify, "ASSESS_S", 0.0)
    silent(store, "t:1")
    notify._queue(store.conn, "w", waiting := [])
    assert len(out.sent) == 4 and not waiting and all("omočnik" not in b for _, _, b, _ in out.sent)


def test_nobody_is_asked_for_nothing(assisted, monkeypatch):
    store, out = assisted
    raise_one(store, "rad:1")  # a hazard
    notify._queue(store.conn, "w", waiting := [])
    alert = silent(store, "t:1", tell=False)
    jobs.enqueue(notify.QUEUE, "alert_closed", {"alert_id": alert, "what": "closed"}, conn=store.conn)
    notify._queue(store.conn, "w", waiting)
    assert asked(store)[0] == 0 and not waiting and out.sent
    monkeypatch.setenv("SOCA_FM_ASSIST_ON", "")  # off: no question, no word of it
    silent(store, "t:2")
    notify._queue(store.conn, "w", waiting)
    assert asked(store)[0] == 0 and not waiting and all("omočnik" not in b for _, _, b, _ in out.sent)


def test_an_alert_of_the_scheduler_uses_the_answer_its_mail_had(assisted, monkeypatch):
    from soca_fm.assist import ask, message
    from soca_fm.config import get_settings
    from soca_fm.jobs import report

    store, _ = assisted
    role = get_settings().role
    p = {"key": "stale:arso_live", "job": "arso_live", "level": "critical", "title": "t", "text": "x", "since": 1.0}
    monkeypatch.setattr(report, "machines", lambda: [{"role": role, "here": True, "alerts": [p], "jobs": {}}])
    first = ask.request(store.conn, "problem", role, "stale:arso_live", None, for_mail=True)
    alert = {"alert_id": 1, "class": "system", "subject": "scheduler:stale:arso_live"}
    assert message.begin(store.conn, alert) == first and asked(store)[0] == 1
    assert message.begin(store.conn, {**alert, "subject": "scheduler:stale:gone"}) is None
