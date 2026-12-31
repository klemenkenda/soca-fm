"""The HTTP interface (plan 08): every endpoint against a small twin in a throw-away schema."""

import datetime as dt
import gzip
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient

from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.api import __main__ as api_main
from soca_fm.api import cache, deps, limits, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app
from soca_fm.store.queries.latest import latest

V1 = "/api/v1"
TWIN = Path(__file__).parent / "fixtures" / "twin_small.sql"
DAY1, DAY2, DAY3 = "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z"


# ------------------------------------------------------------------ without a database
@pytest.fixture
def bare(monkeypatch):
    """The application with no database named."""
    from soca_fm import config
    from soca_fm.store import db as store_db

    monkeypatch.setenv("SOCA_FM_DATABASE_URL", "")
    config.reload()
    store_db.close()
    try:
        yield TestClient(create_app(listen=False), raise_server_exceptions=False)
    finally:
        monkeypatch.undo()
        config.reload()


def test_health_needs_no_database_and_ready_says_when_there_is_none(bare):
    r = bare.get(f"{V1}/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    r = bare.get(f"{V1}/ready")
    assert r.status_code == 503 and r.json()["database"] is False
    models.Ready.model_validate(r.json())


def test_failures_are_problem_json_and_never_say_what_broke(bare, monkeypatch):
    r = bare.get(f"{V1}/nothing-here")
    assert r.status_code == 404 and r.headers["content-type"] == "application/problem+json"
    assert r.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": None,
        "instance": f"{V1}/nothing-here",
    }
    r = bare.get(f"{V1}/series", params={"limit": 0, "q": "x"})
    assert r.status_code == 422 and r.headers["content-type"] == "application/problem+json"
    assert {e["field"] for e in r.json()["errors"]} == {"query.limit", "query.q"}
    assert bare.post(f"{V1}/health").status_code == 405
    # no database: 503, and nothing of the reason
    r = bare.get(f"{V1}/sources")
    assert r.status_code == 503 and "SOCA_FM" not in r.text
    # a mistake of ours: 500, and nothing of the exception
    from soca_fm.store.queries import registry

    def broken(*a, **k):
        raise ValueError("a secret detail")

    monkeypatch.setattr(registry, "quantities", broken)
    monkeypatch.setattr(deps.Db, "conn", property(lambda self: None))
    r = bare.get(f"{V1}/quantities")
    assert r.status_code == 500 and "secret" not in r.text and r.json()["title"] == "Internal Server Error"


def test_the_committed_openapi_document_is_the_generated_one():
    assert api_main.OPENAPI_FILE.read_text(encoding="utf-8") == api_main.openapi_text(), (
        "docs/openapi.json is out of date: run python -m soca_fm.api openapi --write"
    )
    doc = json.loads(api_main.openapi_text())
    assert doc["info"]["title"] == "SOCA-DT API"
    for path, methods in doc["paths"].items():
        assert path.startswith(V1)
        for method, op in methods.items():
            assert op.get("summary") and op.get("description"), f"{method} {path} is not described"
            assert "200" in op["responses"]

    def refs(node):
        if isinstance(node, dict):
            if isinstance(node.get("$ref"), str):
                yield node["$ref"]
            for value in node.values():
                yield from refs(value)
        elif isinstance(node, list):
            for item in node:
                yield from refs(item)

    # a reference that points at nothing stops the generator of the web application's client
    known = {f"#/components/schemas/{name}" for name in doc["components"]["schemas"]}
    assert set(refs(doc)) <= known


def test_the_bucket_gives_a_minute_at_once_and_earns_it_back_evenly():
    b = limits.Buckets()
    assert [b.take("a", 3, now=0.0) for _ in range(3)] == [0.0, 0.0, 0.0]
    assert b.take("a", 3, now=0.0) == pytest.approx(20.0)  # one request per 20 s
    assert b.take("b", 3, now=0.0) == 0.0  # somebody else is not held back
    assert b.take("a", 3, now=20.5) == 0.0
    assert b.take("a", 3, now=20.5) > 0


def test_the_cache_keeps_compressed_bodies_and_drops_live_ones_by_source():
    c = cache.Cache(max_bytes=100_000, max_entries=3)
    big = cache.dumps({"values": list(range(2000))})
    c.put("big", cache.entry(big, 60, live=True, sources=[1]))
    found = c.get("big")
    assert found.compressed and found.plain() == big and len(found.body) < len(big)
    c.put("small", cache.entry(b"{}", 60, live=True, sources=[2]))
    c.put("list", cache.entry(b"[]", 60, sources=[1]))
    assert not c.get("small").compressed
    assert c.invalidate(1) == 1 and c.get("big") is None and c.get("list") is not None  # only the live one
    assert c.invalidate() == 1 and c.get("small") is None
    c.put("gone", cache.entry(b"{}", -1))
    assert c.get("gone") is None  # past its time
    for i in range(5):
        c.put(i, cache.entry(b"{}", 60))
    assert len(c) == 3 and c.get(0) is None and c.get(4) is not None  # the oldest go first
    c.put("huge", cache.entry(os.urandom(20_000), 60))
    assert c.get("huge") is None  # one answer may not take the room of all others


def test_json_times_are_utc_with_z_and_nan_is_null():
    import datetime as dt

    import numpy as np

    out = json.loads(
        cache.dumps(
            {
                "aware": dt.datetime(2026, 1, 1, 13, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                "utc": dt.datetime(2026, 1, 1, 12, tzinfo=dt.UTC),
                "ts": np.array(["2026-01-01T12:00:00"], dtype="datetime64[us]"),
                "value": np.array([1.5, np.nan]),
            }
        )
    )
    assert out["utc"] == "2026-01-01T12:00:00Z" and out["ts"] == ["2026-01-01T12:00:00Z"]
    assert out["aware"] == "2026-01-01T12:00:00Z"  # another zone leaves as the same instant in UTC
    assert out["value"] == [1.5, None]


def test_json_is_written_by_the_standard_library_and_knows_what_the_store_gives():
    import datetime as dt
    import decimal

    import numpy as np
    import pandas as pd

    rows = {
        "naive": dt.datetime(2026, 1, 1, 12, 0, 0, 250000),
        "day": dt.date(2026, 1, 2),
        "frame": pd.Timestamp("2026-01-01T12:00:00+01:00"),
        "missing": pd.NaT,
        "micro": np.array(["2026-01-01T12:00:00.5", "NaT"], dtype="datetime64[us]"),
        "rows": [{"value": float("nan")}, {"value": float("inf")}, {"value": 2.5}, ("a", np.float64("nan"))],
        "numbers": [np.int64(7), np.float64(0.5), decimal.Decimal("1.25"), dt.timedelta(minutes=1)],
        "ints": np.array([1, 2]),
        "infinite": np.array([np.inf, -np.inf, 1.0]),
        "empty": np.array([], dtype="datetime64[us]"),
        "name": "Občina Šoštanj",
        3: {"set": {"b", "a"}},
    }
    raw = cache.dumps(rows)
    assert "Občina Šoštanj".encode() in raw and b", " not in raw and b"NaN" not in raw and b"Infinity" not in raw
    assert json.loads(raw) == {
        "naive": "2026-01-01T12:00:00.250000Z",
        "day": "2026-01-02",
        "frame": "2026-01-01T11:00:00Z",
        "missing": None,
        "micro": ["2026-01-01T12:00:00.500000Z", None],
        "rows": [{"value": None}, {"value": None}, {"value": 2.5}, ["a", None]],
        "numbers": [7, 0.5, 1.25, 60.0],
        "ints": [1, 2],
        "infinite": [None, None, 1.0],
        "empty": [],
        "name": "Občina Šoštanj",
        "3": {"set": ["a", "b"]},
    }
    with pytest.raises(TypeError):
        cache.dumps({"what": object()})
    # orjson has open memory-safety advisories with no fixed release (D-037): it stays out of the package
    source = Path(__file__).resolve().parents[1] / "src" / "soca_fm"
    imports = re.compile(r"^\s*(import|from)\s+orjson\b", re.M)
    assert not [p.name for p in source.rglob("*.py") if imports.search(p.read_text(encoding="utf-8"))]
    assert "orjson" not in (source.parents[1] / "pyproject.toml").read_text(encoding="utf-8")


def test_who_may_download():
    assert Access(user_id=1, org=" ijs ").may_download and Access(user_id=1, org="JSI").may_download
    assert not Access(user_id=1, org="FRI").may_download and not Access(user_id=1, org=None).may_download
    assert not Access(org="IJS").may_download  # nobody is no person, whatever the org says
    assert Access.system().may_download


def test_language_from_the_argument_then_the_header():
    class Request:
        def __init__(self, header):
            self.headers = {"accept-language": header} if header else {}

    assert deps.get_lang(Request("sl-SI,sl;q=0.9,en;q=0.8"), None) == "sl"
    assert deps.get_lang(Request("de,en;q=0.5,sl;q=0.7"), None) == "sl"
    assert deps.get_lang(Request("de"), None) == "en" and deps.get_lang(Request(None), None) == "en"
    assert deps.get_lang(Request("sl"), "en") == "en"


# ------------------------------------------------------------------ with the small twin
@pytest.fixture
def twin(db_schema, monkeypatch):
    """The pool of the process talks to a schema that holds the small twin."""
    from soca_fm import config
    from soca_fm.store import db as store_db

    with db_schema.connect() as conn:
        conn.execute(TWIN.read_text(encoding="utf-8"))
    sep = "&" if "?" in db_schema.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{db_schema.url}{sep}options=-csearch_path%3D{db_schema.name},public")
    monkeypatch.setenv("PGTZ", "Europe/Ljubljana")  # a server or client in local time must not show in answers
    config.reload()
    store_db.close()
    try:
        yield db_schema
    finally:
        store_db.close()
        monkeypatch.undo()
        config.reload()


@pytest.fixture
def app(twin):
    return create_app(listen=False)


@pytest.fixture
def client(app):
    return TestClient(app)


INSIDER = Access(
    user_id=7,
    login="insider",
    role="operator",
    via="token",
    classes=frozenset({"public", "restricted", "internal"}),
    restricted_sources=frozenset({3}),
    internal_sources=frozenset({3}),
)


# an operator who is logged in holds the scope "ops"; a token holds only the scopes it was made with
OPERATOR = Access(user_id=8, login="operator", role="operator", via="session", scopes=frozenset({"read", "ops"}))
READER = Access(user_id=9, login="reader", role="operator", via="token", scopes=frozenset({"read"}))
IJS = Access(user_id=10, login="ijs", role="viewer", org="IJS", via="session")


@pytest.fixture
def insider(app, monkeypatch):
    """A client whose token belongs to somebody with a grant on the smart meters."""

    def resolve(conn, session_cookie=None, bearer=None, ip=None):
        return {"good": INSIDER, "ops": OPERATOR, "reader": READER, "ijs": IJS}[bearer]

    monkeypatch.setattr(deps, "resolve", resolve)
    return TestClient(app, headers={"Authorization": "Bearer good"})


def ok(response, model=None):
    assert response.status_code == 200, response.text
    body = response.json()
    if model is not None:
        model.model_validate(body)  # no field missing, none that the document does not name
    return body


def test_ready_reports_the_schema_and_the_loader(client):
    body = ok(client.get(f"{V1}/ready"), models.Ready)
    assert body["status"] == "ok" and body["schema_revision"] and body["loader_lag_s"] >= 0
    assert "supervisor_age_s" in body  # null where no scheduler has written


def test_ready_says_how_old_the_schedulers_sign_of_life_is_also_without_a_database(bare, scheduler):
    """The second machine watches the first through this, without logging in."""
    r = bare.get(f"{V1}/ready")
    assert r.status_code == 503 and r.json()["database"] is False
    assert 0 <= models.Ready.model_validate(r.json()).supervisor_age_s < 600


def test_ready_does_not_need_the_right_to_read_the_revision(client, db_schema, caplog):
    """The API's role may not read Alembic's table (it is the owner's): the revision is then unknown, the service ready."""
    from soca_fm.store import db as store_db
    from soca_fm.store.queries import system

    with store_db.connect() as conn:
        assert system.revision(conn)
        if conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]:
            # a superuser may read anything: borrow a role that may not (a superuser may make one)
            role = f"api_test_{os.getpid()}"
            conn.execute(f'CREATE ROLE "{role}"')
            try:
                conn.execute(f'GRANT USAGE ON SCHEMA "{db_schema.name}" TO "{role}"')
                conn.execute(f'SET ROLE "{role}"')
                assert system.revision(conn) is None
            finally:
                conn.rollback()  # the role, its right and the change of role were all in this transaction
        else:  # the owner of this schema: it gives up the right for a moment
            conn.execute("REVOKE SELECT ON alembic_version FROM CURRENT_USER")
            try:
                assert system.revision(conn) is None
            finally:
                conn.rollback()
    # and when the database does refuse something, the log says what; the answer does not
    import psycopg

    def refuse(conn=None):
        raise psycopg.errors.InsufficientPrivilege("permission denied for table load_ledger\nDETAIL: none")

    with pytest.MonkeyPatch.context() as patch, caplog.at_level("WARNING", logger="soca_fm.api.routers.health"):
        patch.setattr(system, "loader_state", refuse)
        r = client.get(f"{V1}/ready")
    assert r.status_code == 503 and "permission" not in r.text
    assert (
        "InsufficientPrivilege: permission denied for table load_ledger" in caplog.text and "DETAIL" not in caplog.text
    )


