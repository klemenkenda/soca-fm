"""Plan 12, B8: reservoirs and earth dams of the state water cadastre (``soca_fm.infra.reservoirs``)."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from soca_fm.infra import reservoirs
from soca_fm.registry import entities

X0, Y0 = 520000.0, 130000.0
NONE = "0000 (zemljepisno ime v viru ni določeno)"
# code, kind, name, watercourse, x, y, width, height
AREAS = [
    ("PV_2", "3", "Veliko jezero", "1-7", 0, 0, 200, 100),
    ("PV_1", "3", NONE, "1-7", 210, 0, 100, 100),  # beyond a bridge of 10 m
    ("PV_3", "3", "Drava", "3", 0, 5000, 300, 100),
    ("PV_4", "3", "Drava", "3", 340, 5000, 300, 100),  # below the next dam, 40 m on
    ("PV_5", "3", "Mlaka", "1-9", 0, 9000, 20, 20),  # a pond
    ("PV_6", "1", "Sava", "1", 0, 12000, 500, 100),  # running water
]
OBJECTS = [
    ("OBJ_1", "6", NONE, "9999", 0, -20, 200, 15),
    ("OBJ_2", "6", NONE, "9999", 9000, 9000, 50, 10),
    ("OBJ_3", "5", "Zadrževalnik Suhi", "9999", 7000, 0, 100, 60),
    ("OBJ_4", "1", NONE, "9999", 7000, 500, 100, 60),  # a weir
]


def write(folder, layer, rows):
    stem, code, kind, _wanted = reservoirs.LAYERS[layer]
    names, width = [code, kind, "IME", "VODE_ID"], 60
    shp = struct.pack(">i", 9994) + bytes(96)
    dbf = struct.pack("<BBBBIHH", 3, 126, 1, 1, len(rows), 33 + 32 * len(names), 1 + width * len(names)) + bytes(20)
    dbf += b"".join(n.encode().ljust(11, b"\0") + b"C" + bytes(4) + bytes([width]) + bytes(15) for n in names) + b"\r"
    for n, (c, k, name, water, x, y, w, h) in enumerate(rows, 1):
        x, y = X0 + x, Y0 + y
        ring = [(x, y), (x, y + h), (x + w, y + h), (x + w, y), (x, y)]
        body = struct.pack("<i4d2ii", 5, x, y, x + w, y + h, 1, 5, 0) + b"".join(struct.pack("<2d", *p) for p in ring)
        shp += struct.pack(">ii", n, len(body) // 2) + body
        dbf += b" " + b"".join(v.encode().ljust(width) for v in (c, k, name, water))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(f"{stem}.shp", shp)
        z.writestr(f"{stem}.dbf", dbf)
    (folder / f"{layer}_20261214.zip").write_bytes(out.getvalue())


@pytest.fixture
def files(tmp_path):
    folder = tmp_path / "raw" / "drsv_hidro" / "files"
    folder.mkdir(parents=True)
    write(folder, "areas", AREAS)
    write(folder, "area_objects", OBJECTS)
    return tmp_path


def test_pieces_are_joined_and_dams_know_their_reservoir(db, files):
    entities.sync_types(db)
    assert reservoirs.run(db, files) == {"dam": 2, "reservoir": 4, "created": 6, "updated": 0, "missing": 0}
    got = {
        code: (name, type_, reg)
        for code, name, type_, reg in db.execute(
            "SELECT code, name, type, attrs->'register' FROM entity JOIN entity_xref USING (entity_id) WHERE scheme = 'drsv_hidro5'"
        )
    }
    assert sorted(got) == ["OBJ_1", "OBJ_2", "OBJ_3", "PV_1", "PV_3", "PV_4"]
    assert got["PV_1"][0] == "Veliko jezero" and got["PV_1"][2]["area_m2"] == 30000  # both pieces, without the bridge
    assert got["OBJ_1"][:2] == ("Dam of Veliko jezero", "dam") and got["OBJ_1"][2]["reservoir"] == "PV_1"
    assert got["OBJ_2"][0] == "Earth dam" and "reservoir" not in got["OBJ_2"][2]
    assert got["OBJ_3"][:2] == ("Zadrževalnik Suhi", "reservoir") and got["OBJ_3"][2]["dry"] is True
    kinds = db.execute(
        "SELECT DISTINCT type, GeometryType(geom) FROM entity WHERE type IN ('dam', 'reservoir') ORDER BY 1"
    ).fetchall()
    assert kinds == [("dam", "POINT"), ("reservoir", "MULTIPOLYGON")]
    assert reservoirs.check(db)["dam"] == {"n": 2, "at_reservoir": 1}


def test_a_second_run_changes_nothing_and_a_renamed_one_is_updated(db, files):
    entities.sync_types(db)
    reservoirs.run(db, files)
    again = reservoirs.run(db, files)
    assert (again["created"], again["updated"], again["missing"]) == (0, 0, 0)
    rows = [(c, k, "Novo jezero" if c == "PV_2" else n, *rest) for c, k, n, *rest in AREAS if c != "PV_4"]
    write(files / "raw" / "drsv_hidro" / "files", "areas", rows)
    later = reservoirs.run(db, files)
    assert (later["created"], later["updated"], later["missing"]) == (
        0,
        2,
        1,
    )  # the reservoir and its dam; PV_4 is gone


def test_both_layers_are_needed(db, files):
    next(files.rglob("area_objects_*")).unlink()
    with pytest.raises(FileNotFoundError, match="areas,area_objects"):
        reservoirs.run(db, files)
