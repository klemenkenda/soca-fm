"""Plan 12, B2: the hydrographic areas of DRSV in four levels (``soca_fm.infra.catchments``)."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from soca_fm.infra import catchments
from soca_fm.registry import entities

X0, Y0 = 460000.0, 100000.0
# level -> [(code, name, code above, x, y, side in m)]
AREAS = {
    1: [("1", "Porečje Save", None, 0, 0, 4000)],
    2: [("11", "Zgornja Sava", "1", 0, 0, 2000)],
    3: [("111", "Sava Dolinka", "11", 0, 0, 1000), ("111", "Sava Dolinka", "11", 1500, 0, 500)],  # cut by the border
    4: [("1111", "Pišenca", "111", 0, 0, 500)],
}


def write(folder, level, rows):
    r = catchments.ROMAN
    names = [f"HGO{r[level]}_ID", f"HGO{r[level]}_IME", "KOL_VRED"] + ([f"HGO{r[level - 1]}_ID"] if level > 1 else [])
    width = 30
    shp = struct.pack(">i", 9994) + bytes(96)
    dbf = struct.pack("<BBBBIHH", 3, 126, 1, 1, len(rows), 33 + 32 * len(names), 1 + width * len(names)) + bytes(20)
    dbf += b"".join(n.encode().ljust(11, b"\0") + b"C" + bytes(4) + bytes([width]) + bytes(15) for n in names) + b"\r"
    for n, (code, name, above, x, y, a) in enumerate(rows, 1):
        x, y = X0 + x, Y0 + y
        ring = [(x, y), (x, y + a), (x + a, y + a), (x + a, y), (x, y)]
        body = struct.pack("<i4d2ii", 5, x, y, x + a, y + a, 1, 5, 0) + b"".join(struct.pack("<2d", *p) for p in ring)
        shp += struct.pack(">ii", n, len(body) // 2) + body
        dbf += b" " + b"".join(str(v).encode().ljust(width) for v in (code, name, a * a / 1e6, above) if v is not None)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(f"DRSV_HGO_{r[level]}.shp", shp)
        z.writestr(f"DRSV_HGO_{r[level]}.dbf", dbf)
    (folder / f"catchments_{level}_20180130.zip").write_bytes(out.getvalue())


@pytest.fixture
def files(tmp_path):
    folder = tmp_path / "raw" / "drsv_hidro" / "files"
    folder.mkdir(parents=True)
    for level, rows in AREAS.items():
        write(folder, level, rows)
    return tmp_path


def test_each_area_hangs_on_the_one_above_it(db, files):
    entities.sync_types(db)
    assert catchments.run(db, files) == {"catchments": 4, "created": 4, "updated": 0, "missing": 0}
    chain = db.execute(
        """WITH RECURSIVE up AS (SELECT entity_id, parent_id, name, 0 AS n FROM entity WHERE name = 'Pišenca'
             UNION ALL SELECT e.entity_id, e.parent_id, e.name, n + 1 FROM entity e JOIN up ON up.parent_id = e.entity_id)
           SELECT name FROM up ORDER BY n"""
    ).fetchall()
    assert [c for (c,) in chain] == ["Pišenca", "Sava Dolinka", "Zgornja Sava", "Porečje Save"]
    got = catchments.check(db)
    assert got["1"]["without_parent"] == 1 and got["1"]["km2"] == 16
    parts = db.execute(
        "SELECT ST_NumGeometries(geom), attrs->'register'->>'area_km2' FROM entity WHERE name = 'Sava Dolinka'"
    ).fetchall()
    assert parts == [(2, "1.25")]
    assert catchments.run(db, files) == {"catchments": 4, "created": 0, "updated": 0, "missing": 0}


def test_all_four_levels_are_needed(db, files):
    next(files.rglob("catchments_3_*")).unlink()
    with pytest.raises(FileNotFoundError, match="catchments_1,catchments_2"):
        catchments.run(db, files)