def test_one_worker_on_windows_two_elsewhere():
    import sys

    from soca_fm.api import __main__ as entry

    assert entry.WORKERS == (1 if sys.platform == "win32" else 2)


def test_sources_with_their_visible_series(client):
    body = ok(client.get(f"{V1}/sources"), models.SourcePage)
    assert [s["name"] for s in body["items"]] == ["arso_live", "eea_aq"] and body["next"] is None
    arso = body["items"][0]
    assert arso["n_series"] == 12 and arso["licence"] == "CC BY 4.0"
    # all there is, also beyond what this caller sees: numbers only
    assert body["total"]["sources"] >= 2 and body["total"]["series"] >= sum(s["n_series"] for s in body["items"])
    assert body["total"]["observations"] >= sum(s["n_obs"] for s in body["items"]) >= 0
    assert arso["first_ts"] == DAY1 and arso["last_ts"] == "2026-01-02T23:59:00Z"
    one = ok(client.get(f"{V1}/sources/eea_aq"), models.SourceDetail)
    assert one["attribution"] == "European Environment Agency"
    assert client.get(f"{V1}/sources/nothing").status_code == 404


def test_a_source_has_its_title_in_the_language_asked_for(client):
    from soca_fm.api import uses

    said = {k: v["name_sl"] for k, v in uses.words().items()}
    listed = ok(client.get(f"{V1}/sources?lang=sl"), models.SourcePage)["items"]
    assert {s["name"]: s["title"] for s in listed} == {n: said[n] for n in ("arso_live", "eea_aq")}
    one = f"{V1}/sources/arso_live"
    assert ok(client.get(one, headers={"Accept-Language": "sl"}))["title"] == said["arso_live"]
    english = ok(client.get(one), models.SourceDetail)["title"]  # the answer kept for the other language is not given
    assert english != said["arso_live"] and english == ok(client.get(f"{one}?lang=en"))["title"]


def test_readings_of_road_sections_are_no_series(twin, insider, db_schema):
    with db_schema.connect() as conn:
        sid, entity = conn.execute(
            "UPDATE series SET kind = 'reading' WHERE series_id = (SELECT min(s.series_id) FROM series s "
            "JOIN source so USING (source_id) WHERE so.name = 'arso_live' AND s.entity_id IS NOT NULL) "
            "RETURNING series_id, entity_id"
        ).fetchone()
        every = conn.execute("SELECT count(*) FROM series").fetchone()[0]
    body = ok(insider.get(f"{V1}/sources"), models.SourcePage)
    arso = next(s for s in body["items"] if s["name"] == "arso_live")
    assert (arso["n_series"], arso["n_road_sections"]) == (11, 1)
    assert (body["total"]["series"], body["total"]["road_sections"]) == (every - 1, 1)
    with db_schema.connect() as conn:
        events, places = conn.execute(
            "SELECT (SELECT count(*) FROM event), (SELECT count(*) FROM entity WHERE type <> 'road_segment')"
        ).fetchone()
    assert (body["total"]["events"], body["total"]["places"], body["total"]["buildings"]) == (events, places, 0)
    groups = ok(insider.get(f"{V1}/catalogue"), models.Catalogue)["groups"]
    assert sum(g["n_series"] for g in groups if g["source"] == "arso_live") == 11
    listed = insider.get(f"{V1}/series", params={"source": "arso_live", "limit": 100}).json()["items"]
    assert len(listed) == 11 and sid not in {s["series_id"] for s in listed}
    # they stay where one looks for them: at the section itself, and by their kind
    at_the_place = insider.get(f"{V1}/series", params={"entity": entity, "limit": 100}).json()["items"]
    assert sid in {s["series_id"] for s in at_the_place}
    asked = insider.get(f"{V1}/series", params={"kind": "reading"}).json()["items"]
    assert [s["series_id"] for s in asked] == [sid]


def test_the_catalogue_counts_the_paths_and_lists_a_sources_variables(insider):
    body = ok(insider.get(f"{V1}/catalogue"), models.Catalogue)
    arso = [g for g in body["groups"] if g["source"] == "arso_live"]
    assert sum(g["n_series"] for g in arso) == 12 and body.get("variables") is None
    assert all(g["domain"] and g["quantity"] for g in body["groups"])
    one = ok(insider.get(f"{V1}/catalogue", params={"source": "arso_live"}), models.Catalogue)
    assert one["n_variables"] == len(one["variables"]) >= 1
    assert sum(v["n_series"] for v in one["variables"]) == 12
    listed = insider.get(f"{V1}/series", params={"source": "arso_live", "limit": 100}).json()["items"]
    for v in one["variables"]:  # a variable is called what all its series are called
        names = {(s["name"], s["name_sl"]) for s in listed if s["variable"] == v["variable"]}
        assert (v["name"], v["name_sl"]) == (names.pop() if len(names) == 1 else (None, None))
    assert any(v["name"] for v in one["variables"])
    none = ok(insider.get(f"{V1}/catalogue", params={"q": "zzzz-nothing"}), models.Catalogue)
    assert none["groups"] == []


def test_parquet_downloads_are_for_people_of_ijs_and_hold_what_they_see(app, client, insider):
    import io

    import pyarrow.parquet as pq

    assert client.get(f"{V1}/download", params={"source": "arso_live"}).status_code == 401
    assert insider.get(f"{V1}/download", params={"source": "arso_live"}).status_code == 403  # not of IJS
    ijs = TestClient(app, headers={"Authorization": "Bearer ijs"})
    assert ijs.get(f"{V1}/download").status_code == 422  # nothing selected
    r = ijs.get(f"{V1}/download", params={"source": "arso_live"})
    assert r.status_code == 200, r.text
    assert (
        r.headers["content-type"] == "application/vnd.apache.parquet"
        and "arso_live.parquet" in r.headers["content-disposition"]
    )
    table = pq.read_table(io.BytesIO(r.content))
    assert table.column_names == ["series_id", "key", "ts", "value"] and table.num_rows > 0
    assert str(table.schema.field("ts").type) == "timestamp[us, tz=UTC]"
    meta = table.schema.metadata
    assert b"soca_dt.units" in meta and b"ARSO" in meta[b"soca_dt.attribution"]
    assert ijs.get(f"{V1}/download", params={"source": "sunseed"}).status_code == 404  # not theirs to see


def test_growth_counts_each_day_for_everybody(client, insider, db_schema):
    body = ok(client.get(f"{V1}/growth"), models.Growth)
    assert len(body["observations"]) == len(body["events"]) == 8 and min(body["observations"] + body["events"]) >= 0
    with db_schema.connect() as conn:
        day = conn.execute("SELECT count(*) FROM event WHERE t_start > now() - interval '8 days' AND t_start <= now()")
        assert sum(body["events"]) == day.fetchone()[0]
    assert insider.get(f"{V1}/growth").json() == body


def test_the_event_summary_counts_by_hour_and_cell(client):
    body = ok(client.get(f"{V1}/events/summary", params={"days": 2}), models.EventSummary)
    assert body["cell_deg"] > 0
    for row in body["by_hour"]:
        assert row["n"] > 0 and row["hour"] >= body["start"]
        assert row["type"] == "earthquake" or row["magnitude"] is None
    assert sum(r["n"] for r in body["cells"]) <= sum(r["n"] for r in body["by_hour"])
    assert client.get(f"{V1}/events/summary", params={"days": 400}).status_code == 422


def test_map_sites_put_places_apart_from_the_unplaced(client):
    body = ok(client.get(f"{V1}/map/sites"), models.MapSites)
    for site in body["sites"]:
        assert site["lon"] is not None and site["lat"] is not None
        assert site["n_series"] == sum(g["n"] for g in site["groups"])
    for site in body["unplaced"]:
        assert site["lon"] is None and site["type"] != "road_segment"


def test_a_pure_weather_station_of_a_source_of_waters_says_so(client, twin):
    from soca_fm.store.queries import registry

    def domains(conn, kind, domain):
        conn.execute(
            "UPDATE entity SET attrs = attrs || jsonb_build_object('kind', %s::text) WHERE entity_id = %s",
            [kind, entity],
        )
        conn.execute("UPDATE source SET domain = %s WHERE source_id = %s", [domain, source])
        found = next(s for s in registry.map_sites(conn, Access.system())["sites"] if s["entity_id"] == entity)
        assert found["n_series"] == sum(g["n"] for g in found["groups"])
        return {g["domain"] for g in found["groups"] if g["source"] == name}

    with twin.connect() as conn:
        entity, source, name = conn.execute(
            "SELECT entity_id, source_id, so.name FROM series JOIN source so USING (source_id) WHERE series_id = 1"
        ).fetchone()
        assert domains(conn, "meteo", "hydro") == {"meteo"}
        assert domains(conn, "hydro", "hydro") == {None}  # a gauge that also measures weather stays with the waters
        assert domains(conn, "meteo", "meteo") == {None}
        conn.rollback()


