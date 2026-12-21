"""Scenarios (plan 14): type 1 on a small world counted by hand, the queue, the endpoints.

The world is laid out in metres (D96/TM) from a corner O. Municipality West is the square 0..1000 x 0..1000,
East the square 1000..2000 x 0..1000. The Q100 zone is 800..1200 x 0..200, given twice (pieces of a flood map
may lie on each other). One census cell covers everything: 200 residents, 50 of them 65 or older.

building   where        use          people  m2    in the zone
1          900, 100     residential  30      300   yes, West
2          1100, 100    residential  8       80    yes, East
3          1150, 150    education    0       500   yes, East
4          500, 500     residential  60      400   no
"""

import json
import threading

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_api import V1, app, twin  # noqa: F401  (fixtures)

from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.infra import exposure as static
from soca_fm.registry import entities
from soca_fm.scenarios import INDICATORS, TYPES, worker
from soca_fm.scenarios.base import Outcome, Row, headline
from soca_fm.scenarios.exposure import ExposureSpec

X, Y = 460_000, 100_000
CSRF = {"x-requested-with": "soca"}
ZONE = {"footprint": {"kind": "zone", "hazard": "flood", "scenario": "Q100"}}


def box(x0, y0, x1, y1):
    return f"ST_Multi(ST_Transform(ST_MakeEnvelope({X + x0}, {Y + y0}, {X + x1}, {Y + y1}, 3794), 4326))"


def point(x, y):
    return f"ST_Transform(ST_SetSRID(ST_MakePoint({X + x}, {Y + y}), 3794), 4326)"


def build(conn):
    """Put the world into the database and give the ids of what is in it."""
    entities.sync_types(conn)

    def entity(type_, name, geom, quality="exact", cls="public"):
        return conn.execute(
            f"INSERT INTO entity (type, name, geom, geom_quality, access_class) VALUES (%s, %s, {geom}, %s, %s) "
            "RETURNING entity_id",
            [type_, name, quality, cls],
        ).fetchone()[0]

    ids = {
        "west": entity("municipality", "West", box(0, 0, 1000, 1000)),
        "east": entity("municipality", "East", box(1000, 0, 2000, 1000)),
        "hospital": entity("hospital", "In", point(950, 50)),
        "outside": entity("hospital", "Out", point(500, 900)),
        "near": entity("substation", "Near", point(1260, 100), "approximate"),
        "near_exact": entity("substation", "Exact", point(1260, 120)),
        "hidden": entity("substation", "Hidden", point(1000, 100), cls="internal"),
        "line": entity("power_line", "Across", f"ST_MakeLine({point(100, 50)}, {point(1900, 50)})"),
        "beside": entity("power_line", "Beside", f"ST_MakeLine({point(500, 150)}, {point(990, 150)})"),
        "crossing": entity("power_line", "Crossing", f"ST_MakeLine({point(990, 180)}, {point(1300, 990)})"),
        "nowhere": entity("power_plant", "Nowhere", "NULL"),
    }
    for scenario, shape in (("Q100", box(800, 0, 1200, 200)), ("Q100", box(800, 0, 1200, 200)), ("valid", box(0, 0, 1000, 1000))):
        conn.execute(
            f"INSERT INTO hazard_zone (hazard, scenario, zone_id, source, geom) VALUES ('flood', %s, 'z', 'drsv_hidro', {shape})",
            [scenario],
        )
    conn.execute(
        "INSERT INTO pop_grid (cell_id, year, total, age_65_plus, source, geom) VALUES ('c', 2021, 200, 50, 'census_grid', "
        f"ST_GeometryN({box(-500, -500, 2500, 1500)}, 1))"
    )
    houses = [(1, 900, 100, "residential", 30, 300, "west"), (2, 1100, 100, "residential", 8, 80, "east"),
              (3, 1150, 150, "education", 0, 500, "east"), (4, 500, 500, "residential", 60, 400, "west")]
    for i, x, y, use, people, area, where in houses:
        conn.execute(
            "INSERT INTO building (building_id, geom, use, uses, area_m2, residential_m2, municipality_id, people) "
            f"VALUES (%s, {point(x, y)}, %s, '{{}}', %s, %s, %s, %s)",
            [i, use, area, area if people else 0, ids[where], people],
        )
    # a local road along y = 100 from 0 to 2000, and a footpath beside it
    for i, class_, public in ((1, 9, True), (2, 20, False)):
        conn.execute(
            "INSERT INTO road_edge (edge_id, ext_id, src_node, dst_node, class, public_road, length_m, geom) "
            f"VALUES (%s, %s, 1, 2, %s, %s, 2000, ST_MakeLine({point(0, 100)}, {point(2000, 100)}))",
            [i, str(i), class_, public],
        )
    conn.execute("INSERT INTO register_import (register, file, rows) VALUES ('gurs_kn:buildings', 'b.zip', 4)")
    return ids


