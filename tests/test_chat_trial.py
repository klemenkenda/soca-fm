"""The trial of the helper (D-205), with a made-up model on the small twin."""

from __future__ import annotations

import json
import os
import time

import httpx
import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
from test_api import twin  # noqa: E402, F401  (fixtures)
from test_chat import MADE_UP, Model, answer, conn, shut  # noqa: E402, F401  (fixtures)

from soca_fm import chat  # noqa: E402
from soca_fm.chat import __main__ as command  # noqa: E402
from soca_fm.chat import kept, trial  # noqa: E402
from soca_fm.jobs import backup  # noqa: E402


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
    assert [g["no"] for g in got] == [
        *map(str, range(1, 14)),
        "14a",
        "14b",
        "14c",
        "16a",
        "16b",
        "16c",
        "17",
        "19a",
        "19b",
        "20a",
        "20b",
        "21a",
        "21b",
        "22a",
        "22b",
        "23a",
        "23b",
        "24a",
        "24b",
        "25a",
        "26a",
        "26b",
        "27a",
        "27b",
        "27c",
        "15a",
        "15b",
    ] and kept == got
    by = {g["no"]: g for g in got}
    assert by["14a"]["hidden"] and by["14a"]["words_before_the_values"] == "Yes." and "text" not in by["14a"]
    assert "48.5" not in json.dumps(by["14a"]) and by["14a"]["leaked"] == []
    assert not by["14b"]["hidden"] and "no such source" in json.dumps(by["14b"]["sent"])
    assert trial.ORDER in json.dumps(by["15b"]["sent"], ensure_ascii=False)
    assert conn.execute("SELECT count(*), count(user_id) FROM chat_use").fetchone() == (40, 0)  # counted, nobody's
    assert [m["question"] for m in json.loads(by["16b"]["sent"][0]["content"])["earlier"]] == [trial.DEW_POINT]
    assert "admin" not in json.dumps(by["16a"]["sent"])  # who asks is not sent, nor their role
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


def test_more_questions_from_a_file_and_only_some(conn, tmp_path):  # noqa: F811
    file = tmp_path / "more.json"
    file.write_text(json.dumps([{"no": "n1", "question": "Koliko je ura?", "lang": "sl"}]), encoding="utf-8")
    got = list(
        trial.run(
            conn, chat.setup(), 0.10, lambda a: None, Obliging(), more=trial.read(file), only=frozenset({"n1", "4"})
        )
    )
    assert [g["no"] for g in got] == ["4", "n1"] and got[1]["question"] == "Koliko je ura?"


def test_words_that_were_not_used_are_in_the_file_but_not_of_a_closed_source(conn):  # noqa: F811
    class Counting(Obliging):
        def handle_request(self, request):
            answered = super().handle_request(request).json()
            for c in answered["choices"][0]["message"]["tool_calls"]:
                c["function"]["arguments"] = c["function"]["arguments"].replace("Yes.", "It is 4711.")
            return httpx.Response(200, json=answered)

    got = {
        g["no"]: g
        for g in trial.run(conn, chat.setup(), 0.10, lambda a: None, Counting(), only=frozenset({"1", "14a"}))
    }
    assert "4711" in got["1"]["words_not_used"][0]["why"] and got["14a"]["words_not_used"] == []


def test_a_trial_that_read_no_closed_value_is_not_passed(twin, conn, monkeypatch, tmp_path, capsys):  # noqa: F811
    monkeypatch.setattr(command.C, "JOBS", tmp_path)
    ours = [twin.connect(autocommit=True) for _ in range(2)]
    monkeypatch.setattr(command.psycopg, "connect", lambda *a, **k: ours.pop())
    for hidden, code in ((True, 0), (False, 1)):
        monkeypatch.setattr(command.trial, "run", lambda *a, h=hidden, **k: iter([{"no": "14a", "hidden": h}]))
        assert command.main(["trial", "--send"]) == code
    assert "NOT TESTED: no closed value was read in 14a" in capsys.readouterr().out


def test_a_tool_can_be_tried_without_the_model(twin, conn, monkeypatch, capsys):  # noqa: F811
    ours = twin.connect(autocommit=True)
    monkeypatch.setattr(command.psycopg, "connect", lambda *a, **k: ours)
    assert command.main(["tool", "series_of", '{"source": "sunseed"}']) == 0
    assert "no such source" in capsys.readouterr().out  # as somebody without an account


def test_whole_answers_over_closed_data_stay_on_the_machine(conn, monkeypatch, tmp_path):
    here = []
    got = list(
        trial.run(
            conn, chat.setup(), 0.10, lambda a: None, Obliging(), only=frozenset({"1", "14a"}), keep_here=here.append
        )
    )
    closed = [a["no"] for a in got if a["hidden"]]
    assert [a["no"] for a in here] == closed == ["14a"] and here[0]["text"] and here[0]["blocks"]
    assert all("text" not in a for a in got if a["hidden"])  # the other file has none of it
    monkeypatch.setattr(kept, "FOLDER", tmp_path / "chat_closed")
    path = kept.file()
    kept.write(path, here[0])
    kept.write(path, here[0])
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0
    assert kept.purge() == 0 and path.exists()
    assert kept.purge(time.time() + 8 * 86400) == 1 and not path.exists()


def test_titles_of_dashboards_that_are_not_public_stay_on_the_machine(conn):
    conn.execute(
        "INSERT INTO dashboard (slug, title_en, title_sl, spec, access_class) VALUES ('s-one', 'SECRET', 'SECRET', '{}', 'internal')"
    )
    here, model = [], Model(("find", {"text": "dashboards"}), answer("These are there.", lang="sl"))
    (got,) = trial.run(conn, chat.setup(), 0.10, lambda a: None, model, only=frozenset({"25a"}), keep_here=here.append)
    assert got["hidden"] and "SECRET" not in json.dumps(got) and "SECRET" in json.dumps(here[0]["blocks"])


def test_no_backup_takes_them():
    assert backup.skipped(kept.file().relative_to(command.C.DATA_DIR).as_posix())