def test_the_base_map_holds_outlines_only(client):
    body = ok(client.get(f"{V1}/map/base"), models.MapBase)
    assert isinstance(body["municipalities"], list) and isinstance(body["rivers"], list)
    for shape in body["municipalities"] + body["rivers"]:
        assert shape["geometry"]["type"] in {"Polygon", "MultiPolygon", "LineString", "MultiLineString"}
    assert body["country"] is None or body["country"]["type"] in {"Polygon", "MultiPolygon", "GeometryCollection"}


def test_a_river_on_the_base_map_is_drawn_to_where_its_water_goes(twin):
    """The Poljanska Sora is long enough to be drawn; the Sora, its short way on to the Sava, is one of its own."""
    from soca_fm.store.queries import registry

    lines = {  # a hundredth of a degree of longitude is here about 775 m
        "Long": "14 46, 14.6 46",
        "Short": "14.6 46, 14.65 46",
        "Shorter": "14.65 46, 14.7 46",
        "Main": "14.7 46, 15.5 46",
        "Beyond": "15.5 46, 15.55 46",
        "Brook": "14.6 46.1, 14.6 46",
        "Hidden": "14.6 46, 14.6 45.9",
        "Gauge": "14.3 46, 14.31 46",
    }
    flows = [("Long", "Short"), ("Short", "Shorter"), ("Shorter", "Main"), ("Main", "Beyond"), ("Brook", "Short"),
             ("Long", "Hidden"), ("Long", "Gauge"), ("Beyond", "Main")]  # fmt: skip
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('watercourse', 'a', 'a', 'line'), "
            "('monitoring_station', 'b', 'b', 'point') ON CONFLICT DO NOTHING"
        )
        ids = {
            name: conn.execute(
                "INSERT INTO entity (type, name, geom, access_class) VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s) RETURNING entity_id",
                ["monitoring_station" if name == "Gauge" else "watercourse", name, f"LINESTRING({line})",
                 "internal" if name == "Hidden" else "public"],
            ).fetchone()[0]
            for name, line in lines.items()
        }  # fmt: skip
        for a, b in flows:
            conn.execute(
                "INSERT INTO relation (src_id, dst_id, type, source) VALUES (%s, %s, 'upstream_of', 'derived:river_network')",
                [ids[a], ids[b]],
            )
        drawn = [r["name"] for r in registry.map_base(conn, Access())["rivers"] if r["entity_id"] in ids.values()]
        conn.rollback()
    assert drawn == ["Long", "Short", "Shorter", "Main", "Beyond"]  # each once, no brook, nothing hidden


def test_the_roads_of_the_country_come_as_lines_by_kind(client):
    for road in ok(client.get(f"{V1}/map/roads"), models.MapRoads)["roads"]:
        assert road["kind"] in {"motorway", "main"} and road["geometry"]["type"].endswith("LineString")


def test_the_grid_has_voltages_powers_and_names_the_ends_of_a_line_without_a_name(client, twin):
    from psycopg.types.json import Jsonb

    from soca_fm.api.access import Access
    from soca_fm.store.queries import registry

    def of(kv, **more):
        return {"origin": "gurs_kgi:1", "register": {"source": "gurs_kgi", "voltage_kv": kv, **more}}

    places = [
        ("power_line", "Vod 110 kV", "LINESTRING(14 46, 14.1 46.1)", of(110, unnamed=True), "public"),
        ("power_line", "Vod 220 kV", "LINESTRING(14 46, 14.2 46.1)", of(220, unnamed=True), "public"),
        ("power_line", "Ena-Dva", "LINESTRING(14 46, 14.3 46.1)", of(400), "public"),
        ("power_line", "Hidden line", "LINESTRING(14 46, 14.4 46.1)", of(400), "internal"),
        ("substation", "Test RTP A", "POINT(14 46)", of(110), "public"),
        ("substation", "Test RTP B", "POINT(14.1 46.1)", of(110), "public"),
        ("substation", "Test RTP C", "POINT(14.2 46.1)", of(110), "public"),
        ("power_plant", "Test HE", "POINT(14.1 46.2)", {"register": {"kind": "hydro", "power_mw": 21}}, "public"),
        ("power_plant", "Test HE bare", "POINT(14.1 46.3)", {"register": {"kind": "hydro"}}, "public"),
        ("small_power_plant", "Test small", "POINT(14.1 46.4)", {"register": {"kind": "solar", "power_mw": 1}}, "public"),
    ]  # fmt: skip
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('power_line', 'a', 'a', 'line'), "
            "('substation', 'b', 'b', 'point'), ('power_plant', 'c', 'c', 'point'), ('small_power_plant', 'd', 'd', 'point') "
            "ON CONFLICT DO NOTHING"
        )
        ids = {
            name: conn.execute(
                "INSERT INTO entity (type, name, geom, attrs, access_class) VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s, %s) RETURNING entity_id",
                [kind, name, wkt, Jsonb(attrs), seen],
            ).fetchone()[0]
            for kind, name, wkt, attrs, seen in places
        }
        ties = [("Vod 110 kV", "A"), ("Vod 110 kV", "B"), ("Ena-Dva", "A"), ("Ena-Dva", "B")]
        for line, end in ties + [("Vod 220 kV", x) for x in "ABC"]:
            conn.execute(
                "INSERT INTO relation (src_id, dst_id, type, source) VALUES (%s, %s, 'connects', 'test')",
                [ids[line], ids[f"Test RTP {end}"]],
            )
        grid = registry.map_grid(conn, Access())
        conn.rollback()
    lines = {r["name"]: r for r in grid["lines"] if r["entity_id"] in ids.values()}
    assert {n: (r["voltage_kv"], r["unnamed"], r["between"]) for n, r in lines.items()} == {
        "Vod 110 kV": (110, True, ["Test RTP A", "Test RTP B"]),
        "Vod 220 kV": (220, True, []),  # three stations on it: between which two is not known
        "Ena-Dva": (400, False, []),  # its name says it
    }
    powers = {r["name"]: r["power_mw"] for r in grid["plants"] if r["entity_id"] in ids.values()}
    assert powers == {"Test HE": 21, "Test HE bare": None}  # no small ones, and no power is not a zero
    assert sum(r["entity_id"] in ids.values() for r in grid["substations"]) == 3
    ok(client.get(f"{V1}/map/grid"), models.MapGrid)


def test_the_water_areas_are_refused_without_the_grant(app, twin, client, insider, monkeypatch):
    url = f"{V1}/map/water-areas"
    assert client.get(url).status_code == 401
    assert insider.get(url).status_code == 403  # the twin holds no such source yet
    with twin.connect() as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, publisher, access_class) "
            "VALUES ('drinking_water', 'Drinking water', 'socio', 'x', 'restricted') RETURNING source_id"
        ).fetchone()[0]
        conn.commit()
    refused = insider.get(url)  # a grant, but on another source
    assert refused.status_code == 403 and "items" not in refused.json()
    granted = Access(user_id=9, login="g", role="viewer", via="session", restricted_sources=frozenset({source}))
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: granted)
    answer = TestClient(app).get(url, headers={"Authorization": "Bearer x"})
    body = ok(answer, models.MapWaterAreas)
    assert body["items"] == [] and body["since"] == 2024


def test_exposure_answers_by_category_and_by_municipality(client):
    body = ok(client.get(f"{V1}/exposure"), models.Exposure)
    assert body["scenario"] == "Q100" and body["people_are"] == "estimate"
    ok(client.get(f"{V1}/exposure", params={"by": "municipality", "scenario": "Q500"}), models.Exposure)
    assert client.get(f"{V1}/exposure", params={"scenario": "Q1000"}).status_code == 422
    assert client.get(f"{V1}/exposure", params={"hazard": "earthquake"}).status_code == 422
    slides = ok(client.get(f"{V1}/exposure", params={"hazard": "landslide"}), models.Exposure)
    assert slides["scenario"] == "high"
    assert client.get(f"{V1}/exposure", params={"hazard": "landslide", "scenario": "Q100"}).status_code == 422
    assert client.get(f"{V1}/exposure", params={"hazard": "wildfire", "scenario": "low"}).status_code == 200
    assert client.get(f"{V1}/exposure", params={"hazard": "wildfire", "scenario": "valid"}).status_code == 422


def test_a_vector_tile_is_sent_as_such_and_a_tile_that_is_not_is_refused(client):
    r = client.get(f"{V1}/tiles/roads/7/69/45.mvt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.mapbox-vector-tile")
    for layer in ("rivers", "entities", "events"):
        assert client.get(f"{V1}/tiles/{layer}/7/69/45.mvt").status_code == 200
    assert client.get(f"{V1}/tiles/floods/12/2213/1458.mvt", params={"scenario": "Q500"}).status_code == 200
    assert client.get(f"{V1}/tiles/roads/3/9/0.mvt").status_code == 400
    assert client.get(f"{V1}/tiles/roads/17/0/0.mvt").status_code == 422
    assert client.get(f"{V1}/tiles/buildings/7/69/45.mvt").status_code == 422
    assert client.get(f"{V1}/tiles/events/7/69/45.mvt", params={"days": 90}).status_code == 422


def test_a_search_gives_what_is_called_just_so_first(client, twin):
    made = [
        ("traffic_counter", "Bohinjsko jezero", None),
        ("charging_site", "Hotel Bohinj, Bohinjsko jezero", None),
        ("charging_site", "Hotel ob Bohinjsko jezero", "POINT(13.88 46.28)"),
        ("station", "BOHINJSKO JEZERO", "POINT(13.86 46.28)"),
        ("station", "Bohinjsko jezero 2", "POINT(13.87 46.28)"),
    ]
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('traffic_counter', 'a', 'a', 'point'), "
            "('charging_site', 'b', 'b', 'point') ON CONFLICT DO NOTHING"
        )
        for type_, name, wkt in made:
            conn.execute(
                "INSERT INTO entity (type, name, geom) VALUES (%s, %s, ST_GeomFromText(%s, 4326))", [type_, name, wkt]
            )

    def names(**params):
        answer = ok(client.get(f"{V1}/entities", params={"q": "bohinjsko jezero", **params}), models.EntityPage)
        return [e["name"] for e in answer["items"]], answer["next"]

    one, two, three, four, five = (name for _, name, _ in made)
    assert names()[0] == [one, two, three, four, five]  # without `order`, by id as ever
    assert names(order="match") == ([four, one, three, five, two], None)
    assert names(order="match", limit=2) == ([four, one], None)  # the best two; there is no page after them
    for wrong in ({"order": "match"}, {"order": "match", "q": "Bo", "cursor": names(limit=2)[1]}):
        assert client.get(f"{V1}/entities", params=wrong).status_code == 422


def test_a_lake_comes_before_what_is_named_after_it(client, twin):
    kinds = ("traffic_counter", "monitoring_station", "catchment", "water_body", "settlement")
    with twin.connect() as conn:
        for kind in kinds:
            conn.execute(
                "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES (%s, 'a', 'a', 'any') "
                "ON CONFLICT DO NOTHING",
                [kind],
            )
            conn.execute(
                "INSERT INTO entity (type, name, geom) VALUES (%s, 'Zeleno jezero', ST_GeomFromText('POINT(14 46)', 4326))",
                [kind],
            )
    found = ok(client.get(f"{V1}/entities", params={"q": "zeleno jezero", "order": "match"}), models.EntityPage)
    got = [e["type"] for e in found["items"]]
    assert got == ["water_body", "settlement", "traffic_counter", "monitoring_station", "catchment"]


