"""Plan 12, part E: the zones of DRSV's integral flood hazard map (connector ``drsv_hidro``, layers
``flood_*``; importer ``soca_fm.infra.hazards``), and which critical entities stand in them.

The map here is hand-made: a few polygons of a shapefile in D96/TM.

    Q100: a river zone 0..1000 x 0..200 with an island 400..600 x 50..150 (a hole), and inside
          the hole a sandbank 450..550 x 80..120 (an island in the hole: flooded again);
          a second zone whose two rings touch along x = 2000
"""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path

import pytest

from soca_fm.infra import hazards
from soca_fm.infra.shapefile import read_polygons
from soca_fm.registry import entities

X0, Y0 = 460000.0, 100000.0
FIELDS = ("Q100_ID", "VERZIJA", "DATP_ZAC", "KOL_VRED")


def box(x0, y0, x1, y1, clockwise=True):
    ring = [(x0, y0), (x0, y1), (x1, y1), (x1, y0), (x0, y0)]
    return ring if clockwise else ring[::-1]


RIVER = [box(0, 0, 1000, 200), box(400, 50, 600, 150, clockwise=False), box(450, 80, 550, 120)]
TOUCHING = [box(1500, 0, 2000, 100), box(2000, 0, 2500, 100)]
ZONES = [("IKPN_Q100_1", RIVER), ("IKPN_Q100_2", TOUCHING)]


