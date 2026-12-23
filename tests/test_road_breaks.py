"""The state roads on which one break does the most (docs/SCENARIOS.md §7.6), on the network of test_scenario_closure.

Its roads count here as regional roads III (50 km/h): 6 km take 7.2 minutes.
"""

import dataclasses

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

from test_api import V1, app, twin  # noqa: F401  (fixtures)
from test_scenario_closure import X, Y, build, line, motorway, road, shut
from test_scenario_closure import client as client
from test_scenarios import WHO

from soca_fm.api import models
from soca_fm.scenarios import breaks, closure
from soca_fm.scenarios.closure import RoadClosureSpec


def winter(
    conn,
    ext_id,
    road_,
    at,
    detail="closed permanently for the winter",
    text="road closed in winter time",
    type_="closure",
):
    conn.execute(
        "INSERT INTO source (name, title, domain, access_class) VALUES ('nap', 'NAP', 'traffic', 'restricted') ON CONFLICT DO NOTHING"
    )
    conn.execute("INSERT INTO event_type (code, name_en) VALUES (%s, 'x') ON CONFLICT DO NOTHING", [type_])
    conn.execute(
        "INSERT INTO event (type, source_id, ext_id, t_start, geom, geom_quality, access_class, attrs) "
        "SELECT %s, source_id, %s, now() - interval '9 days', "
        f"ST_Transform(ST_SetSRID(ST_MakePoint({X + at[0]}, {Y + at[1]}), 3794), 4326), 'exact', 'restricted', "
        "jsonb_build_object('road', %s::text, 'detail', %s::text, 'text_en', %s::text) FROM source WHERE name = 'nap'",
        [type_, ext_id, road_, detail, text],
    )


@pytest.fixture
def world(db_schema):
    with db_schema.connect(autocommit=True) as conn:
        ids = build(conn)
        conn.execute("UPDATE road_edge SET class = 7 WHERE class = 9")
        yield conn, ids
    closure._kept = None


def listed(conn, reading="summer", facility="hospital", which="none"):
    rows = conn.execute(
        "SELECT name, people, attrs FROM road_break WHERE reading = %s AND facility = %s AND list = %s ORDER BY rank",
        [reading, facility, which],
    ).fetchall()
    return {n: (p, a) for n, p, a in rows}


def test_the_worst_breaks_worked_out_by_hand(world, db_schema):
    conn, _ids = world
    assert "places" in breaks.run(lambda: db_schema.connect(autocommit=True))
    none = listed(conn)
    assert {n: p for n, (p, _a) in none.items()} == {"Dolina": 120, "Konec": 40, "Slepa": 20}
    assert list(none) == ["Dolina", "Konec", "Slepa"]
    assert none["Dolina"][1]["facilities_apart"] == ["UKC"]  # the hospital itself is off the network
    assert none["Konec"][1]["facilities_apart"] == ["PGD"] and none["Slepa"][1]["facilities_apart"] == []
    # Vas and Konec go 12 km further; Obvoz is as long as the way over the pass, so nobody needs it
    longer = listed(conn, which="longer")
    assert {n: p for n, (p, _a) in longer.items()} == {"Prelaz": 100}
    a = longer["Prelaz"][1]
    assert a["here"] == {"none": 0, "longer": 100, "at": {"9": 100, "10": 100, "11": 100}, "minutes": 14}
    assert not a["shaky"] and a["other"] == {}
    assert [(s["name"], s["people"]) for s in a["settlements"]] == [("Vas", 60), ("Konec", 40)]
    km, geom = conn.execute("SELECT km, ST_GeometryType(geom) FROM road_break WHERE name = 'Prelaz' LIMIT 1").fetchone()
    assert km == 6 and geom == "ST_MultiLineString"


