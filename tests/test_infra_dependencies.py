"""Plan 12 part D: the cascade over stated links (``infra.graph``), assumed supply areas (``infra.supply``) and
places with a single road in (``infra.road_access``), after docs/DEPENDENCY-MODEL.md.

The hand-made network of the cascade, ten nodes:

    line 11    line 12
  1 ======= 2 ======= 3        three stations in a row; 1 also has line 13 to 2
  |         |         |
  area 4    asset 5   asset 6 (backup 6 h, stated)   3 supplies 6; 5's backup is not known
                      |
                      7 needs 6 (water)              7 loses its water when 6 stops
  8 needs 2 or 3 for power (alternatives)
  9 needs road 10
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from soca_fm.infra import graph, road_access, supply
from soca_fm.infra.graph import Link
from soca_fm.registry import entities

AT = datetime(2026, 12, 21, 12, tzinfo=UTC)
STATIONS = [1, 2, 3]
JOINS = [(11, 1), (11, 2), (12, 2), (12, 3), (13, 1), (13, 2)]
LINKS = [
    Link(4, 1, "power", "assumed", asset=False),
    Link(5, 2, "power", "assumed"),
    Link(6, 3, "power", "declared", backup_hours=6, backup_confidence="declared"),
    Link(7, 6, "water", "declared"),
    Link(8, 2, "power", "declared", group="two feeders"),
    Link(8, 3, "power", "declared", group="two feeders"),
    Link(9, 10, "road", "derived"),
]


def cascade(*failed, hours=24, links=LINKS):
    rows = graph.follow(failed, links, AT, timedelta(hours=hours), STATIONS, JOINS)
    return [
        (r.entity_id, r.effect, (r.starts_at - AT).total_seconds() / 3600, r.via, r.confidence, r.backup) for r in rows
    ]


def test_a_failed_station_takes_the_supply_of_what_hangs_on_it_and_no_more():
    assert cascade(1) == [(4, "supply_lost", 0, (1, 4), "assumed", "none stated")]


def test_one_line_of_two_changes_nothing_and_the_only_line_cuts_a_station_off():
    assert cascade(11) == []
    rows = cascade(12)
    assert rows[0] == (3, "cut_off", 0, (12, 3), "derived", "none stated")
    # the conclusion is as weak as its weakest link: declared supply behind a derived grid
    assert rows[1] == (6, "supply_lost", 0, (12, 3, 6), "derived", "6 h (declared)")


def test_backup_delays_what_follows_and_a_short_outage_never_gets_there():
    assert cascade(3) == [
        (6, "supply_lost", 0, (3, 6), "declared", "6 h (declared)"),
        (6, "out_of_service", 6, (3, 6), "declared", "6 h (declared)"),
        (7, "supply_lost", 6, (3, 6, 7), "declared", "unknown"),
    ]
    assert [r[1] for r in cascade(3, hours=6)] == ["supply_lost"]  # the backup would have lasted
    assert all(r.ends_at == AT + timedelta(hours=24) for r in graph.follow([3], LINKS, AT, timedelta(hours=24)))


def test_unknown_backup_stops_the_chain_and_is_said():
    chain = [*LINKS, Link(20, 5, "water", "declared")]
    rows = cascade(2, links=chain)
    assert (5, "supply_lost", 0, (2, 5), "assumed", "unknown") in rows and 20 not in {r[0] for r in rows}


def test_alternatives_are_lost_only_together():
    assert 8 not in {r[0] for r in cascade(3)}
    assert (8, "supply_lost", 0) in {r[:3] for r in cascade(2, 3)}
    # station 2 alone is enough: station 3 has no other way to the grid
    assert {(3, "cut_off", 0), (8, "supply_lost", 0)} <= {r[:3] for r in cascade(2)}


def test_a_road_is_its_own_effect_and_a_plant_has_none():
    assert cascade(10) == [(9, "no_road_access", 0, (10, 9), "derived", "none stated")]
    assert cascade(99) == []


def test_a_loop_ends_and_the_order_of_the_links_does_not_matter():
    loop = [Link(1, 6, "power", "declared", backup_hours=0), Link(6, 1, "power", "declared", backup_hours=0)]
    rows = graph.follow([1], loop, AT, timedelta(hours=5))
    assert [(r.entity_id, r.effect) for r in rows] == [(6, "out_of_service"), (6, "supply_lost")]
    assert cascade(1, 3, 12) == cascade(12, 3, 1, links=LINKS[::-1])


def test_a_station_the_open_data_leave_alone_is_not_called_cut_off():
    assert graph.cut_off([21], [1, 2], [(21, 1), (21, 2)]) == {}  # two stations are no grid
    assert graph.cut_off([], STATIONS, JOINS) == {}


# ---- supply areas


def test_the_circle_is_where_the_other_station_is_much_farther():
    a, b = (0.0, 0.0), (9000.0, 0.0)
    x, y, r = supply.circle(a, b, 1.25)
    assert x + r == pytest.approx(4000)  # 4,000 from a, 5,000 from b: 1.25 times
    first, mask = supply.nearest(np.array([[3900.0, 0], [4100.0, 0], [8000.0, 0], [0.0, 0]]), np.array([a, b]))
    assert first.tolist() == [0, 0, 1, 0]
    assert mask.tolist() == [[True, False], [True, True], [False, True], [True, False]]


@pytest.fixture
def land(db):
    """Two companies: West (settlement W, 20 by 10 km, stations at 5 and 15 km) and East (E, one station)."""
    entities.sync_types(db)

    def add(etype, name, wkt, attrs="{}", access="public"):
        return db.execute(
            "INSERT INTO entity (type, name, geom, attrs, access_class) "
            "VALUES (%s, %s, ST_Transform(ST_GeomFromText(%s, 3794), 4326), %s, %s) RETURNING entity_id",
            [etype, name, wkt, attrs, access],
        ).fetchone()[0]

    def box(x1, y1, x2, y2):
        return f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"

    def station(name, x, companies):
        return add("substation", name, f"POINT({x} 105000)", '{"register": {"operators": [%s]}}' % companies)

    ids = {
        "w": add("settlement", "W", box(500000, 100000, 520000, 110000)),
        "e": add("settlement", "E", box(520000, 100000, 530000, 110000)),
        "s1": station("RTP Ena", 505000, '"Elektro Celje"'),
        "s2": station("RTP Dva", 515000, '"Elektro Celje", "ELES"'),
        "s3": station("RTP Tri", 525000, '"Elektro Maribor"'),
        "he": station("HE 110 kV Reka", 521000, '"Elektro Maribor"'),
        "hospital": add("hospital", "B", "POINT(510500 105000)", access="restricted"),
    }
    for n, (x, people) in enumerate([(505100, 100), (510100, 10), (514000, 50), (520500, 7)], 1):
        db.execute(
            "INSERT INTO building (building_id, use, uses, residential_m2, geom, people) VALUES (%s, 'residential', ARRAY[1], 100, ST_Transform(ST_SetSRID(ST_MakePoint(%s, 105000), 3794), 4326), %s)",
            [n, x, people],
        )
    return db, ids


def test_supply_areas_are_ranges_inside_the_company_and_marked_as_assumed(land, monkeypatch, tmp_path):
    db, ids = land

    def territories(conn, _path):
        conn.execute("""
            CREATE TEMP TABLE _territory ON COMMIT DROP AS
            SELECT entity_id, CASE name WHEN 'W' THEN 'Elektro Celje' ELSE 'Elektro Maribor' END AS company,
                   ST_Transform(geom, 3794) AS geom FROM entity WHERE type = 'settlement';
            CREATE TEMP TABLE _piece ON COMMIT DROP AS SELECT entity_id, geom FROM _territory
        """)
        return 1

    monkeypatch.setattr(supply, "territories", territories)
    monkeypatch.setattr(supply.utilities, "newest", lambda *_: tmp_path / "power_20261219.zip")
    got = supply.run(db, tmp_path)
    assert got["areas"] == 3 and got["people"] == 167 and got["people_in_cores"] == 157
    areas = {
        s: (low, mid, high, access)
        for s, low, mid, high, access in db.execute(
            "SELECT supplier_id, people_low, people, people_high, access_class FROM supply_area JOIN entity USING (entity_id)"
        )
    }
    # the home at 10,100 m is nearly as near to the first station: it may belong to either
    assert areas[ids["s1"]] == (100, 100, 110, "internal") and areas[ids["s2"]] == (50, 60, 60, "internal")
    assert areas[ids["s3"]] == (7, 7, 7, "internal")  # not to the plant's switchyard, though that is nearer
    share, whole = db.execute(
        "SELECT ST_Area(core::geography) / ST_Area(geom::geography), ST_Area(geom::geography) / 1e6 "
        "FROM supply_area JOIN entity USING (entity_id) WHERE supplier_id = %s", [ids["s1"]]).fetchone()  # fmt: skip
    assert whole == pytest.approx(100, rel=0.01) and 0.6 < share < 0.95
    relation = db.execute(
        "SELECT dst_id, attrs, access_class FROM relation WHERE src_id = %s", [ids["hospital"]]
    ).fetchone()
    assert relation[0] == ids["s2"] and relation[2] == "internal"
    assert relation[1]["confidence"] == "assumed" and relation[1]["contested"] is True

    # the two answers: nothing is known for certain, and with the guess the people are a range
    answer = graph.both(db, [ids["s1"]], AT, timedelta(hours=8))
    assert answer["known"] == {"rows": [], "people": {}}
    assert answer["with_assumed"]["people"]["power"] == {"low": 100, "drawn": 100, "high": 110}
    both = graph.both(db, [ids["s1"], ids["s2"]], AT, timedelta(hours=8))["with_assumed"]
    assert both["people"]["power"] == {"low": 160, "drawn": 160, "high": 160}  # whoever feeds it, it is out
    assert {r.entity_id for r in both["rows"]} >= {ids["hospital"]}

    before = db.execute("SELECT entity_id FROM entity WHERE type = 'supply_area' ORDER BY 1").fetchall()
    db.execute("DROP TABLE _territory, _piece, _part, _area, _station")
    supply.run(db, tmp_path)
    assert db.execute("SELECT entity_id FROM entity WHERE type = 'supply_area' ORDER BY 1").fetchall() == before


def test_many_lines_in_one_entity_are_not_followed(db):
    entities.sync_types(db)

    def add(etype, name, attrs):
        return db.execute("INSERT INTO entity (type, name, attrs) VALUES (%s, %s, %s) RETURNING entity_id",
                          [etype, name, attrs]).fetchone()[0]  # fmt: skip

    stations = [add("substation", f"RTP {n}", '{"register": {}}') for n in "ABC"]
    lump = add("power_line", "Vod 110 kV", '{"register": {"unnamed": true}}')
    line = add("power_line", "A-B", '{"register": {}}')
    for s in stations:
        db.execute("INSERT INTO relation (src_id, dst_id, type) VALUES (%s, %s, 'connects')", [lump, s])
    db.execute("INSERT INTO relation (src_id, dst_id, type) VALUES (%s, %s, 'connects')", [line, stations[0]])
    answer = graph.both(db, [lump, line], AT, timedelta(hours=1))
    assert answer["not_followed"] == [lump] and answer["known"]["rows"] == []


# ---- single roads


def test_the_tree_of_roads_that_can_cut_something_off():
    ring = [(1, 1, 2, 5000), (2, 2, 3, 5000), (3, 3, 1, 5000)]
    # from the ring: 4 to node 4, on to 5; a small ring 5-6-7 behind it; an island 8-9
    rest = [(4, 3, 4, 100), (5, 4, 5, 100), (6, 5, 6, 100), (7, 6, 7, 100), (8, 7, 5, 100), (9, 8, 9, 100)]
    cuts, part = road_access.tree([*ring, *rest])
    assert set(cuts) == {4, 5} and cuts[5][0] == 4 and cuts[4][0] == 0
    assert part[1] == part[2] == part[3] == 0 and part[5] == part[6] == part[7] != part[4]
    assert 8 not in part
    assert road_access.behind(cuts, {part[6]: 30.0, part[4]: 5.0, 0: 1000.0}) == {4: 35.0, 5: 30.0}
    double = road_access.tree([*ring, *rest, (10, 3, 4, 90)])[0]  # a second road beside edge 4
    assert set(double) == {5}
    assert road_access.tree([]) == ({}, {})


def test_a_valley_depends_on_its_road_and_the_bridge_on_it(db):
    """A ring of 3 km; from it a road of two edges with a bridge into a valley of 40 people; a gap of 1 m on
    a second road keeps another village from being called cut off."""
    entities.sync_types(db)

    def point(x, y):
        return f"ST_Transform(ST_SetSRID(ST_MakePoint({500000 + x}, {100000 + y}), 3794), 4326)"

    def road(n, a, b, *points, public=True, cls=9):
        line = f"ST_MakeLine(ARRAY[{', '.join(point(*p) for p in points)}])"
        db.execute(
            f"INSERT INTO road_edge (edge_id, ext_id, src_node, dst_node, class, public_road, name, length_m, geom) "
            f"SELECT %s, %s, %s, %s, %s, %s, %s, ST_Length(g::geography), g FROM (SELECT {line} AS g) x",
            [n, f"E{n}", a, b, cls, public, f"cesta {n}"],
        )

    def village(name, x, y, people):
        eid = db.execute(
            f"INSERT INTO entity (type, name, geom) VALUES ('settlement', %s, ST_Buffer({point(x, y)}::geography, 150)::geometry) "
            "RETURNING entity_id", [name]).fetchone()[0]  # fmt: skip
        db.execute(
            f"INSERT INTO building (building_id, use, uses, residential_m2, geom, people) VALUES (%s, 'residential', ARRAY[1], 100, {point(x + 5, y + 5)}, %s)",
            [eid, people],
        )
        return eid

    road(0, 1, 2, (0, 0), (1000, 0))
    road(1, 2, 3, (1000, 0), (1000, 1000))
    road(2, 3, 1, (1000, 1000), (0, 0))
    road(3, 3, 4, (1000, 1000), (1000, 2000))
    road(4, 4, 5, (1000, 2000), (1000, 3000))
    road(5, 2, 6, (1000, 0), (3000, 0))
    road(6, 7, 1, (3000, 1), (3000, -500), (0, -500), (0, 0))  # ends a metre beside node 6
    town, valley, linked = village("Mesto", 0, 0, 1000), village("Dolina", 1000, 3000, 40), village("Vas", 3000, 0, 20)
    bridge = db.execute(
        f"INSERT INTO entity (type, name, geom) VALUES ('bridge', 'most', ST_MakeLine({point(1000, 1500)}, {point(1000, 1530)})), "
        f"('bridge', 'nadvoz', ST_MakeLine({point(980, 1700)}, {point(1020, 1700)})) RETURNING entity_id"
    ).fetchone()[0]

    got = road_access.run(db)
    assert got["stretches"] == 1 and got["places"] == {"settlement": 1} and got["structures"] == 1
    segment, name, access, people, minor = db.execute(
        "SELECT entity_id, name, access_class, people, minor_road FROM road_access JOIN entity USING (entity_id)"
    ).fetchone()
    assert (access, people, minor) == ("internal", 40, False) and name in ("cesta 3", "cesta 4")
    needs = dict(db.execute("SELECT dst_id, src_id FROM relation WHERE type = 'depends_on'").fetchall())
    assert needs == {segment: valley, bridge: valley}  # not on the overpass, which crosses the road
    assert town not in needs.values() and linked not in needs.values()

    answer = graph.both(db, [bridge], AT, timedelta(hours=8))
    assert answer["known"]["people"] == {"road": {"drawn": 40}} == answer["with_assumed"]["people"]
    assert [(r.entity_id, r.effect, r.confidence) for r in answer["known"]["rows"]] == [
        (valley, "no_road_access", "derived")
    ]
    with pytest.raises(ValueError, match="no entity"):
        graph.cascade(db, [10**9], AT, timedelta(hours=1), False)

    # a forest road round it is said, and a new import keeps the entity
    road(7, 8, 1, (1000, 3003), (-500, 3003), (0, 0), public=False, cls=17)  # begins 3 m beside node 5

    def again():
        db.execute("DROP TABLE _home, _of, _seg, _held, _link, _border")
        got = road_access.run(db)
        return got["border_crossings"], db.execute("SELECT entity_id, minor_road FROM road_access").fetchall()

    assert again() == (0, [(segment, True)])
    db.execute("DELETE FROM road_edge WHERE edge_id = 7")
    assert again() == (0, [(segment, False)])

    # the national border runs 10 m behind the village and beside the ring: a public path that ends there
    # may go on, a road does
    db.execute(
        f"INSERT INTO entity (type, name, geom) VALUES ('municipality', 'O', ST_Multi(ST_MakePolygon(ST_MakeLine(ARRAY["
        f"{point(-2000, -2000)}, {point(9000, -2000)}, {point(9000, 3010)}, {point(-2000, 3010)}, {point(-2000, -2000)}]))))"
    )
    road(8, 1, 9, (0, 0), (0, 3000))
    db.execute("UPDATE road_edge SET class = 10 WHERE edge_id = 4")
    assert again() == (1, [(segment, True)])
    db.execute("UPDATE road_edge SET class = 9 WHERE edge_id = 4")
    assert again() == (2, [])