def ring(conn, x0, y0, x1, y1):
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    got = [conn.execute(f"SELECT ST_X(g), ST_Y(g) FROM (SELECT {point(x, y)} AS g) q").fetchone() for x, y in corners]
    return {"footprint": {"kind": "polygon", "polygon": {"type": "Polygon", "coordinates": [[list(p) for p in got]]}}}


@pytest.fixture
def world(db_schema):
    with db_schema.connect(autocommit=True) as conn:
        yield conn, build(conn)


def compute(conn, spec, base="now()", type_="exposure"):
    """Save, ask, work: the way of every run. Gives the run's row and its results by indicator."""
    sid = conn.execute(
        "INSERT INTO scenario (type, title, spec, owner) VALUES (%s, 't', %s, 'me') RETURNING scenario_id",
        [type_, json.dumps(spec)],
    ).fetchone()[0]
    run_id = worker.ask(conn, sid, conn.execute(f"SELECT {base}").fetchone()[0])
    worker.work(conn, "test")
    status, error, summary = conn.execute(
        "SELECT status, error, summary FROM scenario_run WHERE scenario_run_id = %s", [run_id]
    ).fetchone()
    rows = {}
    for code, entity_id, value, attrs in conn.execute(
        "SELECT indicator, entity_id, value, attrs FROM scenario_result WHERE scenario_run_id = %s ORDER BY 1, 2, 4::text",
        [run_id],
    ):
        rows.setdefault(code, []).append((entity_id, value, attrs))
    return {"id": run_id, "scenario_id": sid, "status": status, "error": error, "summary": summary}, rows


def totals(run):
    return {t["indicator"]: t["value"] for t in run["summary"]["headline"]}


def codes(run):
    return {x["code"] for x in run["summary"]["limits"]}


# ------------------------------------------------------------------ type 1, by hand
def test_a_zone_holds_what_was_counted_by_hand(world):
    conn, ids = world
    run, rows = compute(conn, ZONE)
    assert run["status"] == "done", run["error"]
    assert {(e, v) for e, v, _ in rows["people_in_area"]} == {(ids["west"], 30), (ids["east"], 8)}
    assert {(e, v) for e, v, _ in rows["people_65_plus_in_area"]} == {(ids["west"], 7.5), (ids["east"], 2)}  # a quarter
    assert {(e, a["use"], v) for e, v, a in rows["buildings_in_area"]} == {
        (ids["west"], "residential", 1), (ids["east"], "residential", 1), (ids["east"], "education", 1)}  # fmt: skip
    assert {(e, a["use"], v) for e, v, a in rows["building_area_m2"]} == {
        (ids["west"], "residential", 300), (ids["east"], "residential", 80), (ids["east"], "education", 500)}  # fmt: skip
    # the hospital, three lines and a station that is not for everybody lie in it; another station without an exact place is 60 m outside and only listed
    assert {(e, v) for e, v, _ in rows["assets_in_area"]} == {
        (ids["hospital"], 1), (ids["line"], 1), (ids["beside"], 1), (ids["crossing"], 1), (ids["hidden"], 1), (ids["near"], 0)}  # fmt: skip
    line = next(a for e, _, a in rows["assets_in_area"] if e == ids["line"])
    assert line["municipalities"] == [ids["west"], ids["east"]]  # one row, though it crosses both
    roads = {e: v for e, v, _ in rows["road_km_in_area"]}
    assert roads == {ids["west"]: pytest.approx(0.2, rel=0.002), ids["east"]: pytest.approx(0.2, rel=0.002)}
    assert "footprint_km2" not in rows and all(a["claim"] == "count" for r in rows.values() for _, _, a in r)

    assert totals(run) == {"people_in_area": 38, "people_65_plus_in_area": 9.5, "buildings_in_area": 3,
                           "assets_in_area": 5, "road_km_in_area": pytest.approx(0.4, rel=0.002)}  # fmt: skip
    assert run["summary"]["excluded"] == [{"code": "asset_without_position", "type": "power_plant", "n": 1}]
    assert codes(run) == {"L-NOT-FORECAST", "L-EXCLUDED", "L-EXP-STATIC", "L-EXP-MAP", "L-EXP-UNMAPPED",
                          "L-POP-ESTIMATE", "L-EXP-POINT", "L-EXP-ROADS"}  # fmt: skip
    assert all(x["en"] and x["sl"] for x in run["summary"]["limits"])


