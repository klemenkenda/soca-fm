"""The tools of the helper (D-205) on the small twin: what the model is told, and what only the person sees."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

pytest.importorskip("psycopg")

from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.auth.access import Access
from soca_fm.chat import compute, tools, words
from soca_fm.chat.tools import Desk

TWIN = Path(__file__).parent / "fixtures" / "twin_small.sql"
MADE_UP = tools.MADE_UP + 1  # the first closed series of a question
NOW = dt.datetime(2026, 1, 3, tzinfo=dt.UTC)
DAYS = {"first_day": "2026-01-01", "last_day": "2026-01-03"}
PERSON = Access(user_id=1, role="viewer", via="session")
GRANTED = Access(
    classes=frozenset({"public", "restricted", "internal"}),
    user_id=2,
    role="viewer",
    via="session",
    internal_sources=frozenset({3}),
    restricted_sources=frozenset({3}),
)
ALL = frozenset({"public", "restricted", "internal"})
ADMIN = Access(user_id=3, role="admin", via="session", everything=True, classes=ALL)


@pytest.fixture
def twin(db):
    db.execute(TWIN.read_text(encoding="utf-8"))
    return db


def desk(conn, access=PERSON, lang="en"):
    return Desk(conn, access, lang, now=NOW)


def analyse(d, kind, ids, **more):
    return d.run("analyse", {"kind": kind, "series_ids": ids, **DAYS, **more})


def test_find_pages_places_and_quantities(twin):
    d = desk(twin)
    assert "/licences" in [p["path"] for p in d.run("find", {"text": "licence"})["pages"]]
    got = d.run("find", {"text": "Station 3"})
    assert got["places"][0]["place"] == 3 and d.links["/entities/3"] == "Station 3"
    (flow,) = desk(twin, lang="sl").run("find", {"text": "pretok"})["quantities"]
    assert (flow["code"], flow["name"]) == ("discharge", "Pretok") and flow["sources"][0]["licence"] == "CC BY 4.0"
    assert "nothing" in d.run("find", {"text": "qqqq"})
    ops = {"text": "machines"}
    assert "pages" not in d.run("find", ops) and "/ops" in [
        p["path"] for p in desk(twin, ADMIN).run("find", ops)["pages"]
    ]


def test_series_of_a_place_and_around_it(twin):
    d = desk(twin)
    got = d.run("series_of", {"place": 1, "quantity": "discharge"})["series"]
    assert [(s["series_id"], s["unit"], s["what"]) for s in got] == [(7, "m³/s", "Discharge, Station 1")]
    near = d.run("series_of", {"near": 3, "quantity": "pm10", "km": 12})["series"]
    assert near[0]["series_id"] == 15 and {s["series_id"] for s in near} == {14, 15, 16}  # the nearest first
    assert "error" in d.run("series_of", {"quantity": "pm10"})


def test_a_place_that_has_ended_is_not_offered_but_can_be_read(twin):
    def listed(d):
        return {
            "found": [p["place"] for p in d.run("find", {"text": "Station 3"}).get("places", [])],
            "near": {s["series_id"] for s in d.run("series_of", {"near": 3, "quantity": "pm10", "km": 12})["series"]},
            "source": {s["series_id"] for s in d.run("series_of", {"source": "eea_aq", "quantity": "pm10"})["series"]},
        }

    assert listed(desk(twin)) == {"found": [3], "near": {14, 15, 16}, "source": set(range(13, 19))}
    assert "place_ended" not in desk(twin).run("series_of", {"place": 3})
    assert "of_places_that_ended" not in desk(twin).run("latest", {"series_ids": [15]})
    twin.execute("UPDATE entity SET valid_to = '2027-01-20' WHERE entity_id = 3")
    assert listed(desk(twin)) == {"found": [], "near": {14, 16}, "source": {13, 14, 16, 17, 18}}
    d = desk(twin)
    got = d.run("series_of", {"place": 3, "quantity": "pm10"})
    assert [s["series_id"] for s in got["series"]] == [15] and got["place_ended"] == "2027-01-20"
    told = [{"series_id": 15, "place_ended": "2027-01-20"}]
    assert d.run("latest", {"series_ids": [15, 14]})["of_places_that_ended"] == told
    read = analyse(d, "summary", [15])
    assert read["of_places_that_ended"] == told and read["results"][0]["values"]["n"] > 0
    for lang, text in (("en", "It ended on 20 January 2027."), ("sl", "Od 20. 1. 2027 je ni več.")):
        assert words.fill(text, d.results, "?", d.names, lang, d.days) == text
    # that a closed place has ended is not told
    twin.execute("UPDATE entity SET valid_to = '2027-01-20' WHERE entity_id = 9")
    d = desk(twin, GRANTED)
    d.run("series_of", {"place": 9})
    shut = d.run("latest", {"series_ids": [MADE_UP]})
    assert shut["results"][0]["values_not_shown_to_you"] and "2027" not in json.dumps(shut)


def test_quantities_in_the_words_of_people(twin):
    d = desk(twin)
    for said in ("discharge", "Pretok", "flow", "river flow"):
        assert [s["series_id"] for s in d.run("series_of", {"place": 1, "quantity": said})["series"]] == [7]
    assert {s["quantity"] for s in d.run("series_of", {"place": 1, "quantity": "temperature"})["series"]} == {
        "air_temperature"
    }
    assert "no such quantity" in d.run("series_of", {"place": 1, "quantity": "happiness"})["error"]


def test_a_place_without_series_says_what_is_measured_around(twin):
    d = desk(twin)
    around = d.run("series_of", {"near": 8, "km": 50})  # a river without a station of its own
    assert {m["quantity"] for m in around["measured_around"]} >= {"air_temperature", "discharge", "pm10"}
    assert all(m["km"] <= 50 and m["place"] <= 6 for m in around["measured_around"])
    got = d.run("series_of", {"place": 7, "quantity": "pm10"})  # the municipality itself measures nothing
    assert "not_at_this_place" in got and got["series"][0]["km"] <= got["series"][-1]["km"]
    assert "nothing" in d.run("series_of", {"place": 9, "quantity": "pm10"})  # not public: not confirmed
    assert "measured_around" not in d.run("series_of", {"place": 9})


def test_the_nearest_are_found_among_many_and_the_live_ones_first(twin):
    """The stations come in the order of their numbers: the nearest may be the last of them."""
    twin.execute(
        "WITH e AS (INSERT INTO entity (type, name, geom) SELECT 'station', 'Far ' || i, ST_SetSRID(ST_MakePoint(14.3 + 0.0002 * (400 - i), 46.25), 4326) "
        "FROM generate_series(1, 200) i RETURNING entity_id) "
        "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, kind, access_class, last_ts) "
        "SELECT 'x:' || entity_id, 1, entity_id, 3, 'pm10', 'measured', 'public', '1979-12-31' FROM e"
    )
    twin.execute(
        "UPDATE series SET last_ts = CASE series_id WHEN 16 THEN '2026-01-02' ELSE '2020-01-01' END::timestamptz WHERE quantity_id = 3"
    )
    d = desk(twin)
    got = d.run("series_of", {"near": 3, "quantity": "pm10", "km": 25})["series"]
    assert got[0]["series_id"] == 16 and d.listed == [16]  # farther, but it goes on
    assert "Far 200" in got[1]["what"] or got[1]["series_id"] == 15


def test_the_stations_on_a_river(twin):
    twin.execute("INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('watercourse', 'Watercourse', 'line')")
    twin.execute("UPDATE entity SET type = 'watercourse', name = 'Dolga' WHERE entity_id = 8")
    twin.execute("""UPDATE entity SET attrs = '{"water_body": "Dolga"}' WHERE entity_id IN (2, 5)""")
    got = desk(twin).run("series_of", {"near": 8, "quantity": "discharge"})["series"]
    assert {s["series_id"] for s in got} == {8, 11}


def test_a_pair_is_found_and_compared_in_one_call(twin):
    twin.execute("UPDATE series SET first_ts = '2025-12-01', last_ts = '2026-01-03'")
    d = desk(twin)
    ask = {"first_place": 1, "first_quantity": "temperature", "then_place": 3, "then_quantity": "pretok"}
    got = d.run("pair", ask)
    assert [c["quantity"] for c in got["chosen"]] == ["air_temperature", "discharge"]
    assert set(got["results"][0]["values"]) >= {"r", "lag"} and [b["type"] for b in d.blocks] == ["chart", "method"]
    twin.execute("UPDATE series SET last_ts = '1970-01-01', first_ts = '1960-01-01' WHERE quantity_id = 2")
    assert "share no time" in d.run("pair", ask)["error"]
    assert "no pm10" in desk(twin).run("pair", {**ask, "first_place": 9, "first_quantity": "pm10"}).get(
        "nothing", ""
    ) or ("not on the map" in desk(twin).run("pair", {**ask, "first_place": 9, "first_quantity": "pm10"})["error"])


def test_gaps_of_several_series_are_one_table_and_begin_with_the_first_value(twin):
    d = desk(twin)
    got = d.run(
        "analyse", {"kind": "gaps", "series_ids": [1, 2, 3], "first_day": "2025-12-01", "last_day": "2026-01-02"}
    )
    assert len(got["results"]) == 3 and [b["type"] for b in d.blocks] == ["table", "method"]
    twin.execute("UPDATE series SET first_ts = '2026-01-01' WHERE series_id = 1")
    whole = {"series_ids": [1], "first_day": "2025-12-01", "last_day": "2026-01-02"}
    before = desk(twin).run("analyse", {"kind": "gaps", **whole})["results"][0]["values"]
    assert before["missing_share"] < 0.1


def test_values_that_do_not_fill_the_time_are_told(twin):
    d = desk(twin)
    long = {"first_day": "2021-01-01", "last_day": "2026-01-02"}
    got = d.run("analyse", {"kind": "summary", "series_ids": [1], **long})
    assert got["values_do_not_fill_the_time"] == [{"series_id": 1, "values_from": "2026-01-01", "to": "2026-01-02"}]
    assert d.short["Air temperature at 2 m, Station 1"][0] == dt.date(2026, 1, 1)
    assert "values_do_not_fill_the_time" not in analyse(desk(twin), "summary", [1])


def test_a_summary_leaves_out_what_is_marked_wrong(twin):
    d = desk(twin)
    got = analyse(d, "summary", [1])["results"][0]
    assert got["values"]["n"] == 47 and got["values"]["max"] == "24.5 °C"  # not 999
    kinds = [b["type"] for b in d.blocks]
    assert kinds == ["chart", "method"]
    points = d.blocks[0]["series"][0]["points"]
    assert len(points) == 48 and points[5][1] is None and points[0][0] == "2026-01-01T01:00:00+01:00"
    item = d.blocks[1]["items"][0]
    assert item["publisher"] == "ARSO" and item["n"] == 47 and item["unit"] == "Cel"
    said = words.fill("Highest {r1.max}.", d.results, "?", d.names, "en")
    assert said == "Highest 24.5 °C."


def test_a_long_minute_series_becomes_a_chart_that_can_be_drawn(twin):
    d = desk(twin)
    assert analyse(d, "summary", [7])["results"][0]["values"]["n"] == 2880
    assert len(d.blocks[0]["series"][0]["points"]) <= tools.POINTS


@pytest.mark.parametrize(
    ("kind", "ids", "more", "values"),
    [
        ("compare", [1, 2], {}, {"first_minus_second", "first_higher_share", "pairs"}),
        ("by", [1], {"period": "hour"}, {"highest", "highest_value", "lowest", "lowest_value", "left_out"}),
        ("trend", [1], {}, set()),  # two days are no trend
        ("correlation", [1, 2], {}, {"r", "lag", "pairs", "r_at_once", "lag_at_the_edge"}),
        ("extremes", [2], {}, {"top1", "top1_at", "top2", "top2_at", "top3", "top3_at"}),
        ("gaps", [2], {}, {"gaps_count", "missing_share"}),
    ],
)
def test_every_analysis_gives_a_result_and_something_to_show(twin, kind, ids, more, values):
    d = desk(twin)
    got = analyse(d, kind, ids, **more)
    assert set(got["results"][-1]["values"]) >= values
    assert d.blocks[-1]["type"] == "method" and d.blocks[-2]["type"] in ("chart", "table")
    json.dumps(d.blocks), json.dumps(got)  # both can be sent and stored


@pytest.mark.parametrize("access", [GRANTED, ADMIN])
@pytest.mark.parametrize("kind", ["summary", "by", "trend", "extremes", "gaps"])
def test_values_of_a_closed_source_are_shown_but_never_told(twin, access, kind):
    d = desk(twin, access)
    listed = d.run("series_of", {"source": "sunseed"})
    assert listed["series"][0] == {
        "series_id": MADE_UP, "quantity": "active_power", "source": "sunseed", tools.SHUT: True,
        "path": f"/series/{MADE_UP}",
    }  # fmt: skip
    got = analyse(d, kind, [MADE_UP])
    assert set(got["results"][0]) - {"series_id"} == {"id", "about", "values_not_shown_to_you"}
    assert got["results"][0]["about"] == "active_power (sunseed)"
    assert "Meter" not in json.dumps([listed, got]) and "Meter" not in " ".join(d.names)
    assert d.results["r1"].hidden and "Meter 1" in d.results["r1"].title
    if kind == "summary":
        assert words.own(d.results, "en").startswith("Active power, Meter 1: mean: 36.8 kW; lowest: 25 kW")
        latest = d.run("latest", {"series_ids": [MADE_UP]})
        assert "48.5" not in json.dumps(latest) and d.blocks[-2]["rows"][0][1] == 48.5


def test_a_result_of_an_open_and_a_closed_series_is_closed(twin):
    d = desk(twin, GRANTED)
    closed = d.outside(25)
    for kind in ("compare", "correlation"):
        got = analyse(d, kind, [1, closed])
        assert "values" not in got["results"][-1]


def test_without_a_grant_a_closed_series_is_as_if_it_were_not_there(twin):
    d = desk(twin)
    assert analyse(d, "summary", [25])["error"] == "series 25 is not there"
    assert analyse(d, "summary", [9999])["error"] == "series 9999 is not there"
    assert d.run("series_of", {"source": "sunseed"}) == d.run("series_of", {"source": "nowhere"})
    assert "nothing" in d.run("find", {"text": "sunseed"}) and "nothing" in d.run("find", {"text": "Meter 1"})
    assert not d.blocks and "/series/25" not in d.links


def test_a_source_for_admins_only_is_not_there_for_admins_either(twin):
    twin.execute("UPDATE source SET name = 'celje_cuts' WHERE source_id = 3")
    d = desk(twin, ADMIN)
    assert analyse(d, "summary", [25])["error"] == "series 25 is not there"
    assert "error" in d.run("series_of", {"source": "celje_cuts"}) and "nothing" in d.run("find", {"text": "celje"})


def test_events_are_counted_by_type(twin):
    twin.execute("INSERT INTO event_type (code, name_en) VALUES ('test_a', 'Test A'), ('test_b', 'Test B')")
    twin.execute(
        "INSERT INTO event (source_id, ext_id, type, t_start, access_class) VALUES (1, 'x1', 'test_a', '2026-01-01T10:00Z', 'public'), "
        "(1, 'x2', 'test_a', '2026-01-02T10:00Z', 'public'), (3, 'x3', 'test_b', '2026-01-02T10:00Z', 'internal')"
    )
    d = desk(twin)
    got = d.run("events", {**DAYS, "type": "test_a"})
    assert [r["values"]["n"] for r in got["results"]] == [2, 2] and d.blocks[0]["rows"] == [["Test A", 2]]
    assert d.run("events", {**DAYS, "type": "test_b"})["results"][0]["values"]["n"] == 0
    assert "test_a" in d.run("events", {"type": "nothing"})["error"]


def test_directions_have_no_mean_and_wrong_calls_are_answers(twin):
    twin.execute("INSERT INTO quantity (code, name_en, unit) VALUES ('wind_direction', 'Wind direction', 'deg')")
    twin.execute("UPDATE series SET quantity_id = (SELECT max(quantity_id) FROM quantity) WHERE series_id = 2")
    d = desk(twin)
    assert "direction" in analyse(d, "summary", [2])["error"]
    assert "error" in d.run("drop", {}) and "error" in d.run("find", {"text": "x", "sql": "SELECT 1"})
    assert "error" in analyse(d, "correlation", [1]) and "error" in analyse(d, "summary", ["1; DROP TABLE series"])
    assert "error" in d.run("analyse", {"kind": "summary", "series_ids": [1], "first_day": "2030-01-01"})


def test_units_as_people_write_them():
    given = ("Cel", "m3/s", "ug/m3", "{count}", "1", None, "km2")
    assert [tools.unit(u) for u in given] == ["°C", "m³/s", "µg/m³", "", "", "", "km²"]


def test_bars_say_what_they_are(twin):
    d = desk(twin, lang="sl")
    analyse(d, "by", [1], period="month")
    line = d.blocks[0]["series"][0]
    assert "povprečje istega meseca čez vsa leta, 1. 1. \N{EN DASH} 3. 1. 2026" in line["name"]
    assert [p[0] for p in line["points"]] == ["januar"] and line["few_values"] == []
    assert d.blocks[1]["how"] == "mean_by_month"
    twin.execute("UPDATE series SET statistic = 'sum' WHERE series_id = 2")
    analyse(d, "by", [2], period="year")
    assert "vsota vsakega leta" in d.blocks[2]["series"][0]["name"] and d.blocks[3]["how"] == "total_by_year"
    analyse(d, "correlation", [1, 3])
    assert d.blocks[-1]["notes"] == ["no_cause"]


def test_a_closed_series_has_a_made_up_number_for_the_model(twin):
    d = desk(twin, GRANTED)
    assert [d.outside(i) for i in (1, 25, 26, 25, 9999)] == [1, MADE_UP, MADE_UP + 1, MADE_UP, MADE_UP + 2]
    assert d.ours({"series_ids": [1, MADE_UP + 1], "kind": "compare"}) == {"series_ids": [1, 26], "kind": "compare"}
    assert d.theirs({"series_ids": [1, 26]}) == {"series_ids": [1, MADE_UP + 1]} and d.theirs({"text": "x"}) == {
        "text": "x"
    }
    assert d.path(f"/series/{MADE_UP}") == "/series/25" and d.path("/series/1") == "/series/1"
    # its real number, which only the person can have typed, is not confirmed
    assert (
        analyse(d, "summary", [25])["error"]
        == analyse(desk(twin), "summary", [25])["error"]
        == "series 25 is not there"
    )
    assert analyse(d, "summary", [MADE_UP + 9])["error"].endswith("is not there")


def test_a_ranking_compares_what_is_alike_and_new(twin):
    d = desk(twin)
    twin.execute("""UPDATE entity SET attrs = '{"kind": "hydro", "water_body": "Dolga"}' WHERE entity_id < 7""")
    got = d.run("ranking", {"quantity": "temperatura"})  # 1..6 every hour; the daily ones are not mixed in
    assert [r["about"] for r in got["results"]][:2] == [
        "Air temperature at 2 m, Station 6",
        "Air temperature at 2 m, Station 5",
    ]
    assert got["results"][0]["water"] == "Dolga" and "(Dolga)" in d.blocks[0]["rows"][0][0]
    assert got["places_compared"] == 5 and [b["type"] for b in d.blocks] == [
        "table",
        "method",
    ]  # 3: its newest is wrong
    low = desk(twin).run("ranking", {"quantity": "temperatura", "lowest": True})
    assert low["results"][0]["about"].endswith("Station 1")
    twin.execute("UPDATE series_latest SET ts = '2026-01-01' WHERE series_id = 6")
    old = desk(twin).run("ranking", {"quantity": "temperatura"})
    assert (
        old["results"][0]["about"].endswith("Station 5") and old["places_left_out_as_older_or_measured_otherwise"] == 2
    )


def test_a_warm_well_is_no_river(twin):
    """In winter groundwater, springs and the sea are warmer than every river."""
    for place, kind, water in ((6, "groundwater", "Polje"), (5, "sea", "Jadransko morje"), (4, "hydro", "Izvir Dolge"),
                               (2, "hydro", "Dolga"), (1, "hydro", "Gorsko jezero")):  # fmt: skip
        attrs = json.dumps({"kind": kind, "water_body": water})
        twin.execute("UPDATE entity SET attrs = %s::jsonb WHERE entity_id = %s", [attrs, place])
    ask = {"quantity": "temperatura"}
    got = desk(twin).run("ranking", ask)
    assert [(r["measured_in"], r["water"]) for r in got["results"]] == [("rivers", "Dolga")]
    assert got["compared_are_only"] == "rivers"
    assert {
        k: got["measured_in_places"][k] for k in ("rivers", "lakes", "springs", "groundwater", "sea")
    } == dict.fromkeys(("rivers", "lakes", "springs", "groundwater", "sea"), 1)
    for water, name in (("groundwater", "Polje"), ("sea", "Jadransko morje"), ("lakes", "Gorsko jezero")):
        (one,) = desk(twin).run("ranking", {**ask, "water": water})["results"]
        assert (one["measured_in"], one["water"]) == (water, name)
    d = desk(twin, lang="sl")
    every = d.run("ranking", {**ask, "water": "all"})
    assert every["results"][0]["measured_in"] == "groundwater"
    assert "(podzemna voda, Polje)" in d.blocks[0]["rows"][0][0]
    (well, *_) = desk(twin).run("series_of", {"place": 6, "quantity": "temperatura"})["series"]
    assert well["measured_in"] == "groundwater"
    twin.execute("UPDATE entity SET attrs = attrs - 'kind'")  # what is no water is compared as before
    assert desk(twin).run("ranking", ask)["places_compared"] == 5


def test_a_station_of_unknown_water_is_not_called_a_river(twin):
    """A buoy off Trieste, which its source gives without a water, came first as a river."""
    twin.execute("""UPDATE entity SET attrs = '{"kind": "hydro", "water_body": "Dolga"}' WHERE entity_id < 6""")
    twin.execute("""UPDATE entity SET attrs = '{"kind": "hydro", "country": "IT"}' WHERE entity_id = 6""")
    got = desk(twin).run("ranking", {"quantity": "temperatura"})
    first, second = got["results"][:2]
    assert first["about"].endswith("Station 6") and first["measured_in"] == "not_known" and "water" not in first
    assert second["measured_in"] == "rivers" and got["measured_in_places"]["not_known"] == 1


def test_levels_of_different_gauges_are_not_ranked(twin):
    twin.execute(
        "INSERT INTO quantity (code, name_en, name_sl, unit) VALUES ('water_level', 'Water level', 'Vodostaj', 'cm')"
    )
    d = desk(twin)
    assert "zero of its own" in d.run("ranking", {"quantity": "vodostaj"})["error"] and not d.blocks


def test_usual_is_told_with_the_years_and_drawn(twin):
    twin.execute(
        "INSERT INTO obs (series_id, ts, value) SELECT 1, make_timestamptz(y, 1, d, 12, 0, 0, 'UTC'), y - 2000 "
        "FROM generate_series(2022, 2025) y, generate_series(1, 3) d"
    )
    twin.execute("UPDATE series SET first_ts = '2022-01-01' WHERE series_id = 1")
    d = desk(twin)
    (got,) = analyse(d, "usual", [1])["results"]
    v = got["values"]
    assert v["other_years"] == 4 and v["usual"] == "23.5 °C" and v["years_that_were_lower"] == 0
    assert (v["record_year"], v["least_year"], v["first_year"]) == (2025, 2022, 2022)
    assert [p[0] for p in d.blocks[0]["series"][0]["points"]] == [str(y) for y in range(2022, 2027)]
    assert d.blocks[1]["how"] == "mean_usual"
    assert "other_years" not in analyse(desk(twin), "usual", [2])["results"][0]["values"]  # no other years


def test_a_quantity_without_open_series_is_said_so_at_once_and_alike(twin):
    """Whether there are none or only closed ones: a person without the right is told the same."""
    twin.execute(
        "INSERT INTO quantity (code, name_en, name_sl, unit) VALUES ('fuel_price', 'Fuel price', 'Cena goriva', 'EUR/L')"
    )
    d = desk(twin)
    none = d.run("series_of", {"near": 3, "quantity": "diesel"})["nothing"]
    closed = d.run("series_of", {"near": 3, "quantity": "active_power"})["nothing"]
    assert none.replace("fuel_price", "x") == closed.replace("active_power", "x") and "open to this person" in none
    assert "everybody" not in none and d.none_open  # the general sentence is for our server to add
    assert "no_series" in d.run("find", {"text": "diesel"})["quantities"][0]
    assert "nothing" not in desk(twin, GRANTED).run("series_of", {"source": "sunseed", "quantity": "active_power"})


def test_a_series_that_stops_has_no_gap_at_its_end(twin):
    twin.execute("DELETE FROM obs WHERE series_id = 1 AND ts > '2026-01-02T00:00Z'")
    v = analyse(desk(twin), "gaps", [1])["results"][0]["values"]
    assert v["gaps_count"] == 0 and v["missing_share"] == 0 and v["no_values_since"] == "2026-01-02T01:00:00+01:00"
    assert "no_values_since" not in analyse(desk(twin), "gaps", [2])["results"][0]["values"]


def test_slovenian_names_and_short_licences(twin):
    d = desk(twin, lang="sl")
    analyse(d, "summary", [1])
    assert d.blocks[0]["series"][0]["name"] == "Temperatura zraka, Station 1"
    twin.execute(
        """UPDATE series SET meta = '{"name": "Air temperature at 5 cm"}', entity_id = 1 WHERE series_id = 2"""
    )
    several = desk(twin, lang="sl")
    analyse(several, "summary", [1])
    assert several.blocks[0]["series"][0]["name"] == "Temperatura zraka na 2 m, Station 1"
    assert tools._short("CC BY 4.0 (ARSO lists it on OPSI, no restrictions); the pages state none") == "CC BY 4.0"
    assert tools._short("stated per dataset; CC BY 4.0") == "stated per dataset" and tools._short(None) is None


def test_one_day_is_one_day(twin, monkeypatch):
    found = {"r": 0.4, "lag": 1, "pairs": 300, "at_the_edge": False}
    monkeypatch.setattr(tools.compute, "correlation", lambda *a: found)
    ask = {"kind": "correlation", "series_ids": [19, 20], **DAYS}
    assert desk(twin).run("analyse", ask)["results"][0]["values"]["lag"] == "1 day"
    assert desk(twin, lang="sl").run("analyse", ask)["results"][0]["values"]["lag"] == "1 dan"


# ------------------------------------------------------------------ all that the person may see (D-209)
def dew_points(conn, first_place=1, access="internal"):
    """Dew points at the six stations, only of the closed source: -4, -2, 0, 2, 4 and 6 degrees."""
    conn.execute(
        "INSERT INTO quantity (code, name_en, name_sl, unit, setting) VALUES ('dew_point', 'Dew point', 'Rosišče', 'Cel', 'air')"
    )
    conn.execute(
        "INSERT INTO series (series_id, key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class) "
        "OVERRIDING SYSTEM VALUE SELECT 500 + i, 'sunseed:dew' || i, 3, i, (SELECT quantity_id FROM quantity WHERE code = 'dew_point'), "
        "'dew', 'Cel', 'instant', '1 hour', 'measured', true, %s FROM generate_series(1, 6) i",
        [access],
    )
    conn.execute(
        "INSERT INTO obs (series_id, ts, value) SELECT 500 + i, %s, -6 + 2 * i FROM generate_series(1, 6) i "
        "UNION ALL SELECT 500 + i, %s, 10 + i FROM generate_series(1, 6) i",
        [NOW - dt.timedelta(minutes=30), NOW - dt.timedelta(days=1)],
    )
    conn.execute(
        "INSERT INTO series_latest (series_id, ts, value) SELECT 500 + i, %s, -6 + 2 * i FROM generate_series(1, 6) i",
        [NOW - dt.timedelta(minutes=30)],
    )


def test_the_distribution_of_closed_values_is_drawn_and_not_told(twin):
    dew_points(twin)
    d = desk(twin, ADMIN, "sl")
    (found,) = d.run("find", {"text": "rosišče"})["quantities"]
    assert found["sources"] == [{"name": "sunseed", tools.SHUT: True, "path": "/catalogue/sources/sunseed"}]
    got = d.run("distribution", {"quantity": "izmerjena rosišča"})
    told = got["results"][0]
    assert told["about"] == "dew_point" and {"min", "max", "median", "places", "lowest_place"} <= set(
        told["values_not_shown_to_you"]
    )
    assert "Station" not in json.dumps(got) and "places_compared" not in got and got["sources"] == ["sunseed"]
    v = d.results["r1"].values
    assert (v["min"].x, v["q1"].x, v["median"].x, v["q3"].x, v["max"].x, v["places"].x) == (-4, -1.5, 1, 3.5, 6, 6)
    text = "Rosišča so med {r1.min} ({r1.lowest_place}) in {r1.max}; srednje je {r1.median}, merjeno na {r1.places} krajih."
    assert words.fill(text, d.results, "?", d.names, "sl", d.days, d.counts) == (
        "Rosišča so med −4 °C (Station 1) in 6 °C; srednje je 1 °C, merjeno na 6 krajih."
    )
    chart = d.blocks[0]
    assert (
        chart["kind"] == "bars"
        and chart["category"] == "range"
        and sum(p[1] for p in chart["series"][0]["points"]) == 6
    )
    assert d.blocks[1]["how"] == "distribution" and d.blocks[1]["items"][0]["n"] == 6
    # at another time
    d = desk(twin, ADMIN)
    d.run("distribution", {"quantity": "dew point", "at": "2026-01-02T01:00"})
    assert (d.results["r1"].values["min"].x, d.results["r1"].values["max"].x) == (11, 16)
    assert "future" in d.run("distribution", {"quantity": "dew point", "at": "2026-02-02T01:00"})["error"]
    # and for somebody without the right there is nothing, and no word of why
    d = desk(twin)
    assert (
        "no series of dew_point is open to this person" in d.run("distribution", {"quantity": "dew point"})["nothing"]
    )
    assert not d.blocks and not d.results


def test_the_distribution_of_public_values_is_told(twin):
    d = desk(twin)
    got = d.run("distribution", {"quantity": "temperatura"})
    v = got["results"][0]["values"]
    assert got["places_compared"] == v["places"] == 5 and v["min"].endswith("°C") and v["highest_place"] == "Station 6"
    assert words.fill("Highest at Station 6: {r1.max}.", d.results, "?", d.names, "en", d.days, d.counts)


def test_a_doubtful_series_is_not_compared(twin):
    twin.execute("UPDATE series SET key = %s WHERE series_id = 6", [NOT_COMPARED[0]])
    got = desk(twin).run("ranking", {"quantity": "temperatura"})
    assert not any(r["about"].startswith("Air temperature at 2 m") and r["about"].endswith("Station 6") for r in got["results"])
    assert got["results"][0]["about"].endswith("Station 5")


def test_a_ranking_with_closed_places_tells_no_order(twin):
    dew_points(twin)
    d = desk(twin, GRANTED)
    listed = d.run("series_of", {"near": 3, "quantity": "dew_point"})["series"]
    got = d.run("ranking", {"quantity": "dew_point"})
    assert [r[1] for r in d.blocks[0]["rows"]] == [6, 4, 2, 0, -2, -4]
    sent = json.dumps(got)
    assert "Station" not in sent and "km" not in sent and "°C" not in sent
    # a number known from before would say which place is first
    assert not {r["series_id"] for r in got["results"]} & {s["series_id"] for s in listed}
    said = words.fill("Najvišje: {r1.last}, {r1.place}.", d.results, "?", [], "sl")
    assert said == "Najvišje: 6 °C, Station 6."
    assert d.path(f"/series/{got['results'][0]['series_id']}") == "/series/506"
    # one closed place among open ones closes the whole, and all are compared
    twin.execute("UPDATE entity SET access_class = 'internal', name = 'Skrito' WHERE entity_id = 6")
    d = desk(twin, GRANTED)
    got = d.run("ranking", {"quantity": "temperatura"})
    assert "Skrito" in d.blocks[0]["rows"][0][0] and "values" not in got["results"][0]
    assert "Skrito" not in json.dumps(got) and "Station" not in json.dumps(got)
    assert "values" in desk(twin).run("ranking", {"quantity": "temperatura"})["results"][0]


def test_a_closed_place_is_found_by_its_name_and_told_as_a_number(twin):
    d = desk(twin, GRANTED)
    (place,) = d.run("find", {"text": "Meter 1"})["places"]
    number = place["place"]
    assert (
        number == tools.MADE_UP_PLACE + 1 and place["measures"] == ["active_power"] and "Meter" not in json.dumps(place)
    )
    assert d.path(place["path"]) == "/entities/9" and d.links["/entities/9"] == "Meter 1"
    one = d.run("series_of", {"place": number, "quantity": "active_power"})["series"][0]
    assert one["series_id"] > tools.MADE_UP and "km" not in one
    assert d.ours({"near": number, "km": 5}) == {"near": 9, "km": 5} and d.theirs({"place": 9}) == {"place": number}
    # what is around it would tell where it is: no name, no distance, and also public series only by a made-up number
    around = d.run("series_of", {"near": number, "km": 40})
    near = d.run("series_of", {"near": number, "quantity": "pm10", "km": 40})
    assert "Station" not in json.dumps([around, near]) and '"km"' not in json.dumps([around, near])
    assert all(s["series_id"] > tools.MADE_UP for s in near["series"])
    read = d.run("latest", {"series_ids": [near["series"][0]["series_id"]]})
    assert (
        "values" not in read["results"][0]
        and "Station" not in json.dumps(read)
        and "Station" in d.blocks[-2]["rows"][0][0]
    )
    assert "nothing" in desk(twin).run("find", {"text": "Meter 1"})


def test_series_of_closed_sources_are_found_around_a_place_and_paired(twin):
    dew_points(twin)
    twin.execute(
        "INSERT INTO obs (series_id, ts, value) SELECT 501, t, extract(hour FROM t) FROM "
        "generate_series(timestamptz '2025-12-15', '2026-01-01', interval '1 hour') t"
    )
    twin.execute("UPDATE series SET first_ts = '2025-12-15', last_ts = '2026-01-02' WHERE series_id IN (1, 501)")
    d = desk(twin, GRANTED)
    assert tools.SHUT in json.dumps(d.run("series_of", {"near": 1, "km": 12}))
    got = d.run(
        "pair",
        {"first_place": 1, "first_quantity": "temperatura", "then_place": 1, "then_quantity": "dew_point", "km": 1},
    )
    assert got["chosen"][0]["series_id"] == 1 and got["chosen"][1][tools.SHUT] and "values" not in got["results"][0]
    assert (
        "is open to this person"
        in desk(twin).run(
            "pair", {"first_place": 1, "first_quantity": "temperatura", "then_place": 1, "then_quantity": "dew_point"}
        )["nothing"]
    )


def test_events_that_only_the_person_sees_are_counted_and_not_told(twin):
    twin.execute("INSERT INTO event_type (code, name_en) VALUES ('test_a', 'Test A'), ('test_b', 'Test B')")
    twin.execute(
        "INSERT INTO event (source_id, ext_id, type, t_start, access_class) VALUES (1, 'x1', 'test_a', '2026-01-01T10:00Z', 'public'), "
        "(3, 'x3', 'test_b', '2026-01-02T10:00Z', 'internal'), (3, 'x4', 'test_b', '2026-01-02T11:00Z', 'internal')"
    )
    d = desk(twin, GRANTED)
    whole, a, b = d.run("events", DAYS)["results"]
    assert a["values"] == {"n": 1} and "values" not in whole and "values" not in b and b["about"] == "Test B"
    assert d.blocks[0]["rows"] == [["Test B", 2], ["Test A", 1]]
    assert [r["values"]["n"] for r in desk(twin).run("events", DAYS)["results"]] == [1, 1]


def test_a_forecast_is_named_as_one_with_the_time_of_its_issue(twin):
    (model,) = twin.execute(
        "INSERT INTO model (name, version, kind) VALUES ('fc', '1', 'nwp') RETURNING model_id"
    ).fetchone()
    twin.execute(
        "UPDATE series SET kind = 'forecast', backend = 'forecast', last_ts = '2026-01-05' WHERE series_id = 1"
    )
    (run,) = twin.execute(
        "INSERT INTO forecast_run (model_id, issue_time, status) VALUES (%s, '2026-01-02T12:00Z', 'done') RETURNING run_id",
        [model],
    ).fetchone()
    twin.execute(
        "INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) SELECT %s, 1, t, -1, extract(day FROM t) "
        "FROM generate_series(timestamptz '2026-01-02T12:00Z', '2026-01-05T00:00Z', interval '1 hour') t",
        [run],
    )
    d = desk(twin)
    (one,) = d.run("series_of", {"place": 1, "quantity": "temperatura", "source": "arso_live"})["series"][-1:]
    assert one["kind"] == "forecast"
    got = d.run("latest", {"series_ids": [1]})["results"][0]
    assert "forecast, issued 2 January 2026 at 13:00" in got["about"] and got["values"]["last"] == "3.0 °C"
    got = d.run("analyse", {"kind": "summary", "series_ids": [1]})["results"][0]
    assert got["values"]["max"] == "5.0 °C" and "issued" in got["about"]  # to its end, not only until now
    assert "forecasts" in d.run("analyse", {"kind": "usual", "series_ids": [1]})["error"]


def test_a_small_radius_does_not_tell_where_a_closed_place_is(twin):
    """The meters stand about 8 km from Station 2, and one is moved to it: both searches must look alike."""
    asked = {"near": 2, "quantity": "active_power", "km": 1}
    told = []
    for lon, lat in ((14.2, 46.1), (14.4, 46.1)):
        twin.execute(
            "UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(%s, %s), 4326) WHERE entity_id IN (9, 10)", [lon, lat]
        )
        d = desk(twin, GRANTED)
        got = [d.run("series_of", asked), d.run("series_of", {"near": 2, "km": 1})]
        got += [d.run(tool, asked) for tool in ("ranking", "distribution")]
        assert all(g["searched_within_km"] == 25 for g in got) and "Meter" not in json.dumps(got)
        told.append(json.dumps(got))
    assert told[0] == told[1]
    # around a place without a closed one the distance is the one asked for
    twin.execute("DELETE FROM series_latest WHERE series_id >= 25")
    d = desk(twin, GRANTED)
    assert "searched_within_km" not in d.run("series_of", {"near": 2, "quantity": "pm10", "km": 1})
    assert "searched_within_km" not in desk(twin).run("series_of", asked)


def test_that_a_closed_place_is_on_a_river_is_not_told(twin):
    """The meter is on the river, or 10 km beside it: the model is told the same, and the person sees where."""
    twin.execute("INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('watercourse', 'Watercourse', 'line')")
    twin.execute("UPDATE entity SET type = 'watercourse' WHERE entity_id = 8")
    twin.execute("UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(14.3, 46.2), 4326) WHERE entity_id IN (9, 10)")
    told = []
    for on_it in (True, False):
        twin.execute(
            "UPDATE entity SET attrs = %s WHERE entity_id = 9", ['{"water_body": "Dolga reka"}' if on_it else "{}"]
        )
        twin.execute("DELETE FROM series WHERE entity_id = 10")
        d = desk(twin, GRANTED)
        got = [d.run("series_of", {k: 8, "quantity": "active_power"}) for k in ("near", "place")]
        assert all("within 25 km" in g["those_not_shown_to_you_are"] and g["series"] for g in got)
        d.run("latest", {"series_ids": [got[0]["series"][0]["series_id"]]})
        assert "Meter 1" in d.blocks[0]["rows"][0][0]
        told.append(json.dumps(got))
    assert told[0] == told[1] and "Meter" not in told[0]
    # who may not see it is told nothing of it
    assert "those_not_shown_to_you_are" not in json.dumps(
        desk(twin).run("series_of", {"near": 8, "quantity": "active_power"})
    )


def test_that_closed_events_are_in_a_municipality_is_not_told(twin):
    twin.execute("INSERT INTO event_type (code, name_en) VALUES ('test_a', 'Test A'), ('test_b', 'Test B')")
    twin.execute(
        "INSERT INTO event (source_id, ext_id, type, t_start, access_class, geom) VALUES "
        "(1, 'x1', 'test_a', '2026-01-01T10:00Z', 'public', ST_SetSRID(ST_MakePoint(14.4, 46.2), 4326)), "
        "(3, 'x3', 'test_b', '2026-01-02T10:00Z', 'internal', ST_SetSRID(ST_MakePoint(14.4, 46.2), 4326))"
    )
    asked, told, seen = {**DAYS, "within": 7}, [], []
    for lon in (14.4, 15.4):  # in the municipality, and far from it
        twin.execute("UPDATE event SET geom = ST_SetSRID(ST_MakePoint(%s, 46.2), 4326) WHERE ext_id = 'x3'", [lon])
        d = desk(twin, GRANTED)
        told.append(json.dumps(d.run("events", asked)))
        seen.append(words.fill("{r3.n} of type {r3.what}.", d.results, "?", d.names, "en"))
    assert told[0] == told[1] and '"n": 1' in told[0]  # the public one is told
    assert seen == ["1 of type Test B.", "0 of type Test B."]
    assert "Test B" not in words.own(d.results, "en")  # our own words do not list what is not there
    assert "Test B" not in json.dumps(desk(twin).run("events", asked))


def test_where_only_a_model_is_open_it_is_not_said_that_nothing_is_measured(twin):
    """Somebody without rights was told that there are no measured dew points: there are, and none is open to them."""
    dew_points(twin)
    said = "no measured series of dew_point is open to this person"
    twin.execute(
        "INSERT INTO series (series_id, key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class) "
        "OVERRIDING SYSTEM VALUE SELECT 600, 'arso_live:dewm', 1, 1, quantity_id, 'dm', 'Cel', 'instant', '1 hour', 'model', false, 'public' FROM quantity WHERE code = 'dew_point'"
    )
    for asked in ({"quantity": "dew_point"}, {"quantity": "dew_point", "kind": "measured"}):
        d = desk(twin)
        got = d.run("distribution", asked)
        assert got["measured"].startswith(said) and "sunseed" not in json.dumps(got) and d.none_open
    twin.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (600, %s, 3)", [NOW - dt.timedelta(hours=1)])
    got = desk(twin).run("distribution", {"quantity": "dew_point"})
    assert got["these_values_are"] == "model" and got["measured"].startswith(said)
    # whether there are closed ones or none at all, the words are the same
    without = json.dumps(got)
    twin.execute("DELETE FROM obs WHERE series_id BETWEEN 501 AND 506")
    twin.execute("DELETE FROM series WHERE series_id BETWEEN 501 AND 506")
    assert json.dumps(desk(twin).run("distribution", {"quantity": "dew_point"})) == without
    (found,) = desk(twin).run("find", {"text": "dew point"})["quantities"]
    assert found["kinds"] == ["model"]


def test_of_two_quantities_that_are_meant_the_open_one_is_told(twin):
    """Asked for traffic counts, the helper said that none is open, as the second quantity it looked for has only closed ones."""
    twin.execute("UPDATE quantity SET code = 'traffic_flow', name_en = 'Traffic flow' WHERE code = 'pm10'")
    twin.execute("UPDATE quantity SET code = 'daily_traffic', name_en = 'Daily traffic' WHERE code = 'active_power'")
    d = desk(twin)
    assert [q["code"] for q in d.run("find", {"text": "traffic counts"})["quantities"]] == [
        "traffic_flow"
    ] and not d.none_open
    assert len(desk(twin, GRANTED).run("find", {"text": "traffic counts"})["quantities"]) == 2


def test_one_far_value_does_not_make_a_row_of_empty_bars():
    near = [x / 10 for x in range(-90, 41)]
    got, below, above = compute.bars([-24.0, *near])
    assert (below, above) == (1, 0) and got[0] == (-24.0, got[1][0], 1) and sum(b[2] for b in got) == 132
    assert all(b[2] for b in got) and len(got) > 6  # what is near is drawn finer
    assert compute.bars([*near, 60.0, 61.0])[1:] == (0, 1)
    assert compute.bars(near)[1:] == (0, 0)
    assert compute.bars([1.0, 1.0, 1.0, 50.0])[1:] == (0, 0)  # of four values one is not few
    assert compute.bars([*near, *[60.0] * 40])[1:] == (0, 0)  # two groups are what is to be seen


def test_the_far_bar_is_named_and_never_the_commonest(twin):
    """And the words about the picture are ours: the model wrote broken Slovenian for "histogram"."""
    twin.execute(
        "INSERT INTO entity (entity_id, type, name, geom, access_class) OVERRIDING SYSTEM VALUE "
        "SELECT 900 + n, 'station', 'Far ' || n, ST_SetSRID(ST_Point(15, 46), 4326), 'public' "
        "FROM generate_series(1, 30) n"
    )
    twin.execute(
        "INSERT INTO series (series_id, key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, "
        "official, access_class) OVERRIDING SYSTEM VALUE SELECT 900 + n, 'arso_live:far' || n, 1, 900 + n, quantity_id, 't', "
        "'Cel', 'instant', '1 hour', 'measured', false, 'public' FROM quantity, generate_series(1, 30) n "
        "WHERE code = 'air_temperature'"
    )
    twin.execute(
        "INSERT INTO series_latest (series_id, ts, value) SELECT 900 + n, %s, CASE n WHEN 1 THEN -200 ELSE n / 10.0 END "
        "FROM generate_series(1, 30) n",
        [NOW - dt.timedelta(hours=1)],
    )
    d = desk(twin, lang="sl")
    got = d.run("distribution", {"quantity": "air_temperature"})
    names = [p[0] for p in d.blocks[0]["series"][0]["points"]]
    assert names[0].startswith("pod ") and got["say_of_the_histogram"] == "Porazdelitev je na sliki spodaj."
    assert "200" not in got["results"][0]["values"]["commonest_from"]