def test_a_whole_word_comes_before_a_part_of_a_word(client, twin):
    names = ["Moravče", "Dravče (vas)", "ČHE Avče", "Avče"]
    with twin.connect() as conn:
        for name in names:
            conn.execute(
                "INSERT INTO entity (type, name, geom) VALUES ('station', %s, ST_GeomFromText('POINT(14 46)', 4326))",
                [name],
            )

    def found(q):
        answer = ok(client.get(f"{V1}/entities", params={"q": q, "order": "match"}), models.EntityPage)
        return [e["name"] for e in answer["items"]]

    assert found("avče") == ["Avče", "ČHE Avče", "Moravče", "Dravče (vas)"]
    assert found("(vas") == ["Dravče (vas)"]  # signs in the word are only signs


def test_quantities_in_the_language_asked_for(client):
    body = ok(client.get(f"{V1}/quantities"), models.QuantityPage)
    by_code = {q["code"]: q for q in body["items"]}
    assert by_code["discharge"]["name"] == "Discharge" and by_code["discharge"]["unit"] == "m3/s"
    sl = ok(client.get(f"{V1}/quantities", headers={"Accept-Language": "sl"}))
    names = {q["code"]: q["name"] for q in sl["items"]}
    assert names["discharge"] == "Pretok" and names["pm10"] == "PM10"  # no Slovenian name: the English one
    assert ok(client.get(f"{V1}/quantities", params={"lang": "sl"})) == sl


def test_entities_by_type_place_name_and_what_they_measure(client):
    def ids(**params):
        return [e["entity_id"] for e in ok(client.get(f"{V1}/entities", params=params), models.EntityPage)["items"]]

    assert ids() == [1, 2, 3, 4, 5, 6, 7, 8]  # the two meters are internal
    assert ids(type="municipality") == [7]
    assert ids(bbox="14.05,46.0,14.24,46.2") == [1, 2, 8]  # the river's box overlaps
    assert ids(q="ation 3") == [3] and ids(q="OBČINA") == [7]
    assert ids(q="100%") == [] and ids(q="St_tion") == []  # a search word is not a pattern
    assert ids(within=7) == [3, 4, 5, 6, 8] and ids(within=9) == []
    assert ids(has_quantity="pm10", type="station") == [1, 2, 3, 4, 5, 6] and ids(has_quantity="active_power") == []
    first = ok(client.get(f"{V1}/entities", params={"limit": 3}))
    assert [e["entity_id"] for e in first["items"]] == [1, 2, 3] and first["next"]
    second = ok(client.get(f"{V1}/entities", params={"limit": 3, "cursor": first["next"]}))
    assert [e["entity_id"] for e in second["items"]] == [4, 5, 6]
    last = ok(client.get(f"{V1}/entities", params={"limit": 3, "cursor": second["next"]}))
    assert [e["entity_id"] for e in last["items"]] == [7, 8] and last["next"] is None
    assert first["items"][0] | {"lon": 14.1, "lat": 46.05, "elevation_m": 310.0} == first["items"][0]
    assert client.get(f"{V1}/entities", params={"cursor": "!!"}).status_code == 400
    assert client.get(f"{V1}/entities", params={"bbox": "1,2,3"}).status_code == 422
    assert client.get(f"{V1}/entities", params={"limit": 2000}).status_code == 422


def test_the_types_of_entities_are_counted_as_the_caller_sees_them(client, insider):
    def counted(who):
        body = ok(who.get(f"{V1}/entities/types"), models.EntityTypeList)
        return {t["code"]: (t["n"], t["n_placed"]) for t in body["items"]}, body

    (anon, body), (inside, _), (again, _) = counted(client), counted(insider), counted(client)
    assert anon["station"] == (6, 6) and anon["municipality"] == (1, 1)
    assert anon["meter"] == (0, 0) and inside["meter"] == (2, 2) and again == anon
    assert [n["layer"] for n in body["networks"]] == ["roads", "rivers", "floods"]


def test_entities_as_geojson(client):
    r = client.get(f"{V1}/entities", params={"format": "geojson", "type": "municipality", "limit": 5000})
    body = ok(r, models.FeatureCollection)
    assert r.headers["content-type"] == "application/geo+json"
    (feature,) = body["features"]
    assert feature["id"] == 7 and feature["geometry"]["type"] == "Polygon"
    assert feature["properties"]["name"] == "Velika Občina" and not body["truncated"]
    assert 14.25 < feature["properties"]["lon"] < 14.65  # a point inside the area


def test_an_entity_with_its_relations_and_series(client):
    body = ok(client.get(f"{V1}/entities/1"), models.EntityDetail)
    assert body["name"] == "Station 1" and body["geometry"] == {"type": "Point", "coordinates": [14.1, 46.05]}
    assert body["xrefs"] == [{"scheme": "arso_hydro", "code": "1001"}, {"scheme": "arso_meteo", "code": "A1"}]
    # the meter that supplies it is internal: neither the relation nor the meter shows
    assert [(r["type"], r["direction"], r["entity_id"]) for r in body["relations"]] == [("upstream_of", "out", 2)]
    assert [s["series_id"] for s in body["series"]] == [1, 7, 13, 19]
    assert body["series"][0]["latest"] == {
        "ts": "2026-01-02T23:00:00Z",
        "value": 24.5,
        "prev_ts": "2026-01-02T22:00:00Z",
        "prev_value": 24.0,
    }
    assert [c["source"] for c in body["attribution"]] == ["arso_live", "eea_aq"]
    three = ok(client.get(f"{V1}/entities/3"))
    assert [(r["type"], r["direction"], r["entity_id"]) for r in three["relations"]] == [
        ("located_in", "out", 7),
        ("upstream_of", "in", 2),
        ("upstream_of", "out", 4),
    ]
    assert three["series"][0]["latest"]["value"] is None  # its newest value is flagged as wrong
    hidden, missing = client.get(f"{V1}/entities/9"), client.get(f"{V1}/entities/999")
    assert hidden.status_code == missing.status_code == 404
    assert {**hidden.json(), "instance": ""} == {**missing.json(), "instance": ""}


def test_the_neighbourhood_along_relations(client):
    def nodes(entity, **params):
        body = ok(client.get(f"{V1}/entities/{entity}/related", params=params), models.Neighbourhood)
        return [(n["entity_id"], n["depth"]) for n in body["nodes"]], [
            (e["src_id"], e["dst_id"]) for e in body["edges"]
        ]

    assert nodes(1, type="upstream_of", depth=3) == ([(1, 0), (2, 1), (3, 2), (4, 3)], [(1, 2), (2, 3), (3, 4)])
    assert nodes(1, type="upstream_of") == ([(1, 0), (2, 1)], [(1, 2)])
    assert nodes(3, depth=1)[0] == [(3, 0), (4, 1), (7, 1)]
    assert nodes(3, type="upstream_of", depth=5, direction="in")[0] == [(3, 0), (2, 1), (1, 2)]
    assert nodes(1, depth=1, direction="in")[0] == [(1, 0)]  # what supplies it is internal
    assert client.get(f"{V1}/entities/9/related").status_code == 404
    assert client.get(f"{V1}/entities/1/related", params={"depth": 9}).status_code == 422


def test_series_by_source_quantity_entity_and_key(client):
    def ids(**params):
        return [s["series_id"] for s in ok(client.get(f"{V1}/series", params=params), models.SeriesPage)["items"]]

    assert ids(limit=1000) == list(range(1, 25))  # the meters' six are internal
    assert ids(source="eea_aq") == list(range(13, 25)) and ids(source="sunseed") == []
    assert ids(quantity="air_temperature", official=True) == [1, 2, 3, 4, 5, 6]
    assert ids(quantity="air_temperature", official=False) == [19, 20, 21, 22, 23, 24]
    assert ids(entity=2) == [2, 8, 14, 20] and ids(kind="forecast") == []
    assert ids(q="S3:") == [3, 9, 15, 21] and ids(q="sunseed") == []
    page = ok(client.get(f"{V1}/series", params={"limit": 20}))
    assert len(page["items"]) == 20 and ids(limit=20, cursor=page["next"]) == [21, 22, 23, 24]
    assert [c["source"] for c in page["attribution"]] == ["arso_live", "eea_aq"]
    item = page["items"][6]
    assert item["key"] == "arso_live:S1:q" and item["period_s"] == 60.0 and item["n_obs"] == 2880
    assert item["source"] == "arso_live" and item["quantity"] == "discharge" and "meta" not in item

    one = ok(client.get(f"{V1}/series/1"), models.SeriesDetail)
    assert one["key"] == "arso_live:S1:t" and one["latest"]["value"] == 24.5
    assert one["meta"] == {"station": "S", "name": "Air temperature at 2 m"}  # never the provider's raw record
    assert one["name"] == "Air temperature at 2 m" and item["name"] is None  # what the pages call the series
    assert one["name_sl"] == "Temperatura zraka na 2 m" and item["name_sl"] is None
    assert one["first_ts"] == DAY1  # UTC, whatever zone the connection would use
    assert ok(client.get(f"{V1}/series/by-key", params={"key": "arso_live:S1:t"})) == one
    for url in (f"{V1}/series/25", f"{V1}/series/999", f"{V1}/series/by-key?key=sunseed:M1:p1", f"{V1}/series/25/data"):
        assert client.get(url).status_code == 404, url


def test_several_series_with_their_latest_values(client):
    def latest(*ids):
        return ok(client.get(f"{V1}/series/latest", params={"id": ids}), models.SeriesLatest)

    page = latest(7, 1, 7, 25, 999)  # a smart meter and an unknown one are left out, without a word
    assert [i["series_id"] for i in page["items"]] == [1, 7]
    for item in page["items"]:
        one = ok(client.get(f"{V1}/series/{item['series_id']}"))
        assert item == {k: v for k, v in one.items() if k not in ("meta", "attribution")}
    assert [c["source"] for c in page["attribution"]] == ["arso_live"]
    assert latest(25)["items"] == []
    assert client.get(f"{V1}/series/latest").status_code == 422


def test_of_a_series_that_reaches_into_the_future_the_value_of_now(client, twin):
    """The price of tomorrow is known at noon today: a tile shows what holds now, and the series still ends tomorrow."""
    with twin.connect() as conn:
        conn.execute("DELETE FROM obs WHERE series_id IN (1, 2)")
        conn.execute(
            "INSERT INTO obs (series_id, ts, value) SELECT 1, now() + h * interval '1 hour' - interval '10 minutes', 100 + h "
            "FROM generate_series(-30, 30) h UNION ALL SELECT 2, now() + d * interval '1 day', d FROM generate_series(20, 21) d"
        )
        conn.execute("DELETE FROM series_latest WHERE series_id IN (1, 2)")
        conn.execute(
            "INSERT INTO series_latest (series_id, ts, value) "
            "SELECT DISTINCT ON (series_id) series_id, ts, value FROM obs WHERE series_id IN (1, 2) ORDER BY series_id, ts DESC"
        )
        conn.commit()
    price, far, other = ok(client.get(f"{V1}/series/latest", params={"id": [1, 2, 7]}))["items"]
    assert (price["latest"]["value"], price["latest"]["prev_value"]) == (100, 99)
    assert price["last_ts"] > price["latest"]["ts"]
    assert far["latest"]["value"] == 21  # nothing in the past week: the newest there is
    assert other["latest"] == ok(client.get(f"{V1}/series/7"))["latest"]