def test_a_zone_gives_what_was_counted_in_advance(world):
    conn, _ = world
    advance = static.refresh(conn)["flood Q100"]
    run, rows = compute(conn, ZONE)
    got = totals(run)
    assert (got["buildings_in_area"], got["people_in_area"]) == (advance["buildings"], advance["people"])
    per = {
        (m, use): (n, area)
        for m, use, n, area in conn.execute(
            "SELECT municipality_id, category, n, area_m2 FROM exposure_static "
            "WHERE scenario = 'Q100' AND subject = 'building' AND n > 0"
        )
    }
    areas = {(e, a["use"]): v for e, v, a in rows["building_area_m2"]}
    assert {(e, a["use"]): (v, areas[e, a["use"]]) for e, v, a in rows["buildings_in_area"]} == per
    unmapped = next(x for x in run["summary"]["limits"] if x["code"] == "L-EXP-UNMAPPED")
    assert "2 buildings with about 8 residents" in unmapped["en"]  # the two in East, where the map says nothing


def test_area_and_types_narrow_it(world):
    conn, ids = world
    run, rows = compute(conn, {**ZONE, "area": [ids["east"]], "asset_types": ["hospital"]})
    assert run["status"] == "done", run["error"]
    assert totals(run)["people_in_area"] == 8 and totals(run)["assets_in_area"] == 0  # known in advance: not hidden
    assert {e for r in rows.values() for e, _, _ in r} == {ids["east"]}


def test_a_line_belongs_to_where_it_is_inside_the_shape(world):
    """Seen on the live data: a line through a municipality whose flooded part lies in the next one."""
    conn, ids = world
    west, east = (ring(conn, *b) for b in ((800, 0, 900, 200), (1100, 0, 1200, 200)))
    for shape, where in ((west, "west"), (east, "east")):
        _, rows = compute(conn, {**shape, "asset_types": ["power_line"]})
        line = next(a for e, _, a in rows["assets_in_area"] if e == ids["line"])
        assert line["municipalities"] == [ids[where]]
    run, _ = compute(conn, {**west, "area": [ids["east"]], "asset_types": ["power_line"]})
    assert totals(run)["assets_in_area"] == 0


def test_facilities_from_openstreetmap_are_said_to_be(world):
    conn, _ = world
    conn.execute(
        "INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs) "
        f"VALUES ('fire_station', 'Far', {point(100, 900)}, 'approximate', 'public', '{{\"origin\": \"osm:n1\"}}')"
    )
    run, _ = compute(conn, ZONE)
    assert "L-OSM" in codes(run)  # none lies inside, but one may be missing from the map
    run, _ = compute(conn, {**ZONE, "asset_types": ["hospital"]})
    assert run["status"] == "done" and "L-OSM" not in codes(run)