def test_a_row_that_hangs_on_the_speeds_is_marked(world, db_schema):
    conn, _ = world
    conn.execute("UPDATE road_edge SET length_m = 2900 WHERE section = '100004'")  # round 8.7 km, not 6: 10.4 - 7.2 min
    conn.execute("UPDATE road_edge SET length_m = 1000 WHERE section = '100002'")  # and 1.2 min over the pass
    breaks.run(lambda: db_schema.connect(autocommit=True))
    assert listed(conn, which="longer") == {}  # 9.2 minutes longer
    conn.execute("UPDATE road_edge SET length_m = 3200 WHERE section = '100004'")  # 11.5 - 1.2 = 10.3
    breaks.run(lambda: db_schema.connect(autocommit=True), force=True)
    _, a = listed(conn, which="longer")["Prelaz"]
    assert a["here"]["at"] == {"9": 100, "10": 100, "11": 0} and a["shaky"]


def test_in_winter_the_marked_roads_are_closed_already(world, db_schema):
    conn, _ = world
    winter(conn, "a", "R3-1, Obvoz - Prelaz", (9000, 6000))
    winter(conn, "b", "R3-2, Neznana", (3000, 0))  # near a road of another name
    winter(conn, "c", "R3-3, Dolina", (3000, 0), detail="roadworks", text="single lane")  # not for the winter
    breaks.run(lambda: db_schema.connect(autocommit=True))
    about = conn.execute("SELECT inputs FROM road_break_run").fetchone()[0]
    assert about["winter_roads"] == [{"section": "100004", "name": "Obvoz", "chains": False}]
    assert about["winter_unmatched"] == ["R3-2, Neznana"] and about["readings"] == ["summer", "winter"]
    # the way round is gone: over the pass or not at all
    people, a = listed(conn, "winter")["Prelaz"]
    assert people == 120 and a["here"]["none"] == 120 and a["other"]["summer"]["longer"] == 100
    assert a["because"] == ["100004"] == listed(conn, which="longer")["Prelaz"][1]["because"]
    assert listed(conn, "winter")["Slepa"][1]["because"] == []  # the same in summer
    assert listed(conn, "winter", which="longer") == {}
    assert listed(conn, which="longer")["Prelaz"][1]["other"]["winter"] == {
        "none": 120, "longer": 0, "at": {"9": 0, "10": 0, "11": 0}}  # fmt: skip


def test_only_the_winter_road_that_matters_is_named(world, db_schema):
    conn, _ = world
    road(conn, 41, 1, 5, 7, "100041", "Druga", line((0, 0), (0, 6000), (6000, 6000)), km=30)
    winter(conn, "a", "R3-1, Obvoz", (9000, 6000))
    winter(conn, "b", "R3-2, Druga", (0, 3000))
    breaks.run(lambda: db_schema.connect(autocommit=True))
    assert listed(conn, "winter")["Prelaz"][1]["because"] == ["100004"]  # Druga alone leads no further than 5
    # the only road to the hospital: the way round needs Druga, and Obvoz is not on it as far as 2
    assert listed(conn, "winter")["Dolina"][1]["because"] == ["100041"]


def test_a_pass_open_with_chains_counts_as_closed_and_says_so(world, db_schema):
    conn, _ = world
    winter(conn, "a", "R3-1, Obvoz", (9000, 6000), text="snow, tire chains mandatory", type_="restriction")
    assert [w["chains"] for w in breaks.winter(conn)[0]] == [True]


def test_the_quick_way_gives_what_the_full_one_gives(world):
    conn, _ = world
    motorway(conn)
    road(conn, 40, 5, 3, 6, "200001", "Bližnjica", line((6000, 6000), (12000, 0)), km=7)
    with conn.transaction():
        d = breaks.read(conn)
    for base in (frozenset(), frozenset({5})):
        for kind in closure.KINDS:
            t = breaks.tree(d.net.near, d.net.places[kind], base)
            for piece in d.pieces:
                hit, new = breaks.behind(t, piece)
                full = closure.ways(d.net.near, d.net.places[kind], piece | base)
                mixed = {n: w for n, w in t.ways.items() if n not in hit} | new
                assert mixed.keys() == full.keys()
                assert all(mixed[n][0] == pytest.approx(full[n][0]) for n in full)


