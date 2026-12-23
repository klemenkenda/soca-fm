"""Scenario type 2, closed roads (docs/SCENARIOS.md §7), on a small network worked out by hand.

Metres from the corner O. Local roads (45 km/h) but for the motorway (110 km/h); every number is a node.

    1 H --------- 2 ---------- 3 ---------- 4        H the hospital at 1, F a fire station at 4
    (0,0)      (6000,0)    (12000,0)    (18000,0)    1-2 "Dolina" 6 km, 2-3 "Prelaz" 6 km, 3-4 "Konec" 6 km
                  |            |
                  5 ---------- 6                     the way round: 2-5 6 km, 5-6 6 km, 6-3 6 km
              (6000,6000)  (12000,6000)
                               |
                               7 (12000,12000)       6-7 "Slepa", 6 km: the only way to 7
    8 -- 9, far away, not connected

    motorway: two lines 20 m apart, sections 0010 and 0610 of one name, between 1 and 4, 3 km to the south

Homes: Center at 1 (100 residents, 10 homes), Vas at 3 (60, 6), Konec at 4 (40, 5), Samota at 7 (20, one
home), Koča at 6 (4, one home), Otok at 8 (30, 5).
"""

import json

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

from pydantic import ValidationError
from test_api import V1, app, twin  # noqa: F401  (fixtures)
from test_scenarios import WHO, codes, compute, totals

from soca_fm.api import deps, models
from soca_fm.registry import entities
from soca_fm.scenarios import TYPES, closure
from soca_fm.scenarios.closure import RoadClosureSpec

X, Y = 460_000, 100_000
NODES = {1: (0, 0), 2: (6000, 0), 3: (12000, 0), 4: (18000, 0), 5: (6000, 6000), 6: (12000, 6000), 7: (12000, 12000),
         8: (30000, 30000), 9: (31000, 30000)}  # fmt: skip
ROADS = [  # edge, from, to, class, section, name
    (1, 1, 2, 9, "100001", "Dolina"),
    (2, 2, 3, 9, "100002", "Prelaz"),
    (3, 3, 4, 9, "100003", "Konec"),
    (4, 2, 5, 9, "100004", "Obvoz"),
    (5, 5, 6, 9, "100004", "Obvoz"),
    (6, 6, 3, 9, "100004", "Obvoz"),
    (7, 6, 7, 9, "100007", "Slepa"),
    (8, 8, 9, 9, "100008", "Otok"),
]
HOMES = {"Center": (1, 100, 10), "Vas": (3, 60, 6), "Konec": (4, 40, 5), "Samota": (7, 20, 1), "Koča": (6, 4, 1),
         "Otok": (8, 30, 5)}  # fmt: skip


def point(x, y):
    return f"ST_Transform(ST_SetSRID(ST_MakePoint({X + x}, {Y + y}), 3794), 4326)"


def line(*points):
    return "ST_MakeLine(ARRAY[" + ", ".join(point(*p) for p in points) + "])"


def road(conn, edge, a, b, class_, section, name, geom, km=6.0, public=True):
    conn.execute(
        "INSERT INTO road_edge (edge_id, ext_id, src_node, dst_node, class, public_road, section, name, length_m, geom) "
        f"VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, {geom})",
        [edge, str(3000 + edge), a, b, class_, public, section, name, km * 1000],
    )