def test_a_drawn_shape_is_a_drawn_shape(world):
    conn, ids = world
    run, rows = compute(conn, ring(conn, 800, 0, 1200, 200), base="'2024-01-01Z'::timestamptz")
    assert run["status"] == "done", run["error"]
    assert totals(run)["people_in_area"] == 38 and totals(run)["buildings_in_area"] == 3
    assert rows["footprint_km2"][0][1] == pytest.approx(0.08, rel=0.002)
    # fewer than ten: never the number, neither in the rows nor in the total
    east = next((v, a) for e, v, a in rows["people_in_area"] if e == ids["east"])
    assert east[0] is None and east[1]["below"] == 10
    old = next(t for t in run["summary"]["headline"] if t["indicator"] == "people_65_plus_in_area")
    assert old["value"] is None and old["below"] == 10
    assert {"L-EXP-DRAWN", "L-REG-NOW"} <= codes(run) and not {"L-EXP-MAP", "L-EXP-UNMAPPED"} & codes(run)


def test_the_surroundings_of_an_entity(world):
    conn, ids = world
    around = {"footprint": {"kind": "buffer", "entity_id": ids["hospital"], "metres": 100}}
    run, rows = compute(conn, around)  # 100 m around (950, 50): house 1 is 71 m away, house 2 158 m
    assert run["status"] == "done", run["error"]
    assert totals(run)["people_in_area"] == 30 and totals(run)["buildings_in_area"] == 1
    assert rows["footprint_km2"][0][1] == pytest.approx(0.0314, rel=0.01)
    run, rows = compute(conn, {"footprint": {**around["footprint"], "entity_id": 999_999}})
    assert run["status"] == "failed" and "not known" in run["error"] and not rows and run["summary"] == {}


def test_the_same_question_gives_the_same_answer(world):
    conn, _ = world
    first, second = (compute(conn, ZONE) for _ in range(2))
    assert first[1] == second[1] and first[0]["id"] != second[0]["id"]
    same = [{k: v for k, v in r[0]["summary"].items() if k != "base_time"} for r in (first, second)]
    assert same[0] == same[1]


def test_unknown_ages_are_said_not_counted_as_young(world):
    conn, _ = world
    conn.execute("UPDATE pop_grid SET age_65_plus = NULL")
    run, _ = compute(conn, ZONE)
    assert totals(run)["people_65_plus_in_area"] == 0
    assert "(38)" in next(x for x in run["summary"]["limits"] if x["code"] == "L-POP-AGE")["en"]


# ------------------------------------------------------------------ what every type owes
def test_every_type_says_what_it_gives_and_gives_only_that():
    assert {i.claim for i in INDICATORS.values()} <= {"count", "computed", "could", "statistical"}
    assert all(i.name_en and i.name_sl and i.unit and set(i.types) <= set(TYPES) for i in INDICATORS.values())
    for t in TYPES.values():
        assert t.name_en and t.name_sl and any(t.code in i.types for i in INDICATORS.values())


def test_nothing_is_kept_of_a_result_that_breaks_a_rule(world, monkeypatch):
    conn, _ = world
    kind, fine = TYPES["exposure"], [{"code": "L", "en": "x", "sl": "x"}]
    for wrong in (Outcome([], [], {}), Outcome([Row("buildings_in_area", 1), Row("made_up", 1)], fine, {})):
        monkeypatch.setattr(kind, "run", lambda *a, wrong=wrong: wrong, raising=False)
        run, rows = compute(conn, ZONE)
        assert run["status"] == "failed" and not rows and run["error"] == "The computation failed (ValueError)."


def test_a_total_is_refused_where_rows_may_not_be_added_up(monkeypatch):
    import dataclasses

    monkeypatch.setitem(INDICATORS, "x", dataclasses.replace(INDICATORS["people_in_area"], code="x", additive=False))
    with pytest.raises(ValueError, match="added up"):
        headline(Outcome([Row("x", 1.0)], [], {}, headline=("x",)), False)


def test_specs_that_cannot_be_are_refused():
    square = [[14, 46], [14.1, 46], [14.1, 46.1], [14, 46]]
    ExposureSpec.model_validate({"footprint": {"kind": "polygon", "polygon": {"type": "Polygon", "coordinates": [square]}}})
    for ring_ in (square[:3], [*square[:3], [14, 46.05]], [*square[:2], [99, 46], [14, 46]]):
        with pytest.raises(ValidationError):
            ExposureSpec.model_validate({"footprint": {"kind": "polygon", "polygon": {"type": "Polygon", "coordinates": [ring_]}}})
    for wrong in ({}, {"footprint": {"kind": "zone", "scenario": "Q1"}}, {**ZONE, "area": []}, {**ZONE, "depth": 1}):
        with pytest.raises(ValidationError):
            ExposureSpec.model_validate(wrong)


