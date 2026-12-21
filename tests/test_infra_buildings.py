"""Plan 12, B5 and step 12: buildings (connector ``gurs_kn``, importer ``soca_fm.infra.buildings``) and what the
hazard zones hold of them (``soca_fm.infra.exposure``)."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from soca_fm.infra import buildings, exposure
from soca_fm.ingest import gurs_kn
from soca_fm.registry import entities
from soca_fm.store.queries import exposure as queries

LON, LAT = 14.5, 46.05
DATE = "20261219"
MEMBERS = {
    "stavbe": f"KN_SLO_STAVBE_SLO_stavbe_{DATE}.zip",
    "parts": f"KN_SLO_STAVBE_SLO_deli_stavb_{DATE}.csv",
    "owners": f"KN_SLO_STAVBE_SLO_imetniki_lastnistva_{DATE}.csv",
    "persons": f"KN_SLO_STAVBE_SLO_osebe_dst_{DATE}.csv",
}
# (id, metres east, metres north, floors, dwellings, year, footprint)
HOUSES = [
    (1, 0, 0, "2.000", "1.000", "1990.0", "100.0"),
    (2, 50, 0, "5.000", "9.000", "1975.0", "****"),
    (3, 100, 0, "1.000", "0.000", "****", "800.0"),
    (4, 0, 60, "0.000", "0.000", "****", "30.0"),
    (5, 5000, 0, "1.000", "0.000", "2001.0", "50.0"),
]
PARTS = [
    (1, 1, 100.0), (1, 33, 150.0),  # a house with a cellar larger than it: residential
    (2, 2, 200.0), (2, 2, 100.0), (2, 10, 80.0),  # flats and a shop
    (3, 43, 900.0),  # a school
    (4, 15, 30.0),  # nothing but a garage
]  # fmt: skip


def shapefile(origin) -> bytes:
    x0, y0 = origin
    fields = [("EID_STAVBA", 20), ("STEVILO_ET", 8), ("STEVILO_ST", 8), ("LETO_IZGRA", 8), ("BRUTO_TLOR", 8)]
    shp = struct.pack(">i", 9994) + bytes(96)
    dbf = struct.pack(
        "<BBBBIHH", 3, 126, 12, 19, len(HOUSES), 33 + 32 * len(fields), 1 + sum(w for _, w in fields)
    ) + bytes(20)
    for name, width in fields:
        dbf += name.encode().ljust(11, b"\0") + b"C" + bytes(4) + bytes([width]) + bytes(15)
    dbf += b"\r"
    for n, (i, dx, dy, *rest) in enumerate(HOUSES, 1):
        body = struct.pack("<i2d", 1, x0 + dx, y0 + dy)
        shp += struct.pack(">ii", n, len(body) // 2) + body
        dbf += b" " + b"".join(str(v).encode().ljust(w) for v, (_, w) in zip([i, *rest], fields, strict=True))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("KN_SLO_STAVBE_SLO_STAVBE_tocka.shp", shp)
        z.writestr("KN_SLO_STAVBE_SLO_STAVBE_tocka.dbf", dbf)
    return out.getvalue()


def published(origin=(460000.0, 100000.0), names=buildings.NAMES) -> bytes:
    """The archive as GURS publishes it, owners included."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(MEMBERS["stavbe"], shapefile(origin))
        rows = "".join(f"{i},{code},{area}\n" for i, code, area in PARTS)
        z.writestr(MEMBERS["parts"], "\ufeffEID_STAVBA,VRSTA_DEJANSKE_RABE_DEL_ST_ID,POVRSINA\n" + rows)
        z.writestr(MEMBERS["owners"], "IME,PRIIMEK\nJana,Novak\n")
        z.writestr(MEMBERS["persons"], "IME,PRIIMEK\nJana,Novak\n")
        z.writestr(buildings.CODES, "\ufeffid,nazivSl\n" + "".join(f'{i},"{n}"\n' for i, n in names.items()))
    return out.getvalue()