def build(conn):
    entities.sync_types(conn)
    closure._kept = None

    def entity(type_, name, geom, origin=None, cls="public"):
        return conn.execute(
            f"INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs) VALUES (%s, %s, {geom}, 'exact', %s, %s) "
            "RETURNING entity_id",
            [type_, name, cls, json.dumps({"origin": origin} if origin else {})],
        ).fetchone()[0]

    box = f"ST_Multi(ST_Transform(ST_MakeEnvelope({X - 9000}, {Y - 9000}, {X + 60000}, {Y + 60000}, 3794), 4326))"
    ids = {"all": entity("municipality", "Vse", box)}
    for edge, a, b, *rest in ROADS:
        road(conn, edge, a, b, *rest, line(NODES[a], NODES[b]), km=1.0 if edge == 8 else 6.0)
    building = 0
    for name, (node, people, homes) in HOMES.items():
        x, y = NODES[node]
        ids[name] = entity(
            "settlement", name,
            f"ST_Multi(ST_Transform(ST_MakeEnvelope({X + x - 400}, {Y + y - 400}, {X + x + 400}, {Y + y + 400}, 3794), 4326))",
        )  # fmt: skip
        for _ in range(homes):
            building += 1
            conn.execute(
                "INSERT INTO building (building_id, geom, use, uses, area_m2, residential_m2, municipality_id, people) "
                f"VALUES (%s, {point(x + 5, y + 5)}, 'residential', '{{}}', 100, 100, %s, %s)",
                [building, ids["all"], people / homes],
            )
    ids["hospital"] = entity("hospital", "UKC", point(10, 10), "zzzs_rizddz:6001", "restricted")
    ids["other"] = entity("hospital", "Psihiatrija", point(18000, 10), "zzzs_rizddz:1", "restricted")
    ids["fire"] = entity("fire_station", "PGD", point(18000, 10), "osm:n1")
    ids["bridge"] = entity("bridge", "Most na prelazu", line((8000, 0), (8050, 0)))
    ids["under"] = entity("bridge", "Brv", line((9000, -30), (9000, 30)))  # crosses the road, does not carry it
    conn.execute("INSERT INTO register_import (register, file, rows) VALUES ('gurs_kgi:roads', 'r.zip', 8)")
    return ids


def motorway(conn, second=20):
    """Two carriageways from 1 to 4, each of two pieces, and a slip road beside one of them."""
    for edge, y, section, name in ((20, -3000, "0010", "ZAHOD - VZHOD"), (22, -3000 - second, "0610", "ZAHOD-VZHOD")):
        road(conn, edge, 1, 100 + edge, 1, section, name, line((0, y), (9000, y)), km=9)
        road(conn, edge + 1, 100 + edge, 4, 1, section, name, line((9000, y), (18000, y)), km=9)


@pytest.fixture
def world(db_schema):
    with db_schema.connect(autocommit=True) as conn:
        yield conn, build(conn)
    closure._kept = None


def shut(*items):
    keys = {"section": "section", "line": "ext_id", "entity": "entity_id"}
    return {"closed": [{"kind": k, keys[k]: v} for k, v in items]}


def run(conn, *items):
    return compute(conn, shut(*items), type_="road_closure")


def ways(rows, kind="hospital"):
    return {e: a for e, _v, a in rows.get("detour_min", []) if a["facility"] == kind and e}


# ------------------------------------------------------------------ by hand
def test_a_pass_is_closed_and_the_way_round_is_longer(world):
    conn, ids = world
    got, rows = run(conn, ("section", "100002"))
    assert got["status"] == "done", got["error"]
    # to the hospital: Vas had 12 km and has 6 + 18 km, Konec six more on both; at 45 km/h
    way = ways(rows)
    assert set(way) == {ids["Vas"], ids["Konec"]}  # Koča and Samota have the same way as before
    vas = way[ids["Vas"]]
    assert (vas["km_before"], vas["km_after"]) == (12, 24) and (vas["minutes_before"], vas["minutes_after"]) == (16, 32)
    assert vas["nearest_before"] == vas["nearest_after"] == ids["hospital"]  # not the psychiatric one at 4
    assert {(e, v) for e, v, _ in rows["people_longer_way_hospital"]} == {(ids["Vas"], 60), (ids["Konec"], 40)}
    assert totals(got) == {
        "road_km_closed": 6, "settlements_no_access": 0, "people_no_way_hospital": 0, "people_longer_way_hospital": 100,
        "people_no_way_fire_station": 0, "people_longer_way_fire_station": 100}  # fmt: skip
    # to the fire station at 4 only Center goes over the pass
    assert set(ways(rows, "fire_station")) == {ids["Center"]}
    everybody = next(x for x in rows["detour_min"] if x[0] is None and x[2]["facility"] == "hospital")
    assert everybody[1] == 16 and everybody[2]["p90"] == 16
    closed = rows["road_km_closed"][0][2]
    assert (closed["section"], closed["name"], closed["asked"]) == ("100002", "Prelaz", True)
    s = got["summary"]
    assert s["experimental"] and s["claim"] == "computed" and s["inputs"]["speeds_kmh"]["local road"] == 45
    assert len(s["inputs"]["hospitals"]) == 12


