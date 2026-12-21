"""Plan 12 step 15: grid outages belong to the plant or line of their EIC code (``soca_fm.infra.eic``)."""

from __future__ import annotations

import pytest

from soca_fm.events import links, outages
from soca_fm.events import store as event_store
from soca_fm.infra import eic
from soca_fm.registry import entities, sources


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