# ------------------------------------------------------------------ the queue
def queued(conn):
    sid = conn.execute(
        "INSERT INTO scenario (type, title, spec, owner) VALUES ('exposure', 't', %s, 'me') RETURNING scenario_id",
        [json.dumps(ZONE)],
    ).fetchone()[0]
    return sid, worker.ask(conn, sid, conn.execute("SELECT now()").fetchone()[0])


def test_one_run_of_a_scenario_at_a_time(world):
    conn, _ = world
    sid, _run = queued(conn)
    with pytest.raises(worker.Busy):
        worker.ask(conn, sid, conn.execute("SELECT now()").fetchone()[0])
    assert conn.execute("SELECT count(*) FROM scenario_run").fetchone()[0] == 1  # nothing of the second is left
    assert worker.work(conn, "test") == 1
    worker.ask(conn, sid, conn.execute("SELECT now()").fetchone()[0])  # done: it may be asked again


def test_a_run_whose_worker_stopped_is_taken_up_until_it_was_tried_enough(world):
    conn, _ = world
    _sid, run_id = queued(conn)
    for started in range(1, worker.STARTS_MAX + 1):
        assert worker.jobs.claim(worker.QUEUE, "w", conn=conn)["attempts"] == started
        conn.execute("UPDATE scenario_run SET status = 'running' WHERE scenario_run_id = %s", [run_id])
        worker.take_up(conn, "somebody else")
        assert worker.jobs.claim(worker.QUEUE, "w", conn=conn) is None  # another's job is left alone
        worker.take_up(conn, "w")
    assert worker.jobs.claim(worker.QUEUE, "w", conn=conn) is None
    status, error = conn.execute("SELECT status, error FROM scenario_run").fetchone()
    assert status == "failed" and "interrupted" in error


def test_a_run_that_takes_too_long_is_given_up(world, monkeypatch):
    conn, _ = world
    monkeypatch.setattr(worker, "TIME_LIMIT_S", 1)
    monkeypatch.setattr(TYPES["exposure"], "run", lambda c, *a: c.execute("SELECT pg_sleep(5)"), raising=False)
    run, rows = compute(conn, ZONE)
    assert run["status"] == "failed" and "took longer" in run["error"] and not rows


# ------------------------------------------------------------------ the endpoints
INSIDE = frozenset({"public", "restricted", "internal"})
READ, WRITE = frozenset({"read", "read:restricted"}), frozenset({"read", "read:restricted", "write:scenarios"})
WHO = {
    "viewer": Access(user_id=1, login="viewer", role="viewer", via="session", scopes=READ, classes=INSIDE),
    "analyst": Access(user_id=2, login="analyst", role="analyst", via="session", scopes=WRITE, classes=INSIDE),
    "outsider": Access(user_id=3, login="outsider", role="analyst", via="session", scopes=WRITE),
    "token": Access(user_id=2, login="analyst", role="analyst", via="token", scopes=READ, classes=INSIDE),
}


@pytest.fixture
def people(app, twin, monkeypatch):  # noqa: F811
    with twin.connect() as conn:
        ids = build(conn)
        conn.execute(
            "INSERT INTO source (name, title, domain, attribution, access_class) "
            "VALUES ('gurs_kn', 'Buildings', 'infrastructure', 'GURS', 'public')"
        )
    monkeypatch.setattr(
        deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: WHO[bearer] if bearer else None
    )
    clients = {n: TestClient(app, headers={"Authorization": f"Bearer {n}", **CSRF}) for n in WHO}
    return {**clients, "nobody": TestClient(app, headers=CSRF)}, ids, twin


def new(spec=ZONE, **more):
    return {"type": "exposure", "title": "Flood", "spec": spec, **more}