def test_who_had_no_way_before_is_told_and_not_counted_as_cut_off(world):
    conn, ids = world
    got, rows = run(conn, ("section", "100007"))
    assert [(e, v) for e, v, _ in rows["people_no_way_before"]] == [(None, 30)]  # Otok
    assert "(30)" in next(x["en"] for x in got["summary"]["limits"] if x["code"] == "L-ACC-BEFORE")
    assert [(e, v) for e, v, _ in rows["people_no_way_hospital"]] == [(ids["Samota"], 20)]
    assert [(e, v) for e, v, _ in rows["settlements_no_access"]] == [(ids["Samota"], 1)]
    assert totals(got)["people_no_way_hospital"] == 20 and "L-ACC-PERHAPS" not in codes(got)


def test_a_hospital_that_the_closure_itself_takes_off_the_network_is_named(world):
    conn, ids = world
    got, rows = run(conn, ("section", "100001"))  # the only road to the hospital at 1
    told = next(x for x in got["summary"]["limits"] if x["code"] == "L-ACC-FACILITY")
    name = closure.hospitals()["zzzs_rizddz:6001"]
    assert name in told["en"] and name in told["sl"] and "PGD" not in told["en"]
    assert got["summary"]["inputs"]["facilities_apart"] == [
        {"entity_id": ids["hospital"], "type": "hospital", "name": name}
    ]
    assert ids["Vas"] in {e for e, _v, _a in rows["people_no_way_hospital"]}
    # the fire station at 4 alone, and neither of them when the closed road leads past
    got, _ = run(conn, ("section", "100003"))
    assert [f["type"] for f in got["summary"]["inputs"]["facilities_apart"]] == ["fire_station"]
    got, _ = run(conn, ("section", "100002"))
    assert "L-ACC-FACILITY" not in codes(got) and got["summary"]["inputs"]["facilities_apart"] == []
    assert got["summary"]["inputs"]["roads_closed"] == [{"section": "100002", "name": "Prelaz", "km": 6.0}]


def test_nothing_is_told_of_a_single_house(world):
    conn, ids = world
    _, rows = run(conn, ("section", "100004"), ("section", "100002"))  # both ways to 3 and beyond
    few = {e: (v, a) for e, v, a in rows["people_no_way_hospital"]}
    assert few[ids["Koča"]][0] is None and few[ids["Koča"]][1]["below"] == 10
    # Samota is one home of 20 residents; with the direct road gone from 6 to 3 its way is longer, not lost
    _, rows = run(conn, ("line", "3006"))
    longer = {e for e, _v, _a in rows["people_longer_way_fire_station"]}
    assert {ids["Samota"], ids["Koča"]} <= longer
    assert not {ids["Samota"], ids["Koča"]} & set(ways(rows, "fire_station"))


def test_residents_are_told_to_the_nearest_ten(world):
    conn, ids = world
    conn.execute("UPDATE building SET people = 1.31 * people")
    got, rows = run(conn, ("section", "100002"))
    assert {e: v for e, v, _ in rows["people_longer_way_hospital"]} == {ids["Vas"]: 80, ids["Konec"]: 50}
    assert totals(got)["people_longer_way_hospital"] == 130  # of 131, not the sum of the rounded ones by chance