def test_a_chart_is_the_other_answers_in_one(client):
    def chart(series, **params):
        return ok(client.get(f"{V1}/series/{series}/chart", params=params), models.SeriesChart)

    for number, days in ((1, 1), (7, 1), (7, 30)):
        body = chart(number, days=days)
        assert body["series"] == ok(client.get(f"{V1}/series/{number}"))
        window = {"start": body["data"]["start"], "end": body["data"]["end"], "max_points": 1500}
        assert body["data"] == ok(client.get(f"{V1}/series/{number}/data", params=window))
        assert body["rules"] == ok(client.get(f"{V1}/series/{number}/rules"))["items"]
        assert body["data"]["ts"] and body["data"]["end"] > body["series"]["last_ts"]  # the last value is in it
    assert chart(7, days=366)["data"]["start"] == body["series"]["first_ts"]  # no further back than the series
    assert chart(7, days=1, max_points=10)["data"]["resolution"] != "raw"
    for hidden in (25, 999):  # a smart meter, and no series at all: the same answer
        assert client.get(f"{V1}/series/{hidden}/chart").status_code == 404
    assert client.get(f"{V1}/series/1/chart", params={"days": 0}).status_code == 422


def test_a_series_ends_at_its_latest_value_even_when_its_row_lags(client, twin):
    """The loader writes series.last_ts up to an hour late: until then the end is that of series_latest."""
    with twin.connect() as c:
        c.execute("UPDATE series SET last_ts = last_ts - interval '50 minutes' WHERE series_id = 1")
        entity = c.execute("SELECT entity_id FROM series WHERE series_id = 1").fetchone()[0]
    body = ok(client.get(f"{V1}/series/1/chart", params={"days": 1}))
    latest = body["series"]["latest"]["ts"]
    assert body["series"]["last_ts"] == latest == body["data"]["ts"][-1]
    here = {s["series_id"]: s for s in ok(client.get(f"{V1}/entities/{entity}"))["series"]}
    assert here[1]["last_ts"] == latest
    site = next(s for s in ok(client.get(f"{V1}/map/sites"))["sites"] if s["entity_id"] == entity)
    assert site["last_ts"] >= latest


def test_the_values_of_a_series_as_columns(client):
    def data(series, **params):
        return ok(client.get(f"{V1}/series/{series}/data", params=params), models.SeriesData)

    day = data(1, start=DAY1, end=DAY2, resolution="raw")
    assert day["resolution"] == "raw" and day["unit"] == "Cel" and (day["start"], day["end"]) == (DAY1, DAY2)
    assert len(day["ts"]) == len(day["value"]) == 24 and "min" not in day  # the end is exclusive
    assert day["ts"][0] == DAY1 and day["ts"][-1] == "2026-01-01T23:00:00Z"
    assert day["value"][:6] == [1.0, 1.5, 2.0, 2.5, 3.0, None]  # the flagged value is hidden, its time stays
    assert day["attribution"][0]["source"] == "arso_live"
    assert data(1, start="2026-01-01T01:00:00+01:00", end="2026-01-01T02:00:00+01:00")["ts"] == [DAY1]

    # 2880 values a minute apart are more than 2000 points: hours
    auto = data(7, start=DAY1, end=DAY3)
    assert auto["resolution"] == "1h" and len(auto["ts"]) == 48
    assert (auto["value"][0], auto["min"][0], auto["max"][0]) == (29.5, 0.0, 59.0)
    assert data(7, start=DAY1, end=DAY3, max_points=5000)["resolution"] == "raw"
    assert data(7, start=DAY1, end=DAY3, max_points=10)["resolution"] == "1d"
    days = data(7, start=DAY1, end=DAY3, resolution="1d")
    assert days["ts"] == [DAY1, DAY2] and days["value"] == [719.5, 2159.5]
    hours = data(1, start=DAY1, end=DAY2, resolution="1h")
    assert len(hours["ts"]) == 23 and "2026-01-01T05:00:00Z" not in hours["ts"]  # no bucket of flagged values only
    assert data(1, start="2030-01-01T00:00:00Z", end="2030-01-02T00:00:00Z")["ts"] == []
    assert data(1)["ts"] == []  # the last seven days: the twin's data are older

    r = client.get(f"{V1}/series/1/data", params={"start": DAY1, "end": DAY2, "resolution": "raw", "format": "csv"})
    lines = r.text.splitlines()
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert lines[:2] == ["ts,value", "2026-01-01T00:00:00Z,1.0"] and len(lines) == 25 and lines[6].endswith(",")
    assert client.get(f"{V1}/series/1/data", params={"start": DAY2, "end": DAY1}).status_code == 422
    assert client.get(f"{V1}/series/1/data", params={"resolution": "5m"}).status_code == 422


def test_a_value_that_is_a_limit_says_so_and_an_old_remark_changes_nothing(client):
    """D-199. While old values still have 9 ("other"), the answer is as it was: no word that nobody can vouch for."""
    from soca_fm.store import db as store_db

    params = {"start": DAY1, "end": DAY2, "resolution": "raw"}
    address = f"{V1}/series/1/data"

    def fresh():
        return TestClient(create_app(listen=False))  # an answer is kept for a while

    def flag(number, *hours):
        with store_db.use(None) as conn:
            for h in hours:
                conn.execute(
                    "UPDATE obs SET flag = %s WHERE series_id = 1 AND ts = %s::timestamptz + %s * interval '1 hour'",
                    [number, DAY1, h],
                )
            conn.commit()

    before = ok(fresh().get(address, params=params), models.SeriesData)
    assert "remarks" not in before
    flag(9, 1, 3, 7, 8)
    assert ok(fresh().get(address, params=params), models.SeriesData) == before
    flag(6, 1, 3)
    flag(7, 7)
    flag(8, 8)
    remarks = {"below_detection": [1, 3], "fewer_than": [7], "above_range": [8]}
    assert ok(fresh().get(address, params=params), models.SeriesData) == {**before, "remarks": remarks}
    body = {"series": [1, 7], "start": DAY1, "end": "2026-01-01T09:00:00Z", "resolution": "raw"}
    both = ok(fresh().post(f"{V1}/data/query", json=body), models.QueryData)["series"]
    assert [s.get("remarks") for s in both] == [remarks, None]
    assert "remarks" not in fresh().get(address, params={**params, "resolution": "1h"}).json()
    lines = fresh().get(address, params={**params, "format": "csv"}).text.splitlines()
    assert lines[:3] == ["ts,value,remark", "2026-01-01T00:00:00Z,1.0,", "2026-01-01T01:00:00Z,1.5,below_detection"]
    assert lines[6] == "2026-01-01T05:00:00Z,,"  # hidden by its provider, without a word


def test_the_latest_value_says_that_it_is_a_limit(client):
    from soca_fm.store import db as store_db

    def latest():
        return ok(TestClient(create_app(listen=False)).get(f"{V1}/series/1"), models.SeriesDetail)["latest"]

    before = latest()
    for number, word in ((9, None), (7, "fewer_than")):
        with store_db.use(None) as conn:
            assert conn.execute("UPDATE series_latest SET flag = %s WHERE series_id = 1", [number]).rowcount == 1
            conn.commit()
        assert latest() == ({**before, "remark": word} if word else before)
        page = ok(TestClient(create_app(listen=False)).get(f"{V1}/latest?quantity=air_temperature"), models.LatestPage)
        mine = [r for r in page["items"] if r["series_id"] == 1]
        assert [r.get("remark") for r in mine] == [word] and "flag" not in mine[0]


def test_the_latest_values_name_the_series_where_the_quantity_says_too_little(client, monkeypatch):
    from soca_fm.api.routers import latest as latest_router
    from soca_fm.store import db as store_db

    def newest():
        page = ok(TestClient(create_app(listen=False)).get(f"{V1}/latest?quantity=air_temperature"), models.LatestPage)
        (mine,) = (r for r in page["items"] if r["series_id"] == 1)
        return mine.get("series_name"), mine.get("series_name_sl")

    with store_db.use(None) as conn:
        (before,) = conn.execute("SELECT meta FROM series WHERE series_id = 1").fetchone()
        conn.execute(
            """UPDATE series SET meta = coalesce(meta, '{}') || '{"name": "Fuel price, diesel"}' WHERE series_id = 1"""
        )
        conn.commit()
    try:
        assert newest() == (None, None)
        monkeypatch.setattr(latest_router, "SAYS_LITTLE", {"air_temperature"})
        assert newest() == ("Fuel price, diesel", "Cena goriva dizel")
    finally:
        with store_db.use(None) as conn:
            conn.execute(
                "UPDATE series SET meta = %s::jsonb WHERE series_id = 1", [before and json.dumps(before) or "{}"]
            )
            conn.commit()


def test_more_than_a_million_values_are_refused(client, monkeypatch):
    from soca_fm.api.routers import data as data_router

    monkeypatch.setattr(data_router, "MAX_ROWS", 1000)
    params = {"start": DAY1, "end": DAY3, "resolution": "raw"}
    r = client.get(f"{V1}/series/7/data", params=params)
    assert r.status_code == 422 and "resolution" in r.json()["detail"]
    assert client.get(f"{V1}/series/1/data", params=params).status_code == 200  # 48 values


def test_several_series_in_one_call(client):
    r = client.post(f"{V1}/data/query", json={"series": [2, 1, 13], "start": DAY1, "end": DAY2, "resolution": "raw"})
    body = ok(r, models.QueryData)
    assert [s["series_id"] for s in body["series"]] == [1, 2, 13] and body["resolution"] == "raw"
    assert [len(s["ts"]) for s in body["series"]] == [24, 24, 24]
    assert body["series"][1]["value"][:2] == [2.0, 2.5] and body["series"][2]["unit"] == "ug/m3"
    assert [c["source"] for c in body["attribution"]] == ["arso_live", "eea_aq"]
    auto = ok(client.post(f"{V1}/data/query", json={"series": [7, 1], "start": DAY1, "end": DAY3, "max_points": 100}))
    assert auto["resolution"] == "1h" and [len(s["ts"]) for s in auto["series"]] == [47, 48]
    assert "min" in auto["series"][0]
    for body in ({"series": [1, 25]}, {"series": [1, 999]}):
        assert client.post(f"{V1}/data/query", json=body).status_code == 404
    for body in ({"series": []}, {"series": [1], "more": 1}, {"series": list(range(60))}):
        assert client.post(f"{V1}/data/query", json=body).status_code == 422