def test_from_the_assumptions_to_the_results(people):
    who, ids, twin_ = people
    analyst, viewer = who["analyst"], who["viewer"]
    r = analyst.post(f"{V1}/scenarios", json=new())
    assert r.status_code == 200, r.text
    made = models.Scenario.model_validate(r.json())
    assert made.owner == "analyst" and made.access_class == "internal" and made.runs == [] and made.may_run

    r = analyst.post(f"{V1}/scenarios/{made.scenario_id}/runs")
    assert r.status_code == 200, r.text
    run = models.ScenarioRun.model_validate(r.json())
    assert run.status == "queued" and run.summary is None
    assert analyst.post(f"{V1}/scenarios/{made.scenario_id}/runs", json={}).status_code == 409
    url = f"{V1}/scenario-runs/{run.scenario_run_id}"
    assert viewer.get(url + "/results").status_code == 409  # not done yet

    with twin_.connect(autocommit=True) as conn:
        assert worker.work(conn, "test") == 1
    done = models.ScenarioRun.model_validate(viewer.get(url).json())
    assert done.status == "done" and done.summary.limits and done.summary.experimental
    got = models.ScenarioResults.model_validate(viewer.get(url + "/results").json())
    west = next(x for x in got.items if x.indicator == "people_in_area" and x.entity_id == ids["west"])
    assert (west.entity, west.value, west.unit, west.claim) == ("West", 30, "persons", "count")
    assert [c.source for c in got.attribution] == ["gurs_kn"]
    only = viewer.get(url + "/results", params={"indicator": "assets_in_area"}).json()["items"]
    assert {x["indicator"] for x in only} == {"assets_in_area"}
    assert viewer.get(url + "/results", params={"indicator": "made_up"}).status_code == 422

    text = viewer.get(url + "/results", params={"format": "csv", "lang": "sl"}).text
    head, body = [x for x in text.splitlines() if x[0] == "#"], [x for x in text.splitlines() if x[0] != "#"]
    assert any("L-EXP-STATIC" in x and "obrisa" in x for x in head) and any("assumptions" in x for x in head)
    assert any("GURS" in x for x in head) and len(body) == len(got.items) + 1
    shapes = viewer.get(url + "/results", params={"format": "geojson"}).json()
    assert shapes["run"]["summary"]["limits"] and {f["geometry"]["type"] for f in shapes["features"]} == {"Point", "LineString"}
    with twin_.connect() as conn:
        done_ = [x[0] for x in conn.execute("SELECT action FROM audit_log ORDER BY at")]
    assert done_ == ["scenario.create", "scenario.run", "scenario.export", "scenario.export"]

    listed = models.ScenarioPage.model_validate(viewer.get(f"{V1}/scenarios").json())
    assert listed.items[0].last_run_status == "done" and not listed.may_create
    assert models.Scenario.model_validate(viewer.get(f"{V1}/scenarios/{made.scenario_id}").json()).may_run is False
    kinds = models.ScenarioKinds.model_validate(viewer.get(f"{V1}/scenario-types").json())
    assert "$ref" not in json.dumps(kinds.items[0].spec_schema)


def test_two_runs_beside_each_other(people):
    who, ids, twin_ = people
    runs = []
    for spec in (ZONE, {**ZONE, "area": [ids["east"]]}):
        sid = who["analyst"].post(f"{V1}/scenarios", json=new(spec)).json()["scenario_id"]
        runs.append(who["analyst"].post(f"{V1}/scenarios/{sid}/runs").json()["scenario_run_id"])
    pair = {"a": runs[0], "b": runs[1]}
    assert who["viewer"].get(f"{V1}/scenario-runs/compare", params=pair).status_code == 409
    with twin_.connect(autocommit=True) as conn:
        assert worker.work(conn, "test") == 2
    got = models.ScenarioComparison.model_validate(who["viewer"].get(f"{V1}/scenario-runs/compare", params=pair).json())
    people_ = next(x for x in got.items if x.indicator == "people_in_area")
    assert (people_.a.value, people_.b.value, people_.difference) == (38, 8, -30)