def test_a_forest_road_that_may_lead_round_is_told_but_not_taken(world):
    conn, ids = world
    road(conn, 30, 7, 3, 17, "900001", "Gozdna", line(NODES[7], (14000, 6000), NODES[3]), public=False)
    got, rows = run(conn, ("section", "100007"))
    (_, one, attrs), *_rest = rows["settlements_no_access"]
    assert one == 1 and attrs["perhaps"] == ["forest_road"] and "L-ACC-PERHAPS" in codes(got)


# ------------------------------------------------------------------ what is closed
def test_a_bridge_closes_the_road_that_runs_over_it(world):
    conn, ids = world
    _, over = run(conn, ("entity", ids["bridge"]))
    _, whole = run(conn, ("line", "3002"))
    assert over == whole and over["road_km_closed"][0][2]["section"] == "100002"


@pytest.mark.parametrize("item", [("section", "0010"), ("section", "0610"), ("line", "3020"), ("line", "3023")])
def test_a_motorway_is_never_closed_on_one_side_only(world, item):
    conn, ids = world
    motorway(conn)
    _, before = run(conn, ("section", "100002"))
    assert ids["Konec"] not in ways(before)  # it has the motorway: 18 km at 110 km/h
    got, rows = run(conn, item)
    assert got["status"] == "done", got["error"]
    assert ids["Konec"] in ways(rows) and "L-ACC-CARRIAGEWAYS" in codes(got)
    by = {a["section"]: (v, a["asked"]) for _e, v, a in rows["road_km_closed"]}
    km = 18 if item[0] == "section" else 9
    mine = "0010" if item[1] in ("0010", "3020") else "0610"
    assert by == {s: (km, s == mine) for s in ("0010", "0610")}


def test_one_carriageway_whose_other_is_not_found_is_refused(world):
    conn, _ = world
    motorway(conn, second=600)
    got, rows = run(conn, ("line", "3020"))
    assert got["status"] == "failed" and "two carriageways" in got["error"] and not rows
    got, _ = run(conn, ("section", "0010"))  # as a whole it is known by its name
    assert got["status"] == "done" and totals(got)["road_km_closed"] == 36


def test_two_tubes_of_one_section_are_closed_together(world):
    conn, _ = world
    motorway(conn)
    for edge, y in ((40, 2000), (41, 2060)):  # 60 m apart, one number; elsewhere the section has its other side
        road(conn, edge, 1, 200 + edge, 1, "0010", "ZAHOD - VZHOD", line((0, y), (3000, y)), km=3)
    got, rows = run(conn, ("line", "3040"))
    assert got["status"] == "done", got["error"]
    assert totals(got)["road_km_closed"] == 6 and "L-ACC-CARRIAGEWAYS" in codes(got)


def test_a_slip_road_is_closed_alone_and_its_neighbour_is_named(world):
    conn, _ = world
    for edge, y in ((50, 3000), (51, 3015)):
        road(conn, edge, 1, 200 + edge, 1, "0110", "PRIKLJ. ZAHOD", line((0, y), (400, y)), km=0.4)
    got, _ = run(conn, ("line", "3050"))
    assert totals(got)["road_km_closed"] == 0.4 and "L-ACC-CARRIAGEWAYS" not in codes(got)
    assert "PRIKLJ. ZAHOD (0110)" in next(x["en"] for x in got["summary"]["limits"] if x["code"] == "L-ACC-BESIDE")


def test_roads_that_are_not_there_are_an_error(world):
    conn, ids = world
    road(conn, 31, 7, 5, 17, "900002", "Gozdna", line(NODES[7], NODES[5]), public=False)
    for item, says in (
        (("section", "99999"), "section 99999"),
        (("section", "900002"), "no public road"),
        (("line", "77"), "line 77"),
        (("entity", 999_999), "no entity"),
        (("entity", ids["under"]), "runs over Brv"),
        (("entity", ids["hospital"]), "runs over UKC"),
        (("section", "100008"), "not connected"),
    ):
        got, rows = run(conn, item)
        assert got["status"] == "failed" and says in got["error"] and not rows, item