def test_the_latest_value_of_a_quantity_at_every_entity(client):
    body = ok(client.get(f"{V1}/latest", params={"quantity": "air_temperature"}), models.LatestPage)
    items = body["items"]
    assert [i["entity_id"] for i in items] == [1, 2, 3, 4, 5, 6]
    assert [i["series_id"] for i in items] == [1, 2, 3, 4, 5, 6]  # the official series, not the daily maximum
    assert all(i["ts"] == "2026-01-02T23:00:00Z" and i["age_s"] > 0 for i in items)
    assert items[0] | {"name": "Station 1", "lon": 14.1, "lat": 46.05, "value": 24.5, "unit": "Cel"} == items[0]
    assert [i["alert_level"] for i in items] == [None, "warning", None, None, None, None]
    assert items[2]["value"] is None  # flagged as wrong
    assert [c["source"] for c in body["attribution"]] == ["arso_live"] and not body["truncated"]
    part = ok(client.get(f"{V1}/latest", params={"quantity": "pm10", "bbox": "14.05,46.0,14.24,46.2"}))
    assert [i["entity_id"] for i in part["items"]] == [1, 2]
    assert ok(client.get(f"{V1}/latest", params={"quantity": "pm10", "type": "river"}))["items"] == []
    assert ok(client.get(f"{V1}/latest", params={"quantity": "active_power"}))["items"] == []
    assert client.get(f"{V1}/latest", params={"quantity": "nothing"}).status_code == 404
    assert client.get(f"{V1}/latest").status_code == 422
    # a value the database cannot take is the caller's mistake, not ours (found by the fuzz run)
    assert client.get(f"{V1}/latest", params={"quantity": "a\x00b"}).status_code == 422
    assert client.get(f"{V1}/series/99999999999").status_code == 404


def test_a_doubtful_series_is_not_among_the_newest_values_of_all_places(client, twin):
    with twin.connect() as c:
        c.execute("UPDATE series SET key = %s WHERE series_id = 6", [NOT_COMPARED[0]])
    items = ok(client.get(f"{V1}/latest", params={"quantity": "air_temperature"}))["items"]
    assert 6 not in [i["series_id"] for i in items] and len(items) >= 5
    assert ok(client.get(f"{V1}/series/latest", params={"id": 6}))["items"][0]["series_id"] == 6  # its own page has it


def test_values_of_the_future_are_not_the_newest_and_a_forecast_gives_way_to_a_measurement(twin):
    now = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0)
    hour = dt.timedelta(hours=1)

    def put(series, ts, value):
        with twin.connect() as c:
            c.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", [series, ts, value])
            c.execute(
                "UPDATE series_latest SET ts = %s, value = %s, flag = 0 WHERE series_id = %s", [ts, value, series]
            )

    def here():
        items = latest(conn, Access.system(), quantity)
        return {i["entity_id"]: (i["series_id"], i["ts"], i["value"]) for i in items}

    with twin.connect(autocommit=True) as conn:
        quantity = conn.execute("SELECT quantity_id FROM quantity WHERE code = 'air_temperature'").fetchone()[0]
        put(1, now - hour, 10.0)
        put(1, now, 11.0)
        put(1, now + 26 * hour, 99.0)
        assert here()[1] == (1, now, 11.0)
        # the same place gets a forecast that is as new and also reaches into tomorrow
        conn.execute("UPDATE series SET kind = 'forecast', entity_id = 1, official = true WHERE series_id = 3")
        put(3, now, 50.0)
        put(3, now + 26 * hour, 60.0)
        assert here()[1] == (1, now, 11.0)
        # with nothing measured for longer than a day the forecast stands, with the value of now
        conn.execute("DELETE FROM obs WHERE series_id = 1 AND ts > now() - interval '2 days'")
        conn.execute("UPDATE series_latest SET ts = now() - interval '2 days', value = 9 WHERE series_id = 1")
        assert here()[1] == (3, now, 50.0)


def test_the_newest_value_names_the_country_abroad_and_is_the_mean_not_the_gust(client, twin):
    with twin.connect() as c:
        c.execute('UPDATE entity SET attrs = attrs || \'{"country": "AT"}\' WHERE entity_id = 2')
        # entity 1 gets a second series of the same quantity and time, with the lower number: a maximum
        c.execute("UPDATE series SET statistic = 'max', official = false WHERE series_id = 1")
        c.execute("UPDATE series SET entity_id = 1, official = false, statistic = 'mean' WHERE series_id = 3")
        c.execute("UPDATE series_latest SET ts = (SELECT max(ts) FROM series_latest) WHERE series_id IN (1, 3)")
    items = ok(client.get(f"{V1}/latest", params={"quantity": "air_temperature"}))["items"]
    here = {i["entity_id"]: i for i in items}
    assert here[2]["country"] == "AT" and here[1]["country"] is None
    assert here[1]["series_id"] == 3  # the mean, though the maximum is as new and has the lower number


def test_who_may_see_internal_data_sees_it_and_nobody_else_does(client, insider):
    # the anonymous caller asks first, so that a cached answer of the insider would show up as a leak
    for who, seen in ((client, False), (insider, True), (client, False)):
        sources = [s["name"] for s in ok(who.get(f"{V1}/sources"))["items"]]
        assert ("sunseed" in sources) is seen
        assert (len(ok(who.get(f"{V1}/series", params={"limit": 1000}))["items"]) == 30) is seen
        assert (len(ok(who.get(f"{V1}/entities"))["items"]) == 10) is seen
        assert (who.get(f"{V1}/series/25").status_code == 200) is seen
        assert (who.get(f"{V1}/entities/9").status_code == 200) is seen
        assert (who.get(f"{V1}/series/25/data", params={"start": DAY1, "end": DAY2}).status_code == 200) is seen
        assert (who.post(f"{V1}/data/query", json={"series": [25], "start": DAY1}).status_code == 200) is seen
        assert (len(ok(who.get(f"{V1}/latest", params={"quantity": "active_power"}))["items"]) == 2) is seen
        relations = ok(who.get(f"{V1}/entities/1"))["relations"]
        assert (("supplies", "in", 9) in [(r["type"], r["direction"], r["entity_id"]) for r in relations]) is seen
    meter = ok(insider.get(f"{V1}/series/25"), models.SeriesDetail)
    assert meter["meta"] == {} and meter["access_class"] == "internal"  # who owns the meter stays in the store
    assert insider.get(f"{V1}/sources").headers["cache-control"] == "private, no-store"
    assert client.get(f"{V1}/sources").headers["cache-control"].startswith("private, max-age=")


def test_a_bad_token_is_401_and_a_dead_session_is_taken_back(client, monkeypatch):
    from soca_fm.api.access import SESSION_COOKIE, AuthError

    def refuse(conn, session_cookie=None, bearer=None, ip=None):
        if bearer:
            raise AuthError("no such token")
        return Access.anonymous(clear_cookie=True)

    monkeypatch.setattr(deps, "resolve", refuse)
    r = client.get(f"{V1}/sources", headers={"Authorization": "Bearer bad"})
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer" and "no such" not in r.text
    r = client.get(f"{V1}/quantities", cookies={SESSION_COOKIE: "old"})
    assert r.status_code == 200 and r.headers["set-cookie"].startswith(f"{SESSION_COOKIE}=; Max-Age=0")
    assert "set-cookie" not in client.get(f"{V1}/quantities").headers


def test_roles_guard_what_only_some_may_do(app, client, insider):
    from fastapi import Depends

    @app.get("/operators-only")
    def guarded(access=Depends(deps.require_role("operator"))):
        return {"login": access.login}

    @app.get("/admins-only")
    def stricter(access=Depends(deps.require_role("admin"))):
        return {}

    assert client.get("/operators-only").status_code == 401
    assert insider.get("/operators-only").json() == {"login": "insider"}
    assert insider.get("/admins-only").status_code == 403


