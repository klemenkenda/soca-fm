"""Plan 12, part E: the landslide map (``soca_fm.infra.landslides``) and the GeoTIFF it comes as."""

from __future__ import annotations

import io
import struct
import zipfile

import numpy as np
import pytest

from soca_fm.infra import exposure, landslides
from soca_fm.infra.geotiff import Raster, lzw
from soca_fm.registry import entities

X0, Y0 = 460000.0, 100000.0  # the raster's upper left corner
SIDE = 16  # cells of a tile


def packed(data: bytes) -> bytes:
    """LZW as TIFF writes it."""
    acc = bits = 0
    out = bytearray()

    def put(code, width):
        nonlocal acc, bits
        acc, bits = (acc << width) | code, bits + width
        while bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 255)

    table, width = {bytes([i]): i for i in range(256)}, 9
    n = 258
    put(256, 9)
    word = b""
    for b in data:
        longer = word + bytes([b])
        if longer in table:
            word = longer
            continue
        put(table[word], width)
        table[longer] = n
        n += 1
        width = 9 if n < 512 else 10 if n < 1024 else 11 if n < 2048 else 12
        if n >= 4094:
            put(256, width)
            table, width, n = {bytes([i]): i for i in range(256)}, 9, 258
        word = bytes([b])
    put(table[word], width)
    n += 1
    put(257, 9 if n < 512 else 10 if n < 1024 else 11 if n < 2048 else 12)
    put(0, 7)
    return bytes(out)


def tiff(cells: np.ndarray, compression=5) -> bytes:
    rows, cols = cells.shape
    tiles = [
        packed(cells[r : r + SIDE, c : c + SIDE].tobytes()) for r in range(0, rows, SIDE) for c in range(0, cols, SIDE)
    ]
    tags = [
        (256, 3, (cols,)), (257, 3, (rows,)), (258, 3, (8,)), (259, 3, (compression,)), (277, 3, (1,)),
        (322, 3, (SIDE,)), (323, 3, (SIDE,)), (324, 4, ()), (325, 4, tuple(map(len, tiles))),
        (33550, 12, (5.0, 5.0, 0.0)), (33922, 12, (0.0, 0.0, 0.0, X0, Y0, 0.0)), (42113, 2, b"255\0"),
    ]  # fmt: skip
    at = 8 + 2 + 12 * len(tags) + 4
    offsets, body = [], b""
    for t in tiles:
        offsets.append(at + len(body))
        body += t
    ifd, extra = struct.pack("<H", len(tags)), b""
    for tag, kind, values in tags:
        values = tuple(offsets) if tag == 324 else values
        raw = values if kind == 2 else struct.pack(f"<{len(values)}{ {3: 'H', 4: 'I', 12: 'd'}[kind] }", *values)
        if len(raw) <= 4:
            field = raw.ljust(4, b"\0")
        else:
            field = struct.pack("<I", at + len(body) + len(extra))
            extra += raw
        ifd += struct.pack("<HHI", tag, kind, len(values)) + field
    return b"II*\0" + struct.pack("<I", 8) + ifd + bytes(4) + body + extra


@pytest.fixture
def cells():
    c = np.full((2 * SIDE, 3 * SIDE), 255, np.uint8)
    c[:, :20] = 0
    c[4, 5], c[20, 18], c[21, 18], c[0, 19] = 5, 4, 3, 2
    return c


def test_what_lzw_packed_comes_out_again():
    rng = np.random.default_rng(1)
    for data in (
        b"\0" * 5000,
        rng.integers(0, 6, 40000, np.uint8).tobytes(),
        rng.integers(0, 256, 9000, np.uint8).tobytes(),
    ):
        assert lzw(packed(data)) == data


def test_the_value_under_a_point(cells):
    r = Raster(tiff(cells))
    x = X0 + 5 * np.array([5.5, 18.5, 18.5, 19.9, 40, -1, 5.5])
    y = Y0 - 5 * np.array([4.5, 20.5, 21.5, 0.1, 4, 4, 99])
    assert r.sample(x, y).tolist() == [5, 4, 3, 2, -1, -1, -1]
    assert r.sample(x[:0], y[:0]).tolist() == []


def test_another_kind_of_tiff_is_refused(cells):
    with pytest.raises(ValueError, match="tag 259"):
        Raster(tiff(cells, compression=7))
    with pytest.raises(ValueError, match="not a little-endian TIFF"):
        Raster(b"MM\0*")


@pytest.fixture
def slope(db, tmp_path, cells):
    entities.sync_types(db)
    path = tmp_path / "raw" / "drsv_hidro" / "files" / "landslide_20260216.zip"
    path.parent.mkdir(parents=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("x/Slovenija_SKUPNA.tif", tiff(cells))
    path.write_bytes(out.getvalue())
    at = "ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 3794), 4326)"
    mid = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'Breg', "
        "ST_Transform(ST_MakeEnvelope(%s, %s, %s, %s, 3794), 4326)) RETURNING entity_id",
        [X0 - 50, Y0 - 500, X0 + 500, Y0 + 50],  # fmt: skip
    ).fetchone()[0]
    for i, (col, row, people) in enumerate([(5.5, 4.5, 3), (18.5, 20.5, 4), (2.5, 2.5, 5), (40, 4, 6)], 1):
        db.execute(
            f"INSERT INTO building (building_id, geom, use, uses, residential_m2, municipality_id, people) "
            f"VALUES (%s, {at}, 'residential', '{{1}}', 100, %s, %s)",
            [i, X0 + 5 * col, Y0 - 5 * row, mid, people],  # fmt: skip
        )
    db.execute(  # a bridge from grade 0 over grade 5 to grade 0; its ends say nothing of it
        "INSERT INTO entity (type, name, geom) VALUES ('bridge', 'Most', "
        "ST_Transform(ST_SetSRID(ST_MakeLine(ST_MakePoint(%s, %s), ST_MakePoint(%s, %s)), 3794), 4326))",
        [X0 + 2.5, Y0 - 22.5, X0 + 52.5, Y0 - 22.5],
    )
    return db, tmp_path, mid


def test_buildings_and_entities_get_the_grade_of_the_map(slope):
    db, tmp, mid = slope
    done = landslides.run(db, tmp)
    assert done["building"] == {"0": 1, "4": 1, "5": 1}  # the fourth lies where there is no map
    assert done["entity"] == {"5": 1}
    assert landslides.run(db, tmp)["building"] == done["building"]
    got = exposure.refresh(db)
    assert got["landslide very_high"] == {"buildings": 1, "people": 3, "critical": 1}
    assert got["landslide high"] == {"buildings": 2, "people": 7, "critical": 1}
    assert got["landslide valid"] == {"buildings": 3, "people": 12, "critical": 1}
    n_all = db.execute(
        "SELECT n_all FROM exposure_static WHERE scenario = 'high' AND subject = 'building' AND municipality_id = %s",
        [mid],
    ).fetchone()
    assert n_all == (4,)
    assert landslides.check(db)["building"]["5"] == 1


def test_without_the_map_landslides_have_no_scenario(slope):
    db, _tmp, _mid = slope
    assert exposure.refresh(db) == {}


def test_a_new_grade_stops_the_import(slope, cells):
    db, tmp, _mid = slope
    cells[2, 2] = 9
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("m.tif", tiff(cells))
    (tmp / "raw" / "drsv_hidro" / "files" / "landslide_20270101.zip").write_bytes(out.getvalue())
    with pytest.raises(ValueError, match="scale has changed"):
        landslides.run(db, tmp)