def polygon_zip(zones=ZONES, stem: str = "IKPN_Q100", fields=FIELDS, width: int = 30) -> bytes:
    """The zones as a zip of ``<stem>.shp`` and ``<stem>.dbf`` (Polygon, text in UTF-8)."""
    records, rows = [], []
    for n, (code, rings) in enumerate(zones, 1):
        points = [(X0 + x, Y0 + y) for r in rings for x, y in r]
        starts, at = [], 0
        for r in rings:
            starts.append(at)
            at += len(r)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        body = struct.pack("<i4dii", 5, min(xs), min(ys), max(xs), max(ys), len(rings), len(points))
        body += struct.pack(f"<{len(rings)}i", *starts) + struct.pack(
            f"<{2 * len(points)}d", *[c for p in points for c in p]
        )
        records.append(struct.pack(">ii", n, len(body) // 2) + body)
        area = sum(-hazards.signed_area(r) for r in rings)
        values = {fields[0]: code, "VERZIJA": "v1-1", "DATP_ZAC": "20240101", "KOL_VRED": f"{area:.2f}"}
        rows.append(b" " + b"".join(values[f].encode("utf-8").ljust(width) for f in fields))
    payload = b"".join(records)
    head = struct.pack(">i5ii", 9994, 0, 0, 0, 0, 0, (100 + len(payload)) // 2) + struct.pack(
        "<ii8d", 1000, 5, *([0.0] * 8)
    )
    table = struct.pack("<B3BIHH20x", 3, 126, 12, 20, len(zones), 33 + 32 * len(fields), 1 + width * len(fields))
    table += b"".join(f.encode("ascii").ljust(11, b"\0") + b"C" + bytes(4) + bytes([width]) + bytes(15) for f in fields)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(stem + ".shp", head + payload)
        z.writestr(stem + ".dbf", table + b"\r" + b"".join(rows))
    return out.getvalue()


@pytest.fixture
def floods(tmp_path) -> Path:
    files = tmp_path / "raw" / "drsv_hidro" / "files"
    files.mkdir(parents=True)
    (files / "flood_q100_20261027.zip").write_bytes(polygon_zip())
    valid = [("IKP_OVR_1", [box(-100, -100, 3000, 400)])]
    (files / "flood_valid_20261027.zip").write_bytes(
        polygon_zip(valid, "IKP_OVR", ("OVR_ID", "VERZIJA", "DATP_ZAC", "KOL_VRED"))
    )
    return tmp_path


def entity(db, etype: str, name: str, wkt: str) -> int:
    return db.execute(
        "INSERT INTO entity (type, name, geom) VALUES (%s, %s, ST_Transform(ST_Translate(ST_GeomFromText(%s, 3794), %s, %s), 4326)) "
        "RETURNING entity_id",
        [etype, name, wkt, X0, Y0],
    ).fetchone()[0]


# ------------------------------------------------------------------ reading
def test_polygons_and_their_rings_are_read_from_a_zip():
    with zipfile.ZipFile(io.BytesIO(polygon_zip())) as z:
        got = list(read_polygons(z, "IKPN_Q100", keep=("Q100_ID",)))
    assert [p.attrs for p in got] == [{"Q100_ID": "IKPN_Q100_1"}, {"Q100_ID": "IKPN_Q100_2"}]
    assert len(got[0].parts) == 3 and got[0].parts[0][0] == (X0, Y0)


def test_a_hole_goes_to_the_ring_around_it_and_an_island_in_it_stands_alone():
    polys = hazards.polygons(RIVER)
    assert [len(p) for p in polys] == [2, 1]  # the river with its hole; the sandbank
    assert polys[0][1] == RIVER[1]
    assert hazards.signed_area(box(0, 0, 10, 10)) == -100 and hazards.signed_area(box(0, 0, 10, 10, False)) == 100
    assert [len(p) for p in hazards.polygons([box(0, 0, 10, 10, False)])] == [1]  # drawn the other way round


# ------------------------------------------------------------------ writing
def test_the_zones_keep_the_area_the_map_states(db, floods):
    done = hazards.run(db, floods, ["flood_q100"])
    assert [(d["layer"], d["zones"], d["kept"]) for d in done] == [("flood_q100", 2, 2)]
    area = db.execute(
        "SELECT zone_id, round(sum(ST_Area(ST_Transform(geom, 3794)))) FROM hazard_zone WHERE scenario = 'Q100' GROUP BY 1 ORDER BY 1"
    ).fetchall()
    assert area == [("IKPN_Q100_1", 200000 - 20000 + 4000), ("IKPN_Q100_2", 100000)]
    kinds = db.execute("SELECT DISTINCT GeometryType(geom), ST_SRID(geom) FROM hazard_zone").fetchall()
    assert kinds == [("MULTIPOLYGON", 4326)]
    assert db.execute("SELECT attrs FROM hazard_zone WHERE zone_id = 'IKPN_Q100_2' LIMIT 1").fetchone()[0] == {
        "version": "v1-1", "mapped": "20240101", "area_m2": 100000.0}  # fmt: skip


def test_a_layer_replaces_its_own_zones_and_the_same_file_is_skipped(db, floods):
    hazards.run(db, floods)
    assert hazards.run(db, floods, ["flood_q100"])[0]["skipped"] is True
    again = hazards.run(db, floods, ["flood_q100"], again=True)[0]
    assert again["kept"] == 2
    counts = dict(db.execute("SELECT scenario, count(DISTINCT zone_id) FROM hazard_zone GROUP BY 1").fetchall())
    assert counts == {"Q100": 2, "valid": 1}
    assert db.execute("SELECT file FROM register_import WHERE register = 'drsv_hidro:flood_valid'").fetchone() == (
        "flood_valid_20261027.zip",
    )


def test_without_files_the_importer_says_what_to_run(db, tmp_path):
    with pytest.raises(FileNotFoundError, match="drsv_hidro --layers"):
        hazards.run(db, tmp_path)


# ------------------------------------------------------------------ the question
def test_critical_entities_in_the_zones_of_a_municipality(db, floods):
    entities.sync_types(db)
    hazards.run(db, floods)
    town = entity(db, "municipality", "Ljubljana", "POLYGON((-50 -50, 2600 -50, 2600 300, -50 300, -50 -50))")
    entity(db, "bridge", "Most čez reko", "LINESTRING(300 -20, 300 220)")
    entity(db, "hospital", "Bolnišnica na otoku", "POINT(500 60)")  # on the island: dry
    entity(db, "care_home", "Dom na sipini", "POINT(500 100)")  # on the sandbank in the hole: flooded
    entity(db, "hospital", "Bolnišnica na bregu", "POINT(800 250)")  # beside the river
    entity(db, "pharmacy", "Lekarna v vodi", "POINT(100 100)")  # in the zone, but not a critical type
    entity(db, "tunnel", "Predor na stiku", "POINT(2000 50)")  # where two rings touch
    entity(db, "hospital", "Bolnišnica drugje", "POINT(900 100)")  # in the zone, outside the municipality
    db.execute("UPDATE entity SET geom = ST_Translate(geom, 0.1, 0) WHERE name = 'Bolnišnica drugje'")
    got = hazards.exposed(db, town)
    assert [(t, n) for _i, t, n in got] == [
        ("bridge", "Most čez reko"),
        ("care_home", "Dom na sipini"),
        ("tunnel", "Predor na stiku"),
    ]
    assert hazards.exposed(db, town, "Q500") == []
    assert hazards.municipality_id(db, "Ljubljana") == town and hazards.municipality_id(db, "Nikjer") is None
    c = hazards.check(db)
    assert (c["municipality"], c["critical_in_q100"], c["by_type"]) == (
        "Ljubljana",
        3,
        {"bridge": 1, "care_home": 1, "tunnel": 1},
    )
    assert (
        c["zones"] == {"Q100": 2, "valid": 1}
        and c["ms"] < 200
        and c["files"]["flood_q100"] == "flood_q100_20261027.zip"
    )