def test_answers_are_cached_compressed_and_revalidated(app, client, monkeypatch):
    url, params = f"{V1}/series", {"limit": 1000}
    first = client.get(url, params=params)
    assert first.headers["x-cache"] == "miss" and first.headers["content-encoding"] == "gzip"
    assert first.headers["cache-control"] == f"private, max-age={cache.TTL_LIST}"
    assert "Cookie" in first.headers["vary"] and "Accept-Encoding" in first.headers["vary"]

    from soca_fm.store import db as store_db

    def no_database():
        raise AssertionError("a cached answer must not need the database")

    monkeypatch.setattr(store_db, "connect", no_database)
    again = client.get(url, params=params)
    assert again.headers["x-cache"] == "hit" and again.json() == first.json()
    assert again.headers["etag"] == first.headers["etag"]
    plain = client.get(url, params=params, headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json() == first.json()
    same = client.get(url, params=params, headers={"If-None-Match": first.headers["etag"]})
    assert same.status_code == 304 and same.content == b""
    assert len(gzip.compress(first.content)) < len(first.content)  # and it was worth compressing
    monkeypatch.undo()
    assert client.get(url, params={"limit": 999}).headers["x-cache"] == "miss"  # another question


@pytest.mark.parametrize("path", ["/series", "/latest?quantity=pm10", "/map/base", "/sources", "/events/types"])
def test_only_who_is_not_known_may_keep_an_answer(client, path, monkeypatch):
    """The same address, asked by a visitor, a person with a session and a caller with a token (D-181)."""
    from soca_fm.api.access import SESSION_COOKIE

    def resolve(conn, session_cookie=None, bearer=None, ip=None):
        return Access.anonymous(clear_cookie=True) if session_cookie == "old" else INSIDER

    monkeypatch.setattr(deps, "resolve", resolve)
    visitor = client.get(V1 + path)
    assert visitor.headers["cache-control"].startswith("private, max-age=")
    assert "Cookie" in visitor.headers["vary"] and "Authorization" not in visitor.headers["vary"]
    for session in ("good", "old"):  # also one that has run out
        person = client.get(V1 + path, headers={"Cookie": f"{SESSION_COOKIE}={session}"})
        assert person.headers["cache-control"] == "private, no-cache" and "Cookie" in person.headers["vary"]
    script = client.get(V1 + path, headers={"Authorization": "Bearer good"})
    assert script.headers["cache-control"] == "private, no-store" and "Authorization" in script.headers["vary"]
    same = client.get(V1 + path, headers={"Authorization": "Bearer good", "If-None-Match": script.headers["etag"]})
    assert same.status_code == 304 and same.headers["cache-control"] == "private, no-store"


def test_nothing_public_is_said_of_any_answer_and_alerts_are_asked_each_time(client):
    assert client.get(f"{V1}/alerts").headers["cache-control"] == "private, no-cache"
    for path in ("/auth/me", "/ready"):
        assert "no-store" in client.get(V1 + path).headers["cache-control"]
    for path in ("/sources", "/quantities", "/events", "/growth", "/map/base", "/alerts"):
        assert "public" not in client.get(V1 + path).headers["cache-control"]


def test_new_values_of_a_source_drop_what_was_made_from_it(app, client):
    latest, lists = f"{V1}/latest?quantity=air_temperature", f"{V1}/series"
    pm10 = f"{V1}/latest?quantity=pm10"
    for url in (latest, pm10, lists, f"{V1}/series/1/data", f"{V1}/series/1/data?start={DAY1}&end={DAY2}"):
        assert client.get(url).headers["x-cache"] == "miss"
    assert client.get(latest).headers["cache-control"] == f"private, max-age={cache.TTL_LATEST}"
    assert app.state.cache.invalidate(1) == 2  # arso_live: its latest values and its open-ended range
    assert client.get(latest).headers["x-cache"] == "miss"
    assert client.get(f"{V1}/series/1/data").headers["x-cache"] == "miss"
    for url in (pm10, lists, f"{V1}/series/1/data?start={DAY1}&end={DAY2}"):  # another source; not live; the past
        assert client.get(url).headers["x-cache"] == "hit", url


def test_a_slow_answer_is_made_once_for_all_who_ask():
    from concurrent.futures import ThreadPoolExecutor

    calls, go = [], threading.Event()

    def build():
        calls.append(1)
        assert go.wait(10)
        return {"n": len(calls)}

    kept = cache.Kept("slow", 60, build)
    with ThreadPoolExecutor(4) as pool:
        asked = [pool.submit(kept.get) for _ in range(4)]
        time.sleep(0.2)
        go.set()
        got = [a.result(10) for a in asked]
    assert len(calls) == 1 and sorted(state for _, state in got) == ["hit", "hit", "hit", "miss"]
    assert {found.plain() for found, _ in got} == {b'{"n":1}'}


def test_a_kept_answer_is_made_ahead_renewed_and_made_again_after_a_failure():
    calls = []

    def build():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the database is not there yet")
        return len(calls)

    kept = cache.Kept("ahead", 60, build, ahead=59.9, retry_s=0.05)  # made again after a tenth of a second
    kept.start()
    try:
        deadline = time.monotonic() + 10
        while len(calls) < 4 and time.monotonic() < deadline:
            time.sleep(0.02)
        found, state = kept.get()
        assert state == "hit" and int(found.plain()) >= 3
    finally:
        kept.stop()
        kept.join(10)
    assert not kept.is_alive()


def test_an_answer_that_ran_out_is_made_by_the_next_who_asks():
    kept = cache.Kept("old", -1, lambda: "x")
    assert kept.get()[1] == "miss" and kept.get()[1] == "miss"


def test_the_base_map_is_the_same_for_everybody_and_made_once(client):
    first = client.get(f"{V1}/map/base")
    again = client.get(f"{V1}/map/base", headers={"If-None-Match": first.headers["etag"]})
    assert first.headers["x-cache"] == "miss" and first.headers["cache-control"].startswith("private, max-age=")
    assert again.status_code == 304 and again.headers["x-cache"] == "hit"


def test_the_base_map_has_what_a_visitor_sees_whoever_asks(twin):
    """One answer for everybody: a municipality or a river that is closed drops out, also for those who may see it."""
    from soca_fm.api.routers import maps

    shapes = {
        "municipality": ("polygon", "POLYGON((14 46, 14.1 46, 14.1 46.1, 14 46.1, 14 46))"),
        "watercourse": ("line", "LINESTRING(14 46, 15 46)"),
    }
    made = []
    try:
        with twin.connect() as conn:
            for type_, (kind, wkt) in shapes.items():
                conn.execute(
                    "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES (%s, 'a', 'a', %s) ON CONFLICT DO NOTHING",
                    [type_, kind],
                )
                for access_class in ("public", "restricted", "internal"):
                    made += conn.execute(
                        "INSERT INTO entity (type, name, geom, access_class) VALUES (%s, %s, ST_GeomFromText(%s, 4326), %s) RETURNING entity_id",
                        [type_, f"{type_} {access_class}", wkt, access_class],
                    ).fetchone()
        app = create_app(listen=False)
        app.dependency_overrides[deps.get_access] = lambda: Access.system()  # first asked by one who may see all
        body = ok(TestClient(app).get(f"{V1}/map/base"), models.MapBase)
        names = {s["name"] for s in body["municipalities"] + body["rivers"] if s["entity_id"] in made}
        assert names == {"municipality public", "watercourse public"}
        with twin.connect() as conn:  # closed one day: out of the next answer
            conn.execute("UPDATE entity SET access_class = 'internal' WHERE entity_id = ANY(%s)", [made])
        after = maps._base()
        assert not [s for s in after["municipalities"] + after["rivers"] if s["entity_id"] in made]
    finally:
        with twin.connect() as conn:
            conn.execute("DELETE FROM entity WHERE entity_id = ANY(%s)", [made])


def test_the_listener_hears_the_loader(twin):
    c = cache.Cache()
    from soca_fm.config import get_settings

    listener = cache.Listener(c, get_settings().database_url, retry_s=0.2)
    listener.start()
    try:
        assert listener.ready.wait(10)
        c.put("arso", cache.entry(b"{}", 60, live=True, sources=[1]))
        c.put("eea", cache.entry(b"{}", 60, live=True, sources=[2]))
        with twin.connect() as conn:
            conn.execute("SELECT pg_notify('obs_loaded', 'arso_live')")
        deadline = time.monotonic() + 10
        while c.get("arso") is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert c.get("arso") is None and c.get("eea") is not None
        # a source registered since the listener began: it reads the names again and goes on listening
        with twin.connect() as conn:
            (new,) = conn.execute(
                "INSERT INTO source (name, title, domain) VALUES ('registered_since', 'x', 'air') RETURNING source_id"
            ).fetchone()
        c.put("new", cache.entry(b"{}", 60, live=True, sources=[new]))
        for name, key in (("registered_since", "new"), ("arso_live", "arso")):
            if key == "arso":
                c.put("arso", cache.entry(b"{}", 60, live=True, sources=[1]))
            with twin.connect() as conn:
                conn.execute("SELECT pg_notify('obs_loaded', %s)", [name])
            deadline = time.monotonic() + 10
            while c.get(key) is not None and time.monotonic() < deadline:
                time.sleep(0.05)
            assert c.get(key) is None, name
    finally:
        listener.stop()
        listener.join(30)  # it looks up from its wait once a second; a busy machine may take longer
    assert not listener.is_alive()


def test_too_many_requests_are_told_to_wait(app, client, insider):
    app.state.anonymous_per_minute = 3
    codes = [client.get(f"{V1}/quantities").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    r = client.get(f"{V1}/quantities")
    assert r.headers["content-type"] == "application/problem+json" and int(r.headers["retry-after"]) >= 1
    assert client.get(f"{V1}/health").status_code == 200  # the health check is never counted
    assert insider.get(f"{V1}/quantities").status_code == 200  # somebody logged in has an allowance of their own


def test_one_log_line_per_request_with_the_path_template(client, insider, caplog):
    caplog.set_level(logging.INFO, logger="soca_fm.api.request")
    client.get(f"{V1}/series/1")
    insider.get(f"{V1}/series/999")
    client.get(f"{V1}/nothing-here?token=abc")
    lines = [r.getMessage() for r in caplog.records if r.name == "soca_fm.api.request"]
    assert lines[0].startswith("GET /api/v1/series/{series_id} 200 ") and "user=- bytes=" in lines[0]
    assert lines[1].startswith("GET /api/v1/series/{series_id} 404 ") and "user=7 " in lines[1]
    assert lines[2].startswith("GET (no route) 404 ") and "abc" not in lines[2]


# ------------------------------------------------------------------ for operators
@pytest.fixture
def scheduler(tmp_path, monkeypatch):
    """What a supervisor would have written down: its state, a log, the history of runs."""
    from soca_fm.jobs import common as C

    for name, sub in (("JOBS", "jobs"), ("RUNS", "jobs/runs"), ("LOGS", "logs")):
        monkeypatch.setattr(C, name, tmp_path / sub)
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(C, "STATE", tmp_path / "jobs" / "state.json")
    monkeypatch.setattr(C, "HISTORY", tmp_path / "jobs" / "history.jsonl")
    now = time.time()
    state = {
        "at": now - 5,
        "host": "testhost",
        "role": "sentinel",
        "started": now - 3600,
        "boot": now - 7200,
        "free_gb": 123.4,
        "services": {"nap": {"kind": "loop", "every": 1}},
        "jobs": {"nap": {"state": "running", "last_start": now - 60}},
        "downloads": {"eobs --all": {"job": "dl_eobs", "state": "queued"}},
        "peer": None,
        "alerts": {"open": {"job:nap": {"level": "warning", "title": "nap is late", "since": now - 600}}},
    }
    C.STATE.write_text(json.dumps(state), encoding="utf-8")
    run = {"job": "nap", "started": now - 120, "finished": now - 100, "exit": 0, "errors": 0, "writes": 3, "rows": 42}
    C.HISTORY.write_text(json.dumps(run) + "\n", encoding="utf-8")
    lines = ["cut by the reader", *(f"line {i}" for i in range(100)), "GET https://example.org/x?token=abc123 ok"]
    (C.LOGS / "nap.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (C.LOGS / "other.log").write_text("not a job of the supervisor\n", encoding="utf-8")
    return C


@pytest.fixture
def operator(app, insider):
    return TestClient(app, headers={"Authorization": "Bearer ops"})


def test_only_operators_reach_the_operators_endpoints(app, client, insider, scheduler):
    reader = TestClient(app, headers={"Authorization": "Bearer reader"})
    for url in (
        "/ops/jobs",
        "/ops/jobs/nap/log",
        "/ops/ingest",
        "/ops/machines",
        "/ops/flow",
        "/ops/history",
        "/ops/missing",
        "/ops/missing-at/1",
        "/ops/missing-hours",
        "/ops/silent-stations",
        "/ops/missing-hours/arso_live",
    ):
        r = client.get(V1 + url)
        assert r.status_code == 401 and r.headers["content-type"] == "application/problem+json", url
        assert insider.get(V1 + url).status_code == 403, url  # may see the meters, may not operate
        assert reader.get(V1 + url).status_code == 403, url  # an operator's token made without the scope
        assert "running" not in r.text and "testhost" not in r.text


def test_the_scheduler_as_the_supervisor_wrote_it(operator, scheduler):
    r = operator.get(f"{V1}/ops/jobs")
    body = ok(r, models.OpsJobs)
    assert r.headers["cache-control"] == "no-store" and "etag" not in r.headers
    assert body["host"] == "testhost" and 4 < body["age_s"] < 60 and body["free_gb"] == 123.4
    assert body["jobs"]["nap"]["state"] == "running" and body["services"]["nap"]["kind"] == "loop"
    assert [a["key"] for a in body["alerts"]["open"]] == ["job:nap"] and body["solved"] == []
    assert [run[2:] for run in body["runs"]["nap"]] == [[0, 0, 3, 42]]
    scheduler.STATE.unlink()  # no supervisor has ever run here
    gone = ok(operator.get(f"{V1}/ops/jobs"), models.OpsJobs)
    assert gone["age_s"] is None and gone["jobs"] is None
    assert gone["alerts"]["open"][0]["key"] == "supervisor"


def test_how_the_downloads_go(operator, scheduler, monkeypatch, tmp_path):
    from soca_fm.jobs import downloads

    monkeypatch.setattr(downloads.ingest, "CACHE_DIR", tmp_path / "cache")
    year = [2020, 5, 3, 1, 0]
    counts = {"total": 5, "here": 3, "empty": 1, "open": 0, "missing": 1, "undated": 0, "open_here": 0, "as_of": None}
    detail = {"eobs": {**counts, "last": time.time(), "hours": [0] * 24, "years": [year]}}
    plan = {"at": time.time(), "commands": {"eobs": {"done": 4, "total": 5, "open": 0}}, "detail": detail}
    monkeypatch.setattr(scheduler, "JOBS", scheduler.STATE.parent)
    (scheduler.JOBS / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    r = operator.get(f"{V1}/ops/history")
    body = ok(r, models.OpsHistory)
    assert r.headers["cache-control"] == "no-store" and len(body["downloads"]) > 20
    eobs = next(d for d in body["downloads"] if d["command"] == "eobs")
    assert eobs["group"] == "unfinished" and eobs["parts"] == counts
    assert eobs["years"] == [{"year": 2020, "total": 5, "here": 3, "missing": 1, "open": 0, "empty": 1}]


def test_the_machines_and_the_database(operator, scheduler, twin):
    from soca_fm.jobs import machine

    machine.Machine().update(time.time(), {"nap": {"pid": None}})
    r = operator.get(f"{V1}/ops/machines")
    body = ok(r, models.OpsMachines)
    assert r.headers["cache-control"] == "no-store"
    (here,) = body["machines"]
    assert here["here"] and here["name"] == "testhost" and here["facts"]["cores"] >= 1
    assert here["sample"]["disks"] and here["jobs"]["nap"]["state"] == "running" and len(here["history"]) == 1
    assert body["database"]["size_bytes"] > 0 and body["database"]["connections"] >= 1 and body["database"]["version"]


def test_the_end_of_a_jobs_log_without_credentials(operator, scheduler):
    body = ok(operator.get(f"{V1}/ops/jobs/nap/log"), models.OpsLog)
    assert body["job"] == "nap" and len(body["lines"]) == 60 and body["lines"][-2] == "line 99"
    assert body["lines"][-1] == "GET <url> ok"  # an address may carry a token: none is shown
    assert len(ok(operator.get(f"{V1}/ops/jobs/nap/log", params={"lines": 5}))["lines"]) == 5
    assert ok(operator.get(f"{V1}/ops/jobs/dl_eobs/log"))["lines"] == []  # a known job that has not written yet
    for name in ("other", "nothing", "..%2Fjobs%2Fstate"):  # only the supervisor's jobs have a log here
        assert operator.get(f"{V1}/ops/jobs/{name}/log").status_code == 404, name
    assert operator.get(f"{V1}/ops/jobs/nap/log", params={"lines": 0}).status_code == 422


def test_the_data_flow_counts_what_the_operator_may_see(operator, twin):
    body = ok(operator.get(f"{V1}/ops/flow"), models.OpsFlow)
    facts, node = body["facts"], {n["id"]: n["records"] for n in body["nodes"]}
    names = [s["source"] for s in body["sources"]]
    assert "arso_live" in names and "sunseed" not in names  # this operator has no grant on the meters
    assert facts["collected"] == facts["db"] + facts["lake"] + facts["events"] > 0
    assert facts["waiting"] >= 0 and {x["domain"] for x in body["links"]} <= {"meteo", "aq", "hydro", "energy", "other"}
    for column in range(5):  # every record is in each column once; the first two hold what waits too
        expected = facts["collected"] + (facts["waiting"] if column < 2 else 0)
        assert sum(n["records"] for n in body["nodes"] if n["column"] == column) == expected, column
    assert "access:internal" not in node and node["store:db"] == facts["db"]


def test_what_the_loader_did(operator, twin):
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO ingest_file (path, source_id, status, rows_read, rows_loaded, error, loaded_at) VALUES "
            "('raw/eea_aq/tables/a.parquet', 2, 'failed', 5, 0, 'no such column', now() - interval '1 hour'), "
            "('raw/eea_aq/tables/old.parquet', 2, 'loaded', 7, 7, NULL, now() - interval '3 days'), "
            "('raw/sunseed/tables/m.parquet', 3, 'loaded', 9, 9, NULL, now() - interval '2 hours')"
        )
    body = ok(operator.get(f"{V1}/ops/ingest"), models.OpsIngest)
    assert body["loader_lag_s"] >= 0 and body["last_loaded"].endswith("Z")
    # this operator has no grant on the meters: their files are not listed
    assert [f["path"].split("/")[-1] for f in body["files"]] == ["x.parquet", "a.parquet", "old.parquet"]
    assert body["files"][1] | {"source": "eea_aq", "status": "failed", "error": "no such column"} == body["files"][1]
    assert body["sources"] == [
        {
            "source": "arso_live",
            "last_loaded": body["files"][0]["loaded_at"],
            "files": 1,
            "rows_loaded": 10,
            "failed": 0,
        },
        {"source": "eea_aq", "last_loaded": body["files"][1]["loaded_at"], "files": 1, "rows_loaded": 0, "failed": 1},
    ]
    one = ok(operator.get(f"{V1}/ops/ingest", params={"source": "eea_aq", "limit": 1}))
    assert [f["path"] for f in one["files"]] == ["raw/eea_aq/tables/a.parquet"]


def test_the_area_of_a_lake_that_comes_and_goes(client):
    """Only the lake has it; the level is the newest one that no flag hides (D-143)."""
    from soca_fm.store import db as store_db

    with store_db.use(None) as conn:
        source = conn.execute(
            "SELECT source_id FROM source WHERE access_class = 'public' ORDER BY 1 LIMIT 1"
        ).fetchone()[0]
        lake = conn.execute(
            "INSERT INTO entity (type, name, attrs) VALUES ((SELECT code FROM entity_type LIMIT 1), 'Lake', "
            "'{\"water_today\": true}') RETURNING entity_id"
        ).fetchone()[0]
        conn.commit()
        assert ok(client.get(f"{V1}/entities/{lake}/water"), models.WaterNow)["why_not"] == "no_level"
        series = conn.execute(
            """INSERT INTO series (key, source_id, entity_id, variable, unit, statistic, kind, access_class)
               VALUES ('arso:hydro:surface:5680:water_level_cm:live', %s, %s, 'water_level_cm', 'cm', 'instant', 'measured', 'public')
               RETURNING series_id""",
            [source, lake],
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO series_latest (series_id, ts, value) VALUES (%s, now() - interval '1 hour', 342)", [series]
        )
        conn.commit()
    # another application: its cache holds nothing of the first
    got = ok(TestClient(create_app(listen=False)).get(f"{V1}/entities/{lake}/water"), models.WaterNow)
    assert got["level_cm"] == 342 and got["low_m2"] < got["area_m2"] < got["high_m2"] < got["largest_m2"]
    assert got["attribution"]
    assert client.get(f"{V1}/entities/1/water").status_code == 404


def test_whole_series_come_by_the_day_and_without_what_the_caller_may_not_see(client):
    from soca_fm.store import db as store_db

    address = f"{V1}/series/days?key=d:one&key=d:closed&key=d:two&key=d:none"
    assert client.get(address).status_code == 404
    with store_db.use(None) as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('d', 'd', 'weather', 'public') RETURNING source_id"
        ).fetchone()[0]
        for key, access, rows in (
            ("d:two", "public", [("2024-02-28T00:00Z", 1)]),
            ("d:closed", "restricted", [("2024-02-20T00:00Z", 987654)]),
            # two readings of a day are one value; a day without any stays empty
            ("d:one", "public", [("2024-02-29T06:00Z", 10), ("2024-02-29T18:00Z", 20), ("2024-03-02T00:00Z", 0)]),
        ):
            series = conn.execute(
                "INSERT INTO series (key, source_id, unit, access_class) VALUES (%s, %s, 'cm', %s) RETURNING series_id",
                [key, source, access],
            ).fetchone()[0]
            for ts, value in rows:
                conn.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", [series, ts, value])
        conn.commit()
    got = ok(TestClient(create_app(listen=False)).get(address), models.SeriesDays)
    assert got["first"] == "2024-02-28" and [s["key"] for s in got["series"]] == ["d:one", "d:two"]
    assert [s["values"] for s in got["series"]] == [[None, 15, None, 0], [1, None, None, None]]
    assert got["attribution"] and "987654" not in json.dumps(got)
    assert client.get(f"{V1}/series/days").status_code == 422


def test_the_history_of_the_lake_leaves_its_gap_and_ends_with_the_readings(client):
    from soca_fm.store import db as store_db

    assert client.get(f"{V1}/lakes/cerknica/history").status_code == 404
    with store_db.use(None) as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('h', 'h', 'hydro', 'public') RETURNING source_id"
        ).fetchone()[0]
        for step, rows in {
            "daily": [("2024-12-30T00:00Z", 257), ("2024-12-31T00:00Z", 255)],
            # 23:30 UTC is already the next day here; an invalid reading counts for nothing
            "hourly": [("2025-01-02T23:30Z", 300), ("2025-01-03T12:00Z", 310), ("2024-12-31T12:00Z", 999)],
        }.items():
            series = conn.execute(
                """INSERT INTO series (key, source_id, variable, unit, statistic, kind, access_class)
                   VALUES (%s, %s, 'water_level_cm', 'cm', 'instant', 'measured', 'public')
                   ON CONFLICT (key) DO UPDATE SET source_id = EXCLUDED.source_id RETURNING series_id""",
                [f"arso:hydro:surface:5680:water_level_cm:{step}", source],
            ).fetchone()[0]
            for ts, value in rows:
                conn.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)", [series, ts, value])
        conn.commit()
    got = ok(TestClient(create_app(listen=False)).get(f"{V1}/lakes/cerknica/history"), models.WaterHistory)
    assert got["first"] == "2024-12-30" and got["levels"] == [257, 255, None, None, 305]
    assert got["forecast"]["days"] == [] and got["attribution"]


