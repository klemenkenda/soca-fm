"""The helper on alerts and missing data (D-209): what the person sees is on the page, and the model gets no more than anybody."""

import datetime as dt
import json

import pytest

pytest.importorskip("psycopg")

from test_chat_tools import ALL, GRANTED, NOW, PERSON, Desk, desk, twin  # noqa: E402, F401  (fixture)

from soca_fm.api import missing as counted  # noqa: E402
from soca_fm.auth.access import SCOPES, Access  # noqa: E402
from soca_fm.chat import states, words  # noqa: E402

BOSS = Access(user_id=4, role="admin", via="session", everything=True, classes=ALL, scopes=frozenset(SCOPES))
DAY = dt.date(2026, 1, 2)


def add(conn, title, level="warning", cls="hazard", series=1, entity=1, hours=1, subject="series:1", state="open"):
    conn.execute(
        "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, state, opened_at, closed_at, title) "
        "SELECT rule_id, %s, %s, %s, %s, %s, %s, %s, %s, %s FROM rule WHERE code = 't_high'",
        [cls, level, series, entity, subject, state, NOW - dt.timedelta(hours=hours), None if state == "open" else NOW, title],
    )  # fmt: skip


def closed_series(conn):
    return conn.execute(
        "SELECT series_id, entity_id FROM series WHERE access_class = 'internal' ORDER BY 1 LIMIT 1"
    ).fetchone()


def test_public_alerts_are_told_to_somebody_without_rights(twin):  # noqa: F811
    twin.execute("DELETE FROM alert")
    add(twin, "Station 1: high", hours=2)
    add(twin, "Station 1: very high", "alarm", hours=5, subject="series:1b")
    add(twin, "OLD", hours=9, state="closed")
    series, place = closed_series(twin)
    add(twin, "SECRET closed", "alarm", series=series, entity=place, subject="series:x")
    add(twin, "SECRET data", cls="data", subject="series:1c")
    add(twin, "SECRET system", cls="system", series=None, entity=None, subject="scheduler:disk")
    d = desk(twin)
    got = d.run("alerts", {})
    v = got["results"][0]["values"]
    assert (v["n"], v["alarm"], v["warning"]) == (2, 1, 1) and v["gravest"] == "Station 1: very high"
    assert [a["title"] for a in got["newest_first"]] == ["Station 1: high", "Station 1: very high"]
    assert "SECRET" not in json.dumps([got, d.blocks], default=str) and "official" in got["say"]
    assert words.fill("Open: {r1.n}, the gravest is {r1.gravest}.", d.results, "?", d.names, "en", d.days, d.counts)
    assert desk(twin).run("alerts", {"least": "alarm"})["results"][0]["values"]["n"] == 1
    assert desk(twin).run("alerts", {"state": "closed"})["results"][0]["values"]["n"] == 1


@pytest.mark.parametrize("who", [GRANTED, BOSS], ids=["granted", "admin"])
def test_the_model_cannot_tell_whether_there_are_closed_alerts(twin, who):  # noqa: F811
    twin.execute("DELETE FROM alert")
    series, place = closed_series(twin)
    told = []
    for add_more in (
        lambda: None,
        lambda: add(twin, "SECRET closed", "alarm", series=series, entity=place, subject="series:x"),
    ):
        add_more()
        for asked in ({}, {"near": 1, "km": 1}, {"about": "data"}, {"state": "all"}):
            told.append(json.dumps(Desk(twin, who, "en", now=NOW).run("alerts", asked)))
    half = len(told) // 2
    assert told[:half] == told[half:] and "SECRET" not in "".join(told)
    d = Desk(twin, who, "en", now=NOW)
    assert "gravest" in d.run("alerts", {})["results"][0]["values_not_shown_to_you"]
    assert d.results["r1"].hidden and d.results["r1"].values["n"].x == 1  # the page has it
    assert "SECRET closed" in json.dumps(d.blocks, default=str)


def test_alerts_around_a_place_of_a_quantity_and_of_admins_only(twin):  # noqa: F811
    twin.execute("DELETE FROM alert")
    add(twin, "here")
    add(twin, "far", series=None, entity=6, subject="entity:6")
    add(twin, "celje_cuts is silent", cls="system", series=None, entity=None, subject="source:celje_cuts")
    d = desk(twin)
    assert [a["title"] for a in d.run("alerts", {"near": 1, "km": 5})["newest_first"]] == ["here"]
    assert "error" in desk(twin).run("alerts", {"near": 99999})
    d = Desk(twin, BOSS, "en", now=NOW)
    d.run("alerts", {})
    assert d.results["r1"].values["n"].x == 2 and "celje" not in json.dumps(d.blocks, default=str)
    code = twin.execute(
        "SELECT q.code FROM series s JOIN quantity q USING (quantity_id) WHERE series_id = 1"
    ).fetchone()[0]
    d = desk(twin)
    assert [a["title"] for a in d.run("alerts", {"quantity": code})["newest_first"]] == ["here"]