@pytest.fixture
def town(db, tmp_path):
    """A municipality around the houses, a census cell with 90 residents, a flood zone over house 2."""
    entities.sync_types(db)
    origin = db.execute(
        "SELECT ST_X(g), ST_Y(g) FROM (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 3794) g) q",
        [LON, LAT],
    ).fetchone()
    e, n = db.execute(
        "SELECT floor(ST_X(g) / 1000)::int, floor(ST_Y(g) / 1000)::int "
        "FROM (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 3035) g) q",
        [LON, LAT],  # fmt: skip
    ).fetchone()
    db.execute(
        "INSERT INTO pop_grid (cell_id, year, total, source, geom) VALUES (%s, 2021, 90, 'census_grid', "
        "ST_Transform(ST_MakeEnvelope(%s, %s, %s, %s, 3035), 4326))",
        [f"CRS3035RES1000mN{n}000E{e}000", e * 1000, n * 1000, e * 1000 + 1000, n * 1000 + 1000],
    )
    mid = db.execute(
        "INSERT INTO entity (type, name, geom, access_class) VALUES ('municipality', 'Dol', "
        "ST_Buffer(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 0.02), 'public') RETURNING entity_id",
        [LON, LAT],  # fmt: skip
    ).fetchone()[0]
    box = "ST_Multi(ST_Transform(ST_MakeEnvelope(%s, %s, %s, %s, 3794), 4326))"
    db.execute(
        f"INSERT INTO hazard_zone (hazard, scenario, zone_id, source, attrs, geom) "
        f"VALUES ('flood', 'Q100', 'a', 'drsv_hidro', '{{}}', {box}), ('flood', 'Q100', 'b', 'drsv_hidro', '{{}}', {box})",
        [*(origin[0] + 40, origin[1] - 10, origin[0] + 60, origin[1] + 10)] * 2,  # two zones, one upon the other
    )
    path = tmp_path / "raw" / "gurs_kn" / "files" / f"buildings_{DATE}.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(gurs_kn.without_owners(io.BytesIO(published(origin))))
    return db, tmp_path, mid


def test_owners_and_persons_are_not_kept():
    kept = gurs_kn.without_owners(io.BytesIO(published()))
    with zipfile.ZipFile(io.BytesIO(kept)) as z:
        assert set(z.namelist()) == {MEMBERS["stavbe"], MEMBERS["parts"], buildings.CODES}
        assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in z.infolist())
        assert b"Novak" not in b"".join(z.read(n) for n in z.namelist())
    other = io.BytesIO()
    with zipfile.ZipFile(other, "w") as z:
        z.writestr(MEMBERS["owners"], "x")
    with pytest.raises(RuntimeError, match="archive has changed"):
        gurs_kn.without_owners(other)


def test_no_code_of_use_is_in_two_groups():
    codes = [c for table in (buildings.GROUPS, buildings.ACCESSORY) for v in table.values() for c in v]
    assert sorted(codes) == list(range(1, 61))


def test_buildings_get_their_use_place_and_residents(town):
    db, tmp, mid = town
    done = buildings.run(db, tmp)
    assert (done["buildings"], done["parts"], done["people"], done["unplaced"]) == (5, 7, 90, 0)
    rows = {r[0]: r[1:] for r in db.execute(
        "SELECT building_id, use, uses, residential_m2, floors, dwellings, built, footprint_m2, municipality_id, round(people::numeric, 1)::float8 "
        "FROM building")}  # fmt: skip
    assert rows[1] == ("residential", [1, 33], 100, 2, 1, 1990, 100, mid, 22.5)
    assert rows[2] == ("residential", [2, 10], 300, 5, 9, 1975, None, mid, 67.5)
    assert rows[3][0] == "education" and rows[3][8] == 0 and rows[3][5] is None
    assert rows[4][0] == "garage"
    assert rows[5][0] == "unknown" and rows[5][7] is None  # no parts, outside the municipality
    assert buildings.run(db, tmp)["skipped"] is True
    assert buildings.run(db, tmp, again=True)["people"] == 90
    assert buildings.check(db)["uses"]["residential"] == 2


