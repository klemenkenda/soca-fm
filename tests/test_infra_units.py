"""Plan 12, the first register: the spatial units of GURS (connector ``gurs_rpe``, importer
``soca_fm.infra.units``), and events that name their municipality."""

from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm.events import interventions
from soca_fm.events import store as event_store
from soca_fm.ingest import cli, common, gurs_rpe
from soca_fm.infra import units

FIXTURES = Path(__file__).parent / "fixtures" / "gurs_rpe"
KOMEN, MIREN = "110200000110277683", "110200000110279119"


@pytest.fixture
def data(tmp_path, monkeypatch):
    """An empty data directory of its own."""
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    monkeypatch.setenv("SOCA_FM_NO_OUTBOX", "1")
    return tmp_path


def layer(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.geojson").read_text(encoding="utf-8"))


def put_layers(data: Path, *names: str) -> None:
    for name in names or units.LAYERS:
        p = units.path_of(data, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(gzip.compress(json.dumps(layer(name)).encode("utf-8")))


# ------------------------------------------------------------------ the connector
class Resp:
    def __init__(self, js):
        self._js = js

    def json(self):
        return self._js

    def raise_for_status(self):
        pass


def service(monkeypatch, pages_of=None, announce=None):
    """The WFS, answering from the fixture; ``calls`` collects the requests."""
    calls = []

    class S:
        def get(self, url, params, **kw):
            calls.append(params)
            name = next(k for k, v in gurs_rpe.LAYERS.items() if params["typeNames"].endswith(":" + v))
            fc = layer(name)
            feats = (pages_of or fc["features"])[params["startIndex"] : params["startIndex"] + params["count"]]
            return Resp({**fc, "features": feats, "numberMatched": announce or len(fc["features"])})

    monkeypatch.setattr(gurs_rpe, "get_session", lambda *a, **k: S())
    return calls


def test_a_layer_is_read_in_pages_and_kept_whole(data, monkeypatch):
    calls = service(monkeypatch)
    monkeypatch.setattr(gurs_rpe, "PAGE", 2)
    fc = gurs_rpe.fetch(gurs_rpe.get_session(), "settlements", page=2)
    assert [f["properties"]["NAZIV"] for f in fc["features"]] == ["Miren", "Komen", "Štanjel"]
    assert [c["startIndex"] for c in calls] == [0, 2] and all(c["sortBy"] == "FEATUREID" for c in calls)
    assert fc["crs"]["properties"]["name"].endswith(":3794")


def test_pages_that_do_not_add_up_are_an_error(data, monkeypatch):
    service(monkeypatch, announce=5)
    with pytest.raises(RuntimeError, match="do not add up"):
        gurs_rpe.fetch(gurs_rpe.get_session(), "settlements")
    twice = layer("settlements")["features"][:1] * 3
    service(monkeypatch, pages_of=twice)
    with pytest.raises(RuntimeError, match="do not add up"):
        gurs_rpe.fetch(gurs_rpe.get_session(), "settlements")


def test_a_layer_on_disk_is_not_fetched_again(data, monkeypatch):
    calls = service(monkeypatch)
    products, opts = cli.parse_command(gurs_rpe, ["--layers", "municipalities,admin_units", "--dry-run"])
    assert gurs_rpe.run(products[0], opts) == ["municipalities", "admin_units"] and not calls
    assert not (data / "raw" / "gurs_rpe").exists() or not list((data / "raw" / "gurs_rpe").rglob("*.gz"))
    products, opts = cli.parse_command(gurs_rpe, ["--layers", "municipalities"])
    assert gurs_rpe.run(products[0], opts) == ["municipalities"]
    assert gurs_rpe.run(products[0], opts) == []
    got = units.read(units.path_of(data, "municipalities"), "municipalities")
    assert [u["name"] for u in got] == ["Komen", "Miren-Kostanjevica"]
    products, opts = cli.parse_command(gurs_rpe, ["--layers", "municipalities", "--force"])
    assert gurs_rpe.run(products[0], opts) == ["municipalities"]
    with pytest.raises(SystemExit):
        gurs_rpe.run("units", cli.parse_command(gurs_rpe, ["--layers", "parcels"])[1])


# ------------------------------------------------------------------ reading the files
def test_what_a_unit_carries(data):
    put_layers(data)
    komen = next(u for u in units.read(units.path_of(data, "municipalities"), "municipalities") if u["eid"] == KOMEN)
    assert komen["codes"] == [("gurs_eid", KOMEN), ("gurs_obcina", "49"), ("gurs_obcina_mid", "11027768")]
    assert komen["slug"] == "komen" and komen["register"] == {
        "source": "gurs_rpe", "eid": KOMEN, "code": 49, "changed": "2026-10-27T14:53:00Z", "mid": "11027768", "urban": False,
    }  # fmt: skip
    stanjel = next(u for u in units.read(units.path_of(data, "settlements"), "settlements") if u["name"] == "Štanjel")
    assert (
        stanjel["parent_eid"] == KOMEN
        and ("gurs_naselje", "49028") in stanjel["codes"]
        and stanjel["slug"] == "stanjel"
    )


def test_another_grid_is_refused(data):
    fc = layer("admin_units")
    fc["crs"]["properties"]["name"] = "urn:ogc:def:crs:EPSG::4326"
    p = units.path_of(data, "admin_units")
    p.parent.mkdir(parents=True)
    p.write_bytes(gzip.compress(json.dumps(fc).encode("utf-8")))
    with pytest.raises(ValueError, match="expected EPSG:3794"):
        units.read(p, "admin_units")


# ------------------------------------------------------------------ with a database
@pytest.fixture
def store(db_schema, data, monkeypatch):
    """The schema as a first run of the registry leaves it: the country, two regions under their
    NUTS codes, and the municipality and administrative unit that series of other sources name."""
    from soca_fm.registry import entities, quantities, sources
    from soca_fm.registry.normalise import Place

    with db_schema.connect() as conn:
        quantities.sync(conn)
        entities.sync_types(conn)
        sources.sync(conn)
        entities.apply(conn, entities.clusters(PLACES(Place)))
    return db_schema


def PLACES(Place):
    return [
        Place("country", "iso3166", "SI", "Slovenia"),
        Place("statistical_region", "nuts", "SI043", "Goriška"),
        Place("statistical_region", "nuts", "SI044", "Obalno-kraška"),
        Place("municipality", "obcina", "komen", "Komen"),
        Place("admin_unit", "upravna_enota", "sezana", "Sezana (administrative unit)"),
    ]


def q(store, query, params=None):
    with store.connect() as conn:
        return conn.execute(query, params).fetchall()


def test_units_become_entities_and_the_known_ones_are_not_made_twice(store, data):
    put_layers(data)
    before = dict(q(store, "SELECT x.scheme || ':' || x.code, x.entity_id FROM entity_xref x"))
    with store.connect() as conn:
        res = units.run(conn, data)
    # Komen, Sežana and the two regions existed; Miren-Kostanjevica and three settlements are new
    assert res == {"units": 8, "created": 4, "updated": 4, "xrefs": 18, "parents": 6, "missing": 0}
    after = dict(q(store, "SELECT x.scheme || ':' || x.code, x.entity_id FROM entity_xref x"))
    assert (
        after["gurs_obcina:49"]
        == after["gurs_obcina_mid:11027768"]
        == after[f"gurs_eid:{KOMEN}"]
        == before["obcina:komen"]
    )
    assert after["gurs_upravna_enota:48"] == before["upravna_enota:sezana"]
    assert (
        after["gurs_statisticna_regija:12"] == before["nuts:SI044"]
        and after["gurs_statisticna_regija:11"] == before["nuts:SI043"]
    )
    rows = {
        r[0]: r
        for r in q(
            store,
            """
        SELECT e.name, e.type, ST_GeometryType(e.geom), ST_SRID(e.geom), e.geom_quality, ST_IsValid(e.geom),
               ST_Area(e.geom::geography) / 1e6, p.name, e.attrs
          FROM entity e LEFT JOIN entity p ON p.entity_id = e.parent_id""",
        )
    }
    name, kind, geom, srid, quality, valid, km2, parent, attrs = rows["Komen"]
    assert (kind, geom, srid, quality, valid) == ("municipality", "ST_MultiPolygon", 4326, "exact", True)
    assert 100 < km2 < 105 and parent == "Obalno-kraška"  # 102.6 km² in the register
    assert attrs["origin"] == "obcina:komen" and attrs["register"]["code"] == 49
    assert rows["Miren-Kostanjevica"][7] == "Goriška" and rows["Miren-Kostanjevica"][8]["origin"] == f"gurs_rpe:{MIREN}"
    assert (
        rows["Štanjel"][1] == "settlement"
        and rows["Štanjel"][7] == "Komen"
        and rows["Miren"][7] == "Miren-Kostanjevica"
    )
    assert (
        rows["Sezana (administrative unit)"][2] == "ST_MultiPolygon"
        and rows["Sezana (administrative unit)"][7] == "Slovenia"
    )
    assert rows["Obalno-kraška"][2] is None, "a region keeps the outline the registry gives it"
    # Komen lies where it lies: the church of Štanjel is in the settlement and in the municipality
    inside = q(
        store,
        "SELECT name FROM entity WHERE ST_Covers(geom, ST_SetSRID(ST_MakePoint(13.8456, 45.8236), 4326)) ORDER BY type",
    )
    assert [r[0] for r in inside] == ["Sezana (administrative unit)", "Komen", "Štanjel"]


def test_a_second_run_and_a_sync_of_the_registry_change_nothing(store, data):
    from soca_fm.registry import entities
    from soca_fm.registry.normalise import Place

    put_layers(data)
    with store.connect() as conn:
        units.run(conn, data)
    snapshot = (
        "SELECT entity_id, type, name, ST_AsEWKB(geom), geom_quality, parent_id, attrs::text FROM entity ORDER BY 1"
    )
    first = q(store, snapshot), q(store, "SELECT * FROM entity_xref ORDER BY 2, 3")
    with store.connect() as conn:
        again = units.run(conn, data)
        synced = entities.apply(conn, entities.clusters(PLACES(Place)))
    assert again == {"units": 8, "created": 0, "updated": 0, "xrefs": 0, "parents": 0, "missing": 0}
    assert (synced["created"], synced["updated"]) == (0, 0), "the registry's sync keeps attrs.register"
    assert (q(store, snapshot), q(store, "SELECT * FROM entity_xref ORDER BY 2, 3")) == first
    check = None
    with store.connect() as conn:
        check = units.check(conn)
    assert (
        check["municipalities"] == check["with_outline_and_code"] == 2
        and check["settlements_without_municipality"] == 0
    )
    assert abs(check["union_km2"] - check["sum_km2"]) < 0.5


def test_a_unit_that_left_the_register_is_counted_and_a_locked_entity_is_left(store, data):
    put_layers(data)
    with store.connect() as conn:
        units.run(conn, data)
        conn.execute(
            "UPDATE entity SET attrs = attrs || '{\"locked\": true}', geom = NULL WHERE name = 'Komen' AND type = 'municipality'"
        )
    fc = layer("settlements")
    fc["features"] = fc["features"][:1]
    units.path_of(data, "settlements").write_bytes(gzip.compress(json.dumps(fc).encode("utf-8")))
    with store.connect() as conn:
        res = units.run(conn, data)
    assert res["missing"] == 2 and res["updated"] == 0
    assert q(store, "SELECT count(*) FROM entity WHERE type = 'settlement'") == [(3,)]
    assert q(store, "SELECT geom IS NULL FROM entity WHERE name = 'Komen' AND type = 'municipality'") == [(True,)]


def test_an_intervention_finds_its_municipality(store, data):
    """Events name the municipality as their provider does; the entity is looked up when they are written."""
    put_layers(data, "municipalities")
    seen = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    rows = pd.DataFrame({
        "type": "intervention_fire", "ext_id": ["a", "b", "c", "d"],
        "t_start": pd.Timestamp("2026-07-04 13:00", tz="UTC"),
        "entity_key": ["gurs_obcina_mid:11027768", "obcina:komen", "gurs_obcina_mid:99999999", None],
    })  # fmt: skip
    with store.connect() as conn:
        event_store.sync_types(conn)
        event_store.upsert(conn, "sos112", event_store.Parsed(rows), seen)  # before the register is in
        assert conn.execute("SELECT count(entity_id) FROM event WHERE ext_id <> 'b'").fetchone() == (0,)
        units.run(conn, data, ["municipalities"])
        assert event_store.upsert(conn, "sos112", event_store.Parsed(rows), seen).rows == 0, (
            "the same reading changes nothing"
        )
        w = event_store.upsert(conn, "sos112", event_store.Parsed(rows), seen, again=True)
        assert (w.new, w.changed) == (0, 1)
    got = dict(q(store, "SELECT e.ext_id, n.name FROM event e LEFT JOIN entity n USING (entity_id)"))
    assert got == {"a": "Komen", "b": "Komen", "c": None, "d": None}


def test_the_importers_of_112_name_the_municipality(tmp_path):
    year = {"statusCode": 200, "value": [{
        "leto": 2026, "nastanekCas": "2026-07-04T15:00:00", "dogodekSkupinaId": 40000, "dogodekSkupinaNaziv": "X",
        "dogodekPodskupinaId": 40300, "dogodekPodskupinaNaziv": "Y", "dogodekId": 40305, "dogodekNaziv": "z",
        "coezrId": 10013, "coezrNaziv": "POSTOJNA", "obcinaMID": 11027768, "obcinaNaziv": "Komen", "ezrNaziv": "PGD",
        "steviloLokacij": 1, "steviloPosredovanj": 1, "lokacijaAktiviranjeEZRSodelujociSestevek": 2,
        "lokacijaAktiviranjeEZRMrtviSestevek": 0, "lokacijaAktiviranjeEZRPoskodovaniSestevek": 0,
        "lokacijaAktiviranjeEZRStroskiSestevek": 0.0}]}  # fmt: skip
    p = tmp_path / "interventions_2026.json.gz"
    p.write_bytes(gzip.compress(json.dumps(year).encode("utf-8")))
    assert list(interventions.parse_archive(p).rows["entity_key"]) == ["gurs_obcina_mid:11027768"]
    live = tmp_path / "live_events.parquet"
    pd.DataFrame({
        "start": [pd.Timestamp("2026-12-19 10:00", tz="UTC")] * 2, "reported": [pd.Timestamp("2026-12-19 10:05", tz="UTC")] * 2,
        "type": ["pozar", "pozar"], "event": ["Požar v naravi", "Požar"], "municipality": ["Šmarje pri Jelšah", None],
        "lat": [46.2, None], "lon": [15.5, None],
    }).to_parquet(live)  # fmt: skip
    keys = list(interventions.parse_live(live).rows["entity_key"])
    assert keys[0] == "obcina:smarje_pri_jelsah" and pd.isna(keys[1])
