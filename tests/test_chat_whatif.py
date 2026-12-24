"""The helper on saved scenarios (D-209): their results stay here, and who may not see them learns nothing."""

import json

import pytest

pytest.importorskip("psycopg")

from test_chat_tools import ADMIN, NOW, Desk, desk, twin  # noqa: E402, F401  (fixture)


def save(conn, title, value=1234.0, status="done", type_="exposure", **more):
    total = {"indicator": "people_in_area", "unit": "persons", "claim": "count", "value": value, **more}
    area = {"indicator": "footprint_km2", "unit": "km2", "claim": "count", "value": 2.5}
    gone = {"indicator": "of_an_older_version", "unit": "km", "claim": "count", "value": 1}
    summary = {"headline": [total, area, gone], "limits": [{"code": "L", "en": "Not a forecast.", "sl": "Ni napoved."}]}
    conn.execute(
        "WITH s AS (INSERT INTO scenario (type, title, spec, owner) VALUES (%s, %s, '{}', 'SECRET owner') RETURNING scenario_id) "
        "INSERT INTO scenario_run (scenario_id, status, base_time, finished_at, summary) SELECT scenario_id, %s, now(), now(), %s FROM s",
        [type_, title, status, json.dumps(summary) if status == "done" else "{}"],
    )


def test_the_newest_finished_run_with_its_limits(twin):  # noqa: F811
    save(twin, "SECRET flood of the valley")
    save(twin, "SECRET other", value=77.0)
    save(twin, "SECRET not finished", status="failed")
    d = Desk(twin, ADMIN, "en", now=NOW)
    got = d.run("scenarios", {})
    assert d.results["r1"].hidden and d.results["r1"].values["people_in_area"].x == 77.0
    assert {"people_in_area", "footprint_km2", "title"} <= set(got["results"][0]["values_not_shown_to_you"])
    assert "what" not in got["results"][0]["values_not_shown_to_you"] and "65" in d.counts
    assert (
        "SECRET" not in json.dumps(got)
        and "77" not in json.dumps(got)
        and "never that they are flooded" in got["how_to_say_it"][0]
    )
    assert [r[1] for r in d.blocks[0]["rows"]] == [77.0, 2.5] and d.blocks[1]["rows"] == [["Not a forecast."]]
    assert "SECRET owner" not in json.dumps(d.blocks)
    d = Desk(twin, ADMIN, "sl", now=NOW)
    d.run("scenarios", {"words": "flood"})
    assert d.results["r1"].values["people_in_area"].x == 1234.0 and d.blocks[1]["rows"] == [["Ni napoved."]]


def test_too_few_people_are_never_a_number(twin):  # noqa: F811
    save(twin, "drawn", value=None, below=10)
    d = Desk(twin, ADMIN, "sl", now=NOW)
    d.run("scenarios", {"type": "exposure"})
    assert d.results["r1"].values["people_in_area"].x == "manj kot 10" and d.blocks[0]["rows"][0][1] == "manj kot 10"


def test_who_may_not_see_them_gets_the_same_as_when_there_are_none(twin):  # noqa: F811
    none = desk(twin).run("scenarios", {})
    save(twin, "SECRET")
    d = desk(twin)
    assert d.run("scenarios", {}) == none == desk(twin).run("scenarios", {"words": "SECRET"})
    assert d.none_open and not d.results and not d.blocks
