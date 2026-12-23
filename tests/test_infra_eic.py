"""Plan 12 step 15: grid outages belong to the plant or line of their EIC code (``soca_fm.infra.eic``)."""

from __future__ import annotations

import pytest

from soca_fm.events import links, outages
from soca_fm.events import store as event_store
from soca_fm.infra import eic
from soca_fm.registry import entities, normalise, series, sources


def test_the_table_is_whole():
    codes = outages.codes()
    assert len(codes) > 40 and all(len(c) == 16 for c in codes)
    order = list(codes)
    for code, r in codes.items():
        assert r["kind"] in ("plant", "known", "unit", "line") and r["name"]
        if r["kind"] == "unit":
            assert order.index(r["target"]) < order.index(code)


@pytest.fixture
def grid(db):
    entities.sync_types(db)
    event_store.sync_types(db)
    db.execute("INSERT INTO entity (type, name) VALUES ('municipality', 'Šoštanj')")
    db.execute(
        "INSERT INTO entity (type, name, attrs) VALUES ('power_plant', 'NEK', '{\"origin\": \"plants_live:nek\"}')"
    )
    for kv in (400, 220):  # one name, two voltages
        db.execute(
            "INSERT INTO entity (type, name, attrs) VALUES ('power_line', 'Šoštanj-Podlog', jsonb_build_object('register', jsonb_build_object('voltage_kv', %s::int)))",
            [kv],
        )
    return db


def test_outages_find_their_plant_and_line(grid):
    db = grid
    source = sources.ensure(db, "entsoe")
    for n, code in enumerate(("28W-G-000000121Y", "28W-G-000000041W", "28T-0000000215-K", "14T-220-0-002213")):
        db.execute(
            "INSERT INTO event (source_id, ext_id, type, t_start, attrs) VALUES (%s, %s, 'grid_outage_forced', now(), jsonb_build_object('eic', %s::text))",
            [source, str(n), code],
        )
    done = eic.run(db)
    assert done["plants_created"] == 4 and "10T-AT-SI-00001T" in done["missing"]
    assert eic.run(db)["plants_created"] == 0
    assert links.backfill(db)["outage"] == 3
    assert links.backfill(db)["outage"] == 0
    got = db.execute(
        "SELECT e.name, e.attrs->'register'->>'voltage_kv' FROM event v LEFT JOIN entity e USING (entity_id) ORDER BY v.ext_id"
    ).fetchall()
    assert got == [("TE Šoštanj", None), ("NEK", None), ("Šoštanj-Podlog", "400"), (None, None)]
    plant = db.execute(
        "SELECT p.name, e.geom FROM entity e JOIN entity p ON p.entity_id = e.parent_id WHERE e.name = 'TE Šoštanj'"
    ).fetchone()
    assert plant == ("Šoštanj", None)
    assert eic.check(db) == {"outages_of_known_codes": 3, "linked": 3}


def test_the_series_of_a_unit_belong_to_its_plant_and_carry_its_name(grid):
    """D-175. A unit nobody names, and what is of the whole country, stay with the country."""
    db = grid
    country = db.execute(
        "INSERT INTO entity (type, name) VALUES ('country', 'Slovenia') RETURNING entity_id"
    ).fetchone()[0]
    db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'iso3166', 'SI')", [country])

    def record(dataset, tail, **more):
        return {"series_id": f"entsoe:si:{dataset}:{tail}", "dataset": dataset, "unit": "MW", "region": "SI", **more}

    normals = series.normalised(
        "entsoe",
        [
            record("gen_units", "28W-G-000000055L", unit_eic="28W-G-000000055L", unit_name="TE Šoštanj 5"),
            record("gen_units", "28W-G-000000041W", unit_eic="28W-G-000000041W", unit_name="NE Krško SLO"),
            record("gen_units", "28W-G-000000061Q", unit_eic="28W-G-000000061Q", unit_name=None),
            record(
                "outage_generation", "28W-G-000000121Y:forced", unit_eic="28W-G-000000121Y", unit_name="TE Šoštanj 6"
            ),
            record("generation", "lignite"),
            record("installed_capacity", "lignite"),
        ],
    )
    series.sync(db, "entsoe", normals)  # the codes are not known yet: all are the country's, as before
    assert {r[0] for r in db.execute("SELECT DISTINCT entity_id FROM series").fetchall()} == {country}
    eic.run(db)
    assert series.sync(db, "entsoe", normals) == 3 and series.sync(db, "entsoe", normals) == 0
    got = db.execute(
        "SELECT s.meta->>'name', e.name, q.code FROM series s JOIN entity e USING (entity_id) LEFT JOIN quantity q USING (quantity_id) ORDER BY s.key"
    ).fetchall()
    assert [r[:2] for r in got] == [
        ("Generation, NE Krško unit", "NEK"),
        ("Generation, TE Šoštanj 5", "TE Šoštanj"),
        ("Generation, 28W-G-000000061Q", "Slovenia"),
        ("Generation per type (lignite)", "Slovenia"),
        ("Installed capacity per type (lignite)", "Slovenia"),
        ("Unavailable capacity of TE Šoštanj 6 (forced)", "TE Šoštanj"),
    ]


def test_megawatts_of_entsoe_are_no_market_value():
    def quantity(dataset, variable, unit="MW"):
        key = f"entsoe:si:{dataset}:{variable}"
        n = normalise.normalise("entsoe", {"series_id": key, "dataset": dataset, "unit": unit, "region": "SI"})
        return n.quantity_code, n.unit, n.kind

    assert quantity("generation", "solar") == ("electric_generation", "MW", "measured")
    assert quantity("generation", "solar_consumption") == ("electric_load", "MW", "measured")
    assert quantity("installed_capacity", "solar") == ("installed_capacity", "MW", "measured")
    assert quantity("load_actual", "load_actual") == ("electric_load", "MW", "measured")
    assert quantity("wind_solar_forecast_da", "solar") == ("electric_generation", "MW", "forecast")
    assert quantity("afrr_price", "down", "EUR/MWh") == ("electricity_price", "EUR/MWh", "measured")
    assert quantity("imbalance_volume", "up", "MWh")[0] == "electricity_market_value"