def test_a_changed_code_list_stops_the_import(town):
    db, tmp, _mid = town
    changed = published(names={**buildings.NAMES, 43: "gostilna"})
    (tmp / "raw" / "gurs_kn" / "files" / "buildings_20270101.zip").write_bytes(
        gurs_kn.without_owners(io.BytesIO(changed))
    )
    with pytest.raises(ValueError, match="code list of uses has changed"):
        buildings.run(db, tmp)


class Anybody:
    def clause(self, class_column, source_column=None):
        return f"{class_column} = 'public'"

    def has_scope(self, scope):
        return False


def test_exposure_counts_each_building_once_beside_the_total(town):
    db, tmp, mid = town
    buildings.run(db, tmp)
    db.execute(
        "INSERT INTO entity (type, name, geom, access_class) SELECT 'hospital', n, geom, c FROM building, "
        "(VALUES ('Bolnišnica', 'public'), ('Tajna', 'internal')) v(n, c) WHERE building_id = 2"
    )
    assert exposure.refresh(db) == {"flood Q100": {"buildings": 1, "people": 68, "critical": 1}}
    exposure.refresh(db)  # again: replaced, not added
    rows = {
        r["category"]: r for r in queries.exposure(db, Anybody(), hazard="flood", scenario="Q100", municipality=mid)
    }
    assert (rows["residential"]["n"], rows["residential"]["n_all"]) == (1, 2)
    assert (rows["residential"]["people"], rows["residential"]["people_all"]) == (68, 90)
    assert (rows["education"]["n"], rows["education"]["n_all"]) == (0, 1)
    assert (rows["hospital"]["subject"], rows["hospital"]["n"], rows["hospital"]["people"]) == ("entity", 1, None)
    by = queries.exposure(db, Anybody(), hazard="flood", scenario="Q100", by="municipality")
    assert [(r["municipality"], r["n"], r["n_all"], r["people"]) for r in by] == [("Dol", 1, 4, 68)]


def test_single_buildings_are_for_who_sees_everything_and_say_the_worst(town):
    from soca_fm.auth import Access
    from soca_fm.infra import landslides, wildfire

    for hazard, scenarios in (("landslide", landslides.SCENARIOS), ("wildfire", wildfire.SCENARIOS)):
        assert queries.GRADES[hazard] == {s: g for s, g in scenarios.items() if s != "valid"}
    db, tmp, mid = town
    buildings.run(db, tmp)
    # house 2 also in the smaller flood; houses 1 and 3 on landslide grades 5 and 4
    db.execute(
        "INSERT INTO hazard_zone (hazard, scenario, zone_id, source, attrs, geom) SELECT hazard, 'Q10', zone_id, source, attrs, geom "
        "FROM hazard_zone WHERE zone_id = 'a'"
    )
    db.execute(
        "INSERT INTO hazard_at (hazard, subject, ref_id, grade) VALUES ('landslide', 'building', 1, 5), ('landslide', 'building', 3, 4)"
    )
    with pytest.raises(PermissionError):
        queries.buildings(db, Access.anonymous(), hazard="flood", scenario="Q100", municipality=mid)
    admin = Access(user_id=1, role="admin", via="session", everything=True)

    def ask(**kw):
        rows, total = queries.buildings(db, admin, municipality=mid, **kw)
        return [(r["building_id"], r["worst"]) for r in rows], total

    assert ask(hazard="flood", scenario="Q100") == ([(2, "Q10")], 1)  # once, though in three zones
    assert ask(hazard="landslide", scenario="high") == ([(1, "very_high"), (3, "high")], 2)
    assert ask(hazard="landslide", scenario="high", limit=1) == ([(1, "very_high")], 2)
    assert ask(hazard="landslide", scenario="very_high") == ([(1, "very_high")], 1)
    assert ask(hazard="landslide", scenario="high", use="education") == ([(3, "high")], 1)
    assert "people" not in queries.buildings(db, admin, municipality=mid, hazard="flood", scenario="Q100")[0][0]
    assert queries.buildings(db, admin, hazard="flood", scenario="Q100", municipality=mid + 999) is None
