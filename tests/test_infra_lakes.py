"""Plan 12, B8: the lakes of the state water cadastre (``soca_fm.infra.lakes``)."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from soca_fm.infra import lakes, reservoirs
from soca_fm.registry import entities

X0, Y0 = 430000.0, 135000.0
NONE = "0000 (zemljepisno ime v viru ni določeno)"
# code, kind (VRSTA), type of standing water (TIPSV), name, x, y, width, height
AREAS = [
    ("PV_2", "4", "1", "Dolgo jezero", 0, 0, 1000, 500),
    ("PV_1", "4", "1", "Dolgo jezero", 1100, 0, 20, 20),  # a sliver of the shore
    ("PV_3", "4", "1", "Dolgo jezero", 9000, 0, 100, 100),  # another lake of that name
    ("PV_4", "4", "1", "Gorsko jezero", 0, 5000, 50, 40),  # small, but it has a name
    ("PV_5", "4", "1", NONE, 0, 7000, 50, 40),  # a pond
    ("PV_6", "4", "2", NONE, 0, 9000, 300, 50),
    ("PV_7", "4", "7", "Ribnik", 5000, 5000, 200, 100),
    ("PV_8", "4", "1", "Ribnik", 5250, 5000, 200, 100),  # the next pond, 50 m on: "Ribnik" is no name
    ("PV_12", "4", "1", "Bajer", 8000, 5000, 50, 40),  # small, and no name either
    ("PV_9", "4", "9", NONE, 0, 12000, 300, 300),  # an industrial basin
    ("PV_10", "3", "9999", "Zadrževalnik", 0, 15000, 300, 300),
    ("PV_11", "1", "9999", "Sava", 0, 18000, 500, 100),
]


def write(root, rows):
    names, width = ["HOBMPV_ID", "VRSTA_ID", "TIPSV_ID", "IME"], 60
    shp = struct.pack(">i", 9994) + bytes(96)
    dbf = struct.pack("<BBBBIHH", 3, 126, 1, 1, len(rows), 33 + 32 * len(names), 1 + width * len(names)) + bytes(20)
    dbf += b"".join(n.encode().ljust(11, b"\0") + b"C" + bytes(4) + bytes([width]) + bytes(15) for n in names) + b"\r"
    for n, (*attrs, x, y, w, h) in enumerate(rows, 1):
        x, y = X0 + x, Y0 + y
        ring = [(x, y), (x, y + h), (x + w, y + h), (x + w, y), (x, y)]
        body = struct.pack("<i4d2ii", 5, x, y, x + w, y + h, 1, 5, 0) + b"".join(struct.pack("<2d", *p) for p in ring)
        shp += struct.pack(">ii", n, len(body) // 2) + body
        dbf += b" " + b"".join(v.encode().ljust(width) for v in attrs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("HIDRO5_OBM_PV.shp", shp)
        z.writestr("HIDRO5_OBM_PV.dbf", dbf)
    folder = root / "raw" / "drsv_hidro" / "files"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "areas_20261214.zip").write_bytes(out.getvalue())


@pytest.fixture
def files(tmp_path):
    write(tmp_path, AREAS)
    return tmp_path


def gauge(db, name, water, x, y, quality):
    return db.execute(
        """INSERT INTO entity (type, name, geom, geom_quality, attrs)
           VALUES ('monitoring_station', %s, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 3794), 4326), %s,
                   jsonb_build_object('kind', 'hydro', 'water_body', %s::text)) RETURNING entity_id""",
        [name, X0 + x, Y0 + y, quality, water],
    ).fetchone()[0]


def test_lakes_with_their_slivers_and_without_ponds(db, files):
    entities.sync_types(db)
    assert lakes.run(db, files) == {"lakes": 6, "created": 6, "updated": 0, "missing": 0, "gauges": 0}
    got = {
        code: (name, reg["kind"], reg["area_m2"])
        for code, name, reg in db.execute(
            "SELECT code, name, attrs->'register' FROM entity JOIN entity_xref USING (entity_id) WHERE scheme = 'drsv_lake'"
        )
    }
    assert got == {
        "PV_1": ("Dolgo jezero", "lake", 500400),
        "PV_3": ("Dolgo jezero", "lake", 10000),
        "PV_4": ("Gorsko jezero", "lake", 2000),
        "PV_6": ("Unnamed oxbow", "oxbow", 15000),
        "PV_7": ("Ribnik", "pit", 20000),
        "PV_8": ("Ribnik", "lake", 20000),
    }
    shapes = db.execute("SELECT DISTINCT type, GeometryType(geom), ST_SRID(geom) FROM entity").fetchall()
    assert shapes == [("water_body", "MULTIPOLYGON", 4326)]
    assert lakes.check(db)["lake"] == {"n": 4, "named": 4, "km2": 0.5}


def test_a_second_run_changes_nothing_and_a_changed_file_is_followed(db, files):
    entities.sync_types(db)
    lakes.run(db, files)
    assert lakes.run(db, files) == {"lakes": 6, "created": 0, "updated": 0, "missing": 0, "gauges": 0}
    write(files, [(c, *r[:2], "Novo jezero" if c == "PV_4" else r[2], *r[3:]) for c, *r in AREAS if c != "PV_6"])
    assert lakes.run(db, files) == {"lakes": 5, "created": 0, "updated": 1, "missing": 1, "gauges": 0}


def test_a_gauge_measures_the_lake_whose_name_it_gives(db, files):
    entities.sync_types(db)
    near = gauge(db, "Obala", "Dolgo jezero", -100, 100, "exact")
    village = gauge(db, "Vas", "DOLGO JEZERO", 500, -1500, "settlement")
    gauge(db, "Daleč", "Dolgo jezero", -1000, 100, "exact")
    gauge(db, "Iztok", "Jezernica", 500, 510, "exact")
    assert lakes.run(db, files)["gauges"] == 2
    rel = "SELECT src_id, name, relation.attrs FROM relation JOIN entity ON entity_id = dst_id WHERE type_is ORDER BY src_id"
    rel = rel.replace("type_is", "relation.type = 'measures' AND source = 'derived:lakes'")
    got = db.execute(rel).fetchall()
    assert [(g, n) for g, n, _ in got] == [(near, "Dolgo jezero"), (village, "Dolgo jezero")]
    assert abs(got[0][2]["distance_m"] - 100) <= 1 and "position" not in got[0][2]
    assert got[1][2]["position"] == "settlement"
    db.execute('UPDATE entity SET attrs = attrs || \'{"water_body": "Sava"}\' WHERE entity_id = %s', [near])
    assert lakes.run(db, files)["gauges"] == 1 and len(db.execute(rel).fetchall()) == 1


def test_the_same_file_gives_lakes_and_reservoirs_apart(files):
    path = lakes.newest(files, "areas")
    assert not {r[1] for r in lakes.read(path)} & {"PV_9", "PV_10", "PV_11"}
    assert reservoirs.LAYERS["areas"][3] == {"3": "reservoir"} and lakes.STANDING != "3"


def test_without_the_file_it_says_what_to_run(db, tmp_path):
    with pytest.raises(FileNotFoundError, match="--layers areas"):
        lakes.run(db, tmp_path)