def test_the_history_of_the_lake_carries_the_forecast_and_credits_its_rain(client, monkeypatch):
    from soca_fm.infra import cerknica
    from soca_fm.store import db as store_db

    with store_db.use(None) as conn:
        conn.execute(
            """INSERT INTO source (name, title, domain, access_class) VALUES ('ecmwf_opendata', 'ECMWF rain', 'nwp', 'public')
               ON CONFLICT (name) DO UPDATE SET title = EXCLUDED.title, access_class = EXCLUDED.access_class"""
        )
        source = conn.execute(
            "SELECT source_id FROM source WHERE name <> 'ecmwf_opendata' AND access_class = 'public' LIMIT 1"
        ).fetchone()[0]
        series = conn.execute(
            """INSERT INTO series (key, source_id, variable, unit, statistic, kind, access_class)
               VALUES (%s, %s, 'water_level_cm', 'cm', 'instant', 'measured', 'public')
               ON CONFLICT (key) DO UPDATE SET variable = EXCLUDED.variable RETURNING series_id""",
            [cerknica.LEVEL + "daily", source],
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, '2024-12-29T00:00Z', 250, 0) ON CONFLICT DO NOTHING",
            [series],
        )
        conn.commit()
    days = [
        {"day": dt.date(2026, 12, 23), "level_cm": [320, 340, 360], "area_m2": cerknica._m2(320, 340, 360)},
        {"day": dt.date(2026, 12, 24), "level_cm": [470, 485, 500], "area_m2": cerknica._m2(470, 485, 500)},
    ]
    ahead = {"issued_at": dt.datetime(2026, 12, 22, 8, 20, tzinfo=dt.UTC), "rain_from": "2026-12-22T00:00:00+00:00",
             "rain_days": 7, "days": days, "past": [{"year": 2010, "level_cm": [319, None, 317]}]}  # fmt: skip
    monkeypatch.setattr(cerknica, "outlook", lambda conn, at: ahead)
    got = ok(TestClient(create_app(listen=False)).get(f"{V1}/lakes/cerknica/history"), models.WaterHistory)
    assert got["forecast"]["days"][0]["level_cm"] == [320, 340, 360] and got["forecast"]["rain_days"] == 7
    assert got["forecast"]["past"][0]["year"] == 2010
    assert "ECMWF rain" in str(got["attribution"])
