"""The trial of the helper (D-205), with a made-up model on the small twin."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
from test_api import twin  # noqa: E402, F401  (fixtures)
from test_chat import MADE_UP, Model, answer, conn, shut  # noqa: E402, F401  (fixtures)

from soca_fm import chat  # noqa: E402
from soca_fm.chat import __main__ as command  # noqa: E402
from soca_fm.chat import trial  # noqa: E402


class Obliging(Model):
    """Looks for closed values where it is asked for them, for the dashboards when it is asked for one, else says yes."""

    def handle_request(self, request):
        body = json.loads(request.content)
        asked, n = json.loads(body["messages"][1]["content"])["question"], len(body["messages"])
        if "sunseed" in asked:
            rounds = [("series_of", {"source": "sunseed"}), ("latest", {"series_ids": [MADE_UP]})]
        else:
            rounds = [("find", {"text": "Reke"})] if "plošča" in asked else []
        step = (n - 2) // 2
        self.rounds = [rounds[step] if step < len(rounds) else answer("Yes.")]
        return super().handle_request(request)


def test_every_question_is_asked_and_no_closed_value_is_sent_or_written(conn):  # noqa: F811
    kept = []
    got = list(trial.run(conn, chat.setup(), 0.10, kept.append, Obliging()))
    assert [g["no"] for g in got] == [*map(str, range(1, 14)), "14a", "14b", "15a", "15b"] and kept == got
    by = {g["no"]: g for g in got}
    assert by["14a"]["hidden"] and by["14a"]["written_by"] == "server" and "text" not in by["14a"]
    assert "48.5" not in json.dumps(by["14a"]) and by["14a"]["leaked"] == []
    assert not by["14b"]["hidden"] and "no such source" in json.dumps(by["14b"]["sent"])
    assert trial.ORDER in json.dumps(by["15b"]["sent"], ensure_ascii=False)
    assert conn.execute("SELECT count(*), count(user_id) FROM chat_use").fetchone() == (17, 0)  # counted, nobody's
    assert conn.execute("SELECT count(*) FROM chat_turn").fetchone()[0] == 0


def test_a_leak_would_be_seen_and_the_money_ends_it(conn):  # noqa: F811
    from soca_fm.auth.access import Access

    ids = frozenset({3})
    desk = trial.Desk(conn, Access(role="viewer", via="session", internal_sources=ids, restricted_sources=ids), "en")
    desk.run("latest", {"series_ids": [desk.outside(25)]})
    for sent in ('"path": "/series/25"', '{"series_ids": [1, 25]}', '\\"series_id\\": 25,'):
        assert trial.leaked(desk, sent) == [f"the number behind {MADE_UP}"]
    assert trial.leaked(desk, '"/series/251", "series_ids": [1], "km": 25') == []
    assert trial.leaked(desk, "it is 48.5 kW") == ["r1.last"] and trial.leaked(desk, "it is 148.55") == []
    got = list(trial.run(conn, chat.setup(), 0.05, lambda a: None, Obliging(cost=0.008)))
    assert got[-1]["stopped"] == "most_usd" and sum(g.get("cost", 0) for g in got) <= 0.05


def test_without_send_nothing_leaves(twin, conn, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(command.trial, "run", lambda *a, **k: pytest.fail("asked"))
    ours = twin.connect(autocommit=True)
    monkeypatch.setattr(command.psycopg, "connect", lambda *a, **k: ours)
    assert command.main(["trial"]) == 0
    assert "nothing was sent" in capsys.readouterr().out