def test_specs_that_cannot_be_are_refused():
    for wrong in (
        {},
        {"closed": []},
        shut(("section", "1 or 1")),
        shut(("section", "0")),
        {**shut(("line", "1")), "speed": 1},
    ):
        with pytest.raises(ValidationError):
            RoadClosureSpec.model_validate(wrong)


# ------------------------------------------------------------------ the same again, and not the same
def test_the_same_question_gives_the_same_answer(world):
    conn, _ = world
    items = [("section", "100002"), ("section", "100007")]
    first = run(conn, *items)
    closure._kept = None  # another worker, which has to read the network itself
    second = run(conn, *reversed(items))
    assert first[1] == second[1]
    same = [
        {k: v for k, v in r[0]["summary"].items() if k not in ("base_time", "assumptions")} for r in (first, second)
    ]
    assert same[0] == same[1]


def test_the_network_is_read_again_when_it_changed(world, monkeypatch):
    conn, ids = world
    built = []
    real = closure._build
    monkeypatch.setattr(closure, "_build", lambda c: built.append(1) or real(c))
    run(conn, ("section", "100002"))
    run(conn, ("section", "100007"))
    assert len(built) == 1
    road(conn, 32, 2, 3, 9, "100032", "Nova", line(NODES[2], (9000, 500), NODES[3]))
    _, rows = run(conn, ("section", "100002"))
    assert len(built) == 2 and ids["Vas"] not in ways(rows)


def test_a_hospital_that_has_ended_is_no_way_to_go(world):
    """D-194: the network kept in memory is read again, and the ended place is not in it."""
    conn, ids = world
    assert run(conn, ("section", "100002"))[0]["status"] == "done"
    conn.execute("UPDATE entity SET valid_to = '2026-12-01' WHERE entity_id = %s", [ids["hospital"]])
    got, _ = run(conn, ("section", "100002"))
    assert got["status"] == "failed" and "No hospital" in got["error"]


def test_without_hospitals_or_roads_it_says_so(world):
    conn, _ = world
    conn.execute("DELETE FROM entity WHERE type = 'hospital'")
    got, _ = run(conn, ("section", "100002"))
    assert got["status"] == "failed" and "No hospital" in got["error"]


# ------------------------------------------------------------------ the endpoints
@pytest.fixture
def client(app, twin, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    with twin.connect() as conn:
        ids = build(conn)
    monkeypatch.setattr(
        deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: WHO[bearer] if bearer else None
    )
    yield (
        lambda who=None: TestClient(
            app, headers={"x-requested-with": "soca", **({"Authorization": f"Bearer {who}"} if who else {})}
        ),
        ids,
    )
    closure._kept = None


def test_a_road_is_found_by_its_name_and_closed(client):
    as_, ids = client
    analyst = as_("analyst")
    found = models.ScenarioRoads.model_validate(
        analyst.get(f"{V1}/scenario-roads", params={"q": "prelaz"}).json()
    ).items
    assert [(x.kind, x.section, x.name, x.road, x.municipality) for x in found if x.kind == "section"] == [
        ("section", "100002", "Prelaz", "local road", "Vse")]  # fmt: skip
    assert analyst.get(f"{V1}/scenario-roads", params={"q": "100007"}).json()["items"][0]["name"] == "Slepa"
    assert analyst.get(f"{V1}/scenario-roads", params={"q": "%_"}).json()["items"] == []
    assert as_().get(f"{V1}/scenario-roads", params={"q": "prelaz"}).status_code == 401

    body = {"type": "road_closure", "title": "Prelaz", "spec": shut(("section", "100002"))}
    made = models.Scenario.model_validate(analyst.post(f"{V1}/scenarios", json=body).json())
    assert isinstance(made.spec, RoadClosureSpec)
    for wrong in ({**body, "type": "exposure"}, {**body, "spec": shut(("section", "99999"))}):
        assert analyst.post(f"{V1}/scenarios", json=wrong).status_code == 422
    kinds = {k["code"] for k in analyst.get(f"{V1}/scenario-types").json()["items"]}
    assert kinds == set(TYPES) == {"exposure", "road_closure"}