def test_who_may_do_what(people, app):  # noqa: F811
    who, _, _ = people
    sid = who["analyst"].post(f"{V1}/scenarios", json=new()).json()["scenario_id"]
    rid = who["analyst"].post(f"{V1}/scenarios/{sid}/runs").json()["scenario_run_id"]
    reads = ["/scenario-types", "/scenarios", f"/scenarios/{sid}", f"/scenario-runs/{rid}", f"/scenario-runs/{rid}/results",
             f"/scenario-runs/compare?a={rid}&b={rid}", "/scenarios/999999", "/scenario-runs/999999"]  # fmt: skip
    for path in reads:
        assert who["nobody"].get(V1 + path).status_code == 401, path
    for path in reads[2:]:
        assert who["outsider"].get(V1 + path).status_code == 404, path  # as what does not exist
    assert who["outsider"].get(f"{V1}/scenarios").json() == {"items": [], "next": None, "may_create": False}
    bare = TestClient(app, headers={"Authorization": "Bearer analyst"})  # without the header of our page
    for client, status in ((who["nobody"], 401), (who["viewer"], 403), (who["token"], 403), (who["outsider"], 403), (bare, 403)):
        assert client.post(f"{V1}/scenarios", json=new()).status_code == status
        assert client.post(f"{V1}/scenarios/{sid}/runs").status_code == status


def test_what_cannot_be_computed_is_refused_when_it_is_saved(people):
    who, ids, _ = people
    huge = [[13.1, 45.5], [16.5, 45.5], [16.5, 46.8], [13.1, 46.8], [13.1, 45.5]]
    flat = [[14, 46], [14.1, 46], [14, 46], [14, 46]]
    for spec, says in (
        ({**ZONE, "area": [ids["hospital"]]}, "municipality"),
        ({**ZONE, "asset_types": ["castle"]}, "castle"),
        ({"footprint": {"kind": "buffer", "entity_id": 999_999, "metres": 100}}, "not known"),
        ({"footprint": {"kind": "polygon", "polygon": {"type": "Polygon", "coordinates": [huge]}}}, "at most 2000"),
        ({"footprint": {"kind": "polygon", "polygon": {"type": "Polygon", "coordinates": [flat]}}}, "empty"),
    ):
        r = who["analyst"].post(f"{V1}/scenarios", json=new(spec))
        assert r.status_code == 422 and says in r.json()["detail"], r.text
    assert who["analyst"].get(f"{V1}/scenarios").json()["items"] == []
    sid = who["analyst"].post(f"{V1}/scenarios", json=new()).json()["scenario_id"]
    for when in ("2999-01-01T00:00:00Z", "0001-01-01T00:00:00+14:00", "2026-01-01T00:00:00"):
        assert who["analyst"].post(f"{V1}/scenarios/{sid}/runs", json={"base_time": when}).status_code == 422


def test_the_newest_scenarios_come_first_page_by_page(people):
    who, _, _ = people
    made = [who["analyst"].post(f"{V1}/scenarios", json=new(title=f"s{i}")).json()["scenario_id"] for i in range(3)]
    first = who["viewer"].get(f"{V1}/scenarios", params={"limit": 2}).json()
    rest = who["viewer"].get(f"{V1}/scenarios", params={"limit": 2, "cursor": first["next"]}).json()
    assert [x["scenario_id"] for x in first["items"] + rest["items"]] == made[::-1] and rest["next"] is None


def test_the_service_works_the_queue_and_gives_a_sign_of_life(people, monkeypatch):
    who, _, _ = people
    seen = []
    monkeypatch.setattr(worker.ingest, "ON_WRITE", [lambda *a: seen.append(a)])
    sid = who["analyst"].post(f"{V1}/scenarios", json=new()).json()["scenario_id"]
    rid = who["analyst"].post(f"{V1}/scenarios/{sid}/runs").json()["scenario_run_id"]
    t = threading.Thread(target=worker.run, kwargs={"passes": 1}, daemon=True)
    t.start()
    t.join(60)
    assert not t.is_alive() and seen == [("scenarios", "heartbeat", "pass", 1)]
    assert who["viewer"].get(f"{V1}/scenario-runs/{rid}").json()["status"] == "done"
