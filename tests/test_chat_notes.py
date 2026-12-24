"""The notes of our pages about sources and sets, below the answers of the helper (D-209)."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

sys.path.insert(0, str(Path(__file__).parent))
from test_api import app, twin  # noqa: E402, F401  (fixtures)
from test_chat import CLOSED, DAYS, answer, conn, one, shut  # noqa: E402, F401  (fixtures)

from soca_fm.chat import notes, worker  # noqa: E402

READ = ("analyse", {"kind": "summary", "series_ids": [1], **DAYS})
NIGHT = "does not mean an empty road"


@pytest.fixture
def counters(conn):  # noqa: F811
    """The first open series as one of a camera counter."""
    conn.execute("UPDATE source SET name = 'published' WHERE name = 'arso_live'")
    conn.execute("UPDATE series SET key = 'published:telraam_town:1:car' WHERE series_id = 1")
    return conn


def test_every_rule_has_its_words_in_both_languages():
    rules = json.loads((notes.WEB / "sourceNotes.json").read_text(encoding="utf-8"))
    for code in [*rules["before"], *(c for _, c in rules["sets"])]:
        assert notes.text(code, "en") and notes.text(code, "sl"), code
    assert all(dt.datetime.fromisoformat(day).tzinfo for day in rules["before"].values())


def test_which_note_is_about_a_series():
    assert notes.code_of("published", "published:telraam_town:1:car") == "telraam"
    assert notes.code_of("published", "published:telraam_town:1:night") is None
    assert notes.code_of("published", "published:other:1") is None and notes.code_of("ehyd", "ehyd:1") == "ehyd"
    old, new = (dt.datetime(y, 1, 1, tzinfo=dt.UTC) for y in (2003, 2026))
    assert notes.code_of("eea_aq", "x", old) == "eea_aq" and notes.code_of("eea_aq", "x", new) is None


def test_without_the_files_there_are_no_notes(monkeypatch, tmp_path):
    monkeypatch.setattr(notes, "WEB", tmp_path)
    assert notes.code_of("ehyd", "ehyd:1") is None


@pytest.mark.parametrize("lang", ["en", "sl"])
def test_the_note_stands_below_the_answer_and_the_model_knows_it(counters, lang):
    turn, model = one(counters, READ, READ, answer("{r1.max}.", lang=lang), lang=lang)
    assert turn["written_by"] == "model" and turn["text"].endswith("\n" + notes.text("telraam", lang))
    assert turn["text"].count(notes.text("telraam", lang)) == 1
    told = [json.loads(m["content"]) for m in model.sent[-1]["messages"] if m["role"] == "tool"]
    hints = [t.get("what_to_know_of_these_data", {}) for t in told]
    assert ["telraam" in h for h in hints] == [True, False]  # once is enough
    assert "do not write it" in hints[0]["already_shown_below_your_answer"]


def test_it_stands_below_our_own_words_too(counters):
    turn, _ = one(counters, READ, answer("It was 987 there."))
    assert turn["written_by"] == "server" and NIGHT in turn["text"]


def test_other_series_have_none(conn):  # noqa: F811
    turn, model = one(conn, READ, answer("{r1.max}."))
    assert "\n" not in turn["text"] and "what_to_know_of_these_data" not in model.text


def test_what_was_tried_beside_the_answer_brings_no_note(counters):
    turn, _ = one(counters, READ, ("latest", {"series_ids": [2]}), answer("{r2.last}."))
    assert turn["written_by"] == "model" and NIGHT not in turn["text"]


def test_of_closed_data_the_model_is_told_no_note(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notes, "text", lambda code, lang: "Of closed things." if code == "sunseed" else None)
    turn, model = one(conn, ("series_of", {"source": "sunseed"}), CLOSED, answer("Up to {r1.max}."), user=21)
    assert turn["text"].endswith("\nOf closed things.") and turn["why"] == "hidden"
    assert "Of closed things" not in model.text and "what_to_know" not in model.text
    after, model = one(conn, answer("Yes.", outcome="nothing"), user=21, after=turn["id"], question="And before?")
    assert "Of closed things" not in model.text


def test_of_many_notes_two_stand_whole_and_the_others_are_links():
    class Desk:
        _sources = {c: {"title": f"Source {c}"} for c in ("ehyd", "pc_fvg", "geosphere")}

        def noted(self, used):
            return {c: (c, True) for c in self._sources}

    said, links = worker._of_the_data(Desk(), set(), "en")
    assert [s.split(":")[0] for s in said[:2]] == ["Source ehyd", "Source pc_fvg"] and len(said) == 3
    assert said[2] == "What to know of these sources stands on their pages: Source geosphere."
    assert [x["path"] for x in links] == ["/catalogue/sources/geosphere"]


def test_the_load_of_energy_charts_has_a_note_and_its_other_series_none():
    ec = "ec:si:public_power:"
    for key in ("load", "residual_load", "renewable_share_of_load"):
        assert notes.code_of("energy_charts", ec + key) == "energy_charts_load"
    assert notes.code_of("energy_charts", ec + "renewable_share_of_generation") is None
    assert notes.code_of("energy_charts", "ec:si:price_day_ahead") is None


def test_only_the_precipitation_of_arsos_daily_values_tells_of_its_day():
    daily = "arso:meteo:daily:1050:"
    assert notes.code_of("arso_meteo", daily + "padavine_klima") == "arso_daily_precipitation"
    for other in ("tmin", "tmax", "t2m_klima", "oblacnost", "trajanje_so", "sneg_novi", "sneg_skupni"):
        assert notes.code_of("arso_meteo", daily + other) is None
    assert notes.code_of("arso_meteo", "arso:meteo:monthly:1080:padavine_klima") is None