def test_more_alerts_than_can_be_read_are_not_counted_wrongly(twin, monkeypatch):  # noqa: F811
    """The number of those that were read would be told as the number of all, and what is older would be missing."""
    twin.execute("DELETE FROM alert")
    for i in range(3):
        add(twin, f"alert {i}", subject=f"series:{i}", state="closed", hours=i + 1)
    monkeypatch.setattr(states, "MOST", 3)
    assert desk(twin).run("alerts", {"state": "closed"})["results"][0]["values"]["n"] == 3
    monkeypatch.setattr(states, "MOST", 2)
    told = []
    for who in (PERSON, BOSS):
        d = Desk(twin, who, "en", now=NOW)
        told.append(d.run("alerts", {"state": "closed"}))
        assert not d.results and not d.blocks
    assert told[0] == told[1] and "fewer days" in told[0]["error"]


def test_the_alerts_are_of_this_site_not_of_this_town(twin):  # noqa: F811
    """Slovenian: the model wrote "tega mesta", of this town."""
    assert "opozorila te strani" in Desk(twin, PERSON, "sl", now=NOW).run("alerts", {})["say"]


def a_row(source, missing, code="not_run", **more):
    cell = {"start": DAY, "missing": missing, "why": {"code": code, "n": 1, "of": 9}}
    return {"source": source, "feed": "", "live": True, "due": 100, "missing": missing, "complete": missing < 2, "last": NOW,
            "cells": [cell], **more}  # fmt: skip


def test_what_is_missing_stays_on_the_page_of_operators(twin, monkeypatch):  # noqa: F811
    names = [r[0] for r in twin.execute("SELECT name FROM source ORDER BY source_id").fetchall()]
    rows = [a_row(names[0], 25), a_row(names[1], 0), a_row("celje_cuts", 90)]
    monkeypatch.setattr(counted, "overview", lambda *a: {"rows": rows})
    for who in (PERSON, GRANTED):
        d = Desk(twin, who, "en", now=NOW)
        got = d.run("missing", {})
        assert list(got) == ["nothing"] and not d.results and not d.blocks
        assert "Never say that nothing was found" in got["nothing"]
    d = Desk(twin, BOSS, "sl", now=NOW)
    got = d.run("missing", {})
    v = d.results["r1"].values
    assert "the last 31 days" in got["counted_over"] and "31" in d.counts and "what" not in v
    assert (
        v["missing_share"].x == 0.125 and v["worst"].x == names[0] and v["reason"].x == "naš prenos ni tekel po načrtu"
    )
    assert (v["sources"].x, v["sources_with_gaps"].x) == (2, 1)
    assert d.results["r1"].hidden and "values" not in got["results"][0] and names[0] not in json.dumps(got)
    assert d.blocks[0]["rows"] == [[names[0], 25.0, "naš prenos ni tekel po načrtu"]] and "/ops/missing" in d.links
    # with nothing missing the model is told the same
    monkeypatch.setattr(counted, "overview", lambda *a: {"rows": [a_row(names[0], 0)]})
    assert Desk(twin, BOSS, "sl", now=NOW).run("missing", {}) == got


def test_what_is_missing_of_one_source_names_its_places_here_only(twin, monkeypatch):  # noqa: F811
    name = twin.execute("SELECT name FROM source ORDER BY source_id LIMIT 1").fetchone()[0]
    row = a_row(name, 10, "unknown")
    places = [
        {"name": "Station 2", "missing": 9, "cells": row["cells"]},
        {"name": "Station 1", "missing": 1, "cells": []},
    ]
    monkeypatch.setattr(counted, "overview", lambda *a: {"rows": [row]})
    monkeypatch.setattr(counted, "detail", lambda *a: {"places": places})
    d = Desk(twin, BOSS, "en", now=NOW)
    got = d.run("missing", {"source": name})
    v = d.results["r1"].values
    assert (v["worst_place"].x, v["places_with_gaps"].x, v["reason"].x) == ("Station 2", 2, "not known")
    assert "Station" not in json.dumps(got)
    assert "error" in Desk(twin, BOSS, "en", now=NOW).run("missing", {"source": "celje_cuts"})
    monkeypatch.setattr(counted, "overview", lambda *a: {"rows": []})
    assert "not counted" in Desk(twin, BOSS, "en", now=NOW).run("missing", {"source": name})["nothing"]


def test_the_counts_come_from_the_page_itself(twin):  # noqa: F811
    for span in ("day", "month", "year"):
        assert "error" not in Desk(twin, BOSS, "en", now=NOW).run("missing", {"span": span})
    assert states.sees_more(Desk(twin, BOSS, "en", now=NOW)) and not states.sees_more(desk(twin))