@pytest.mark.parametrize("second", [20, 90])
def test_a_place_on_a_motorway_is_both_carriageways_as_in_a_scenario(world, second):
    conn, _ = world
    motorway(conn, second)
    found, unpaired = breaks.pieces(
        conn, {e: None for (e,) in conn.execute("SELECT edge_id FROM road_edge WHERE class <= 8")}
    )
    assert unpaired == 0
    for edge in (20, 21, 22, 23, 2):
        got = closure.resolve(conn, RoadClosureSpec.model_validate(shut(("line", str(3000 + edge)))))
        assert got.asked | got.other in found
        assert [p for p in found if edge in p] == [got.asked | got.other]
    conn.execute("DELETE FROM road_edge WHERE edge_id = 23")
    conn.execute("UPDATE road_edge SET geom = ST_Translate(geom, 0.2, 0) WHERE edge_id = 22")
    _, unpaired = breaks.pieces(
        conn, {e: None for (e,) in conn.execute("SELECT edge_id FROM road_edge WHERE class <= 8")}
    )
    assert unpaired == 3


def test_it_computes_only_when_something_changed(world, db_schema):
    conn, _ = world
    breaks.run(lambda: db_schema.connect(autocommit=True))
    first = conn.execute("SELECT run_id FROM road_break_run").fetchall()
    assert breaks.run(lambda: db_schema.connect(autocommit=True)) == "nothing changed"
    assert conn.execute("SELECT run_id FROM road_break_run").fetchall() == first
    winter(conn, "a", "R3-1, Obvoz", (9000, 6000))
    assert "places" in breaks.run(lambda: db_schema.connect(autocommit=True))
    again = conn.execute("SELECT run_id FROM road_break_run").fetchall()
    assert len(again) == 1 and again != first  # the old lists are gone
    conn.execute("UPDATE entity SET valid_to = '2026-12-01' WHERE name = 'Psihiatrija'")  # ended in its register, D-194
    assert "places" in breaks.run(lambda: db_schema.connect(autocommit=True))
    again = conn.execute("SELECT run_id FROM road_break_run").fetchall()
    conn.execute("DELETE FROM road_edge")
    assert breaks.run(lambda: db_schema.connect(autocommit=True)).startswith("not computed")
    assert conn.execute("SELECT run_id FROM road_break_run").fetchall() == again


def test_few_people_are_never_a_number(world, db_schema):
    conn, _ = world
    conn.execute("UPDATE building SET people = 0.1 WHERE people > 0 AND building_id > 10")  # all but Center
    breaks.run(lambda: db_schema.connect(autocommit=True))
    assert set(listed(conn)) == set() and listed(conn, which="longer") == {}
    assert breaks._told(9.9) is None and breaks._told(0) == 0 and breaks._told(14.9) == 10


def test_only_people_with_internal_data_see_it(client, twin, monkeypatch):  # noqa: F811
    as_, _ids = client
    url = f"{V1}/scenario-breaks"
    assert as_().get(url).status_code == 401
    analyst = as_("analyst")
    assert analyst.get(url).status_code == 404  # none yet
    with twin.connect(autocommit=True) as conn:
        conn.execute("UPDATE road_edge SET class = 7 WHERE class = 9")
        winter(conn, "a", "R3-1, Obvoz", (9000, 6000))
        (nap,) = conn.execute("SELECT source_id FROM source WHERE name = 'nap'").fetchone()
    breaks.run(lambda: twin.connect(autocommit=True))
    assert analyst.get(url).status_code == 404  # internal data, but not the source of the winter closures
    granted = dataclasses.replace(WHO["analyst"], restricted_sources=frozenset({nap}))
    monkeypatch.setitem(WHO, "analyst", granted)
    got = models.RoadBreaks.model_validate(analyst.get(url).json())
    assert [r.name for r in got.none] == ["Dolina", "Konec", "Slepa"] and got.longer[0].here.minutes == 14
    assert got.no_way_before == 30 and got.winter_roads[0].name == "Obvoz" and got.longer[0].geometry
    cold = models.RoadBreaks.model_validate(analyst.get(url, params={"reading": "winter"}).json())
    assert cold.none[0].name in ("Dolina", "Prelaz") and cold.reading == "winter"
    outside = dataclasses.replace(WHO["outsider"], restricted_sources=frozenset({nap}))
    monkeypatch.setitem(WHO, "outsider", outside)  # the source, but not internal data
    assert as_("outsider").get(url).status_code == 404
