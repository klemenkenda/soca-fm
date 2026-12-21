"""Plan 12, part E: the fire risk of the forest near buildings and entities (``soca_fm.infra.wildfire``)."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from soca_fm.infra import exposure, wildfire
from soca_fm.ingest import zgs
from soca_fm.registry import entities, sources
from soca_fm.store.queries import exposure as queries

X0, Y0 = 400000.0, 60000.0


def forest(rows) -> bytes:
    """A shapefile of squares: (degree, x, y, side)."""
    shp = struct.pack(">i", 9994) + bytes(96)
    dbf = struct.pack("<BBBBIHH", 3, 126, 1, 1, len(rows), 65, 2) + bytes(20)
    dbf += b"pozar".ljust(11, b"\0") + b"C" + bytes(4) + bytes([1]) + bytes(15) + b"\r"
    for n, (degree, x, y, a) in enumerate(rows, 1):
        x, y = X0 + x, Y0 + y
        ring = [(x, y), (x, y + a), (x + a, y + a), (x + a, y), (x, y)]
        body = struct.pack("<i4d2ii", 5, x, y, x + a, y + a, 1, 5, 0) + b"".join(struct.pack("<2d", *p) for p in ring)
        shp += struct.pack(">ii", n, len(body) // 2) + body
        dbf += b" " + degree.encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("pozarna_ogrozenost.shp", shp)
        z.writestr("pozarna_ogrozenost.dbf", dbf)
    return out.getvalue()


def put(folder, day, rows):
    path = folder / "raw" / "zgs" / "files" / f"fire_risk_{day}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(forest(rows))


@pytest.fixture
def karst(db, tmp_path):
    entities.sync_types(db)
    put(tmp_path, "20261221", [("1", 0, 0, 200), ("4", 200, 0, 200)])  # very high beside low
    mid = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'Kras', "
        "ST_Transform(ST_MakeEnvelope(%s, %s, %s, %s, 3794), 4326)) RETURNING entity_id",
        [X0 - 900, Y0 - 900, X0 + 2000, Y0 + 900],  # fmt: skip
    ).fetchone()[0]
    # within 100 m of both; near the low one only; 150 m off
    for i, (x, people) in enumerate([(250, 2), (450, 3), (550, 4)], 1):
        db.execute(
            "INSERT INTO building (building_id, geom, use, uses, residential_m2, municipality_id, people) VALUES "
            "(%s, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 3794), 4326), 'residential', '{1}', 100, %s, %s)",
            [i, X0 + x, Y0 + 100, mid, people],
        )
    db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('power_line', 'Vod', ST_Transform(ST_SetSRID(ST_MakeLine("
        "ST_MakePoint(%s, %s), ST_MakePoint(%s, %s)), 3794), 4326))",
        [X0 - 500, Y0 + 100, X0 + 1500, Y0 + 100],  # fmt: skip
    )
    return db, tmp_path


def test_the_worst_forest_within_100_m_counts(karst):
    db, folder = karst
    done = wildfire.run(db, folder)
    assert done["building"] == {"1": 1, "4": 1} and done["entity"] == {"4": 1}
    assert wildfire.run(db, folder) == done
    got = exposure.refresh(db)
    assert got["wildfire very_high"] == {"buildings": 1, "people": 2, "critical": 1}
    assert got["wildfire low"] == {"buildings": 2, "people": 5, "critical": 1}
    assert "landslide high" not in got


class Anybody:
    def clause(self, class_column, source_column=None):
        return f"{class_column} = 'public'"


def test_the_origins_name_the_file_that_was_counted(karst):
    db, folder = karst
    sources.sync(db, {"zgs": zgs})
    wildfire.run(db, folder)
    put(folder, "20270101", [("1", 0, 0, 200)])  # newer, on disk only
    [origin] = queries.origins(db, Anybody(), "wildfire", "high")
    assert origin["part"] == "map" and origin["publisher"] == zgs.PROVENANCE["publisher"]
    assert origin["file_date"].isoformat() == "2026-12-21" and origin["file_date_is"] == "fetched"
    assert queries.origins(db, Anybody(), "flood", "Q100") == []
    db.execute("UPDATE source SET access_class = 'restricted'")
    assert queries.origins(db, Anybody(), "wildfire", "high") == []


def test_another_scale_stops_the_import(karst):
    db, folder = karst
    put(folder, "20270101", [("5", 0, 0, 200)])
    with pytest.raises(ValueError, match="scale has changed"):
        wildfire.run(db, folder)


def test_an_error_page_is_not_kept_as_data():
    zgs.check(forest([("1", 0, 0, 10)]))
    with pytest.raises(RuntimeError, match="sent no zip"):
        zgs.check(b"<ServiceExceptionReport/>")
    with pytest.raises(RuntimeError):
        zgs.check(b"PK\x05\x06" + bytes(18))
