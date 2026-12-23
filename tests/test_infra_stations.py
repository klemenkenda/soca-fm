"""Fire and police stations of OpenStreetMap (D-101): connector ``osm``, importer ``soca_fm.infra.stations``.
The files here are hand-made and tiny; nothing asks the network."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from soca_fm.infra import stations
from soca_fm.ingest import common, osm
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities


def layer(rows, kind):
    """(.shp, .dbf) of rows (osm_id, fclass, name, points); ``kind`` 1 for points, 5 for outlines."""
    widths = (("osm_id", 12), ("code", 4), ("fclass", 28), ("name", 100))
    shp = [struct.pack(">i", 9994).ljust(100, b"\0")]
    dbf = [
        struct.pack("<xxxxIHH", len(rows), 32 + 32 * len(widths) + 1, 1 + sum(w for _, w in widths)).ljust(32, b"\0")
    ]
    dbf += [name.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([w]) + b"\0" * 15 for name, w in widths]
    dbf.append(b"\r")
    for i, (osm_id, fclass, name, points) in enumerate(rows, 1):
        xy = struct.pack(f"<{2 * len(points)}d", *(c for p in points for c in p))
        body = struct.pack("<i", kind) + xy if kind == 1 else (
            struct.pack("<i4dii", kind, 0, 0, 0, 0, 1, len(points)) + struct.pack("<i", 0) + xy)  # fmt: skip
        shp.append(struct.pack(">ii", i, len(body) // 2) + body)
        dbf.append(
            b" "
            + b"".join(v.encode().ljust(w) for v, (_n, w) in zip((osm_id, "2100", fclass, name), widths, strict=True))
        )
    return b"".join(shp), b"".join(dbf)


def extract(points, areas, extra=()):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in extra:
            z.writestr(name, data)
        for stem, rows, kind in ((osm.LAYERS["points"], points, 1), (osm.LAYERS["areas"], areas, 5)):
            for part, data in zip(osm.PARTS, layer(rows, kind), strict=True):
                z.writestr(stem + part, data)
    return out.getvalue()


def house(lon, lat, d=0.0001):
    return [(lon, lat), (lon, lat + d), (lon + d, lat + d), (lon + d, lat), (lon, lat)]


POINTS = [
    ("1", "fire_station", "PGD Dol", [(14.5, 46.0)]),
    ("2", "police", "Policija", [(14.51, 46.0)]),
    ("3", "police", "Mejni prehod Dol", [(14.52, 46.0)]),
    ("4", "fire_station", "Freiwillige Feuerwehr", [(16.9, 46.0)]),  # over the border
    ("5", "cafe", "Bar", [(14.5, 46.0)]),
    ("6", "fire_station", "Gasilska zveza Dol", [(14.53, 46.0)]),
]
AREAS = [
    ("1", "fire_station", "", house(14.5002, 46.0002)),  # the house of the society that is the point above
    ("7", "fire_station", "", house(14.55, 46.0)),
    ("8", "police", "Policijska postaja Dol", house(14.56, 46.0)),
]


def test_only_the_two_layers_are_fetched(tmp_path, monkeypatch):
    whole = extract(POINTS, AREAS, extra=[("gis_osm_buildings.shp", bytes(range(256)) * 20000)])
    with zipfile.ZipFile(io.BytesIO(whole), "a", zipfile.ZIP_STORED) as z:
        z.writestr("roads.shp", b"x")
    big = b"\0" * 5_000_000 + whole  # a zip may have anything before it
    sent = []

    class Answer:
        url = "https://download.example.org/slovenia-261220-free.shp.zip"
        headers = {"Content-Length": str(len(big))}
        status_code = 206

        def __init__(self, content=b""):
            self.content = content

        def raise_for_status(self):
            pass

    class Session:
        def head(self, url, **kw):
            return Answer()

        def get(self, url, headers, **kw):
            a, b = headers["Range"].removeprefix("bytes=").split("-")
            sent.append(int(b) - int(a) + 1)
            return Answer(big[int(a) : int(b) + 1])

    monkeypatch.setattr(osm, "get_session", Session)
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    assert osm.run("pois", Options()) == ["pois_20261220.zip"] and osm.run("pois", Options()) == []
    path = tmp_path / "raw" / "osm" / "files" / "pois_20261220.zip"
    assert sum(sent) < len(big) / 2
    assert sorted(zipfile.ZipFile(path).namelist()) == sorted(s + p for s in osm.LAYERS.values() for p in osm.PARTS)
    assert len(list(stations.read(path))) == 6  # without the cafe, the border crossing and the association
    Answer.status_code = 200
    with pytest.raises(RuntimeError, match="parts of the file"):
        osm.RemoteFile(Session(), "u", 10).read(4)
    with pytest.raises(RuntimeError, match="no date"):
        osm.file_name("https://download.example.org/latest.zip")


def test_the_kind_is_read_from_the_name():
    fire, police = (lambda n: stations.kind("fire_station", n)), (lambda n: stations.kind("police_station", n))
    assert [fire(n) for n in ("PGD Dol", "Gasilski dom", "PIGD Hrastnik", "Gasilska brigada Ljubljana", "Gasilsko-Reševalni center", "Gasilci")] == [
        "volunteer", "volunteer", "industrial", "professional", "professional", "unknown"]  # fmt: skip
    assert [police(n) for n in ("Policijska postaja Celje", "Policijska pisarna", "Postaja prometne policije", "Policijska uprava", "Policija", "")] == [
        "station", "office", "special", "administration", "unknown", "unknown"]  # fmt: skip


def test_the_middle_of_an_outline():
    assert stations.middle(house(14.5, 46.0, 0.001)) == pytest.approx((14.5005, 46.0005))
    assert stations.middle([(1.0, 1.0), (3.0, 1.0)]) == (2.0, 1.0)


def test_the_stations_become_entities(db, tmp_path):
    entities.sync_types(db)
    town = db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'Občina', ST_Multi(ST_MakeEnvelope(14, 45.5, 15, 46.5, 4326))) RETURNING entity_id"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('settlement', 'Dol', ST_Multi(ST_MakeEnvelope(14, 45.5, 15, 46.5, 4326)))"
    )
    folder = tmp_path / "raw" / "osm" / "files"
    folder.mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        stations.run(db, tmp_path)
    (folder / "pois_20261220.zip").write_bytes(extract(POINTS, AREAS))
    got = stations.run(db, tmp_path)
    assert (got["places"], got["new"], got["doubles"], got["ended"]) == (4, 4, 1, 0)
    query = """SELECT attrs->>'origin', type, name, attrs->'register'->>'kind', (attrs->'register'->>'named')::bool, parent_id, access_class,
                      geom_quality FROM entity WHERE attrs->>'origin' LIKE 'osm:%' ORDER BY 1"""
    rows = db.execute(query).fetchall()
    assert [r[:5] for r in rows] == [
        ("osm:a7", "fire_station", "Gasilski dom Dol", "unknown", False),
        ("osm:a8", "police_station", "Policijska postaja Dol", "station", True),
        ("osm:n1", "fire_station", "PGD Dol", "volunteer", True),  # it has a name, the house under it none
        ("osm:n2", "police_station", "Policija Dol", "unknown", True),
    ]
    assert {r[5:] for r in rows} == {(town, "public", "approximate")}
    assert stations.run(db, tmp_path) == {"file": "pois_20261220.zip", "skipped": True}
    assert stations.run(db, tmp_path, again=True)["new"] == 0 and db.execute(query).fetchall() == rows

    # drawn anew as an outline 20 m away: the same place; another is missing
    before = db.execute("SELECT entity_id FROM entity WHERE attrs->>'origin' = 'osm:n1'").fetchone()
    moved = [("9", "fire_station", "PGD Dol", house(14.5002, 46.0001)), *AREAS[1:]]
    (folder / "pois_20270101.zip").write_bytes(extract(POINTS[2:], moved))
    got = stations.run(db, tmp_path)
    assert (got["places"], got["new"], got["missed"], got["ended"]) == (3, 0, 1, 0)
    assert db.execute("SELECT entity_id FROM entity WHERE attrs->>'origin' = 'osm:a9'").fetchone() == before
    assert db.execute("SELECT code FROM entity_xref WHERE scheme = 'osm' ORDER BY 1").fetchall() == [
        ("a7",),
        ("a8",),
        ("a9",),
        ("n2",),
    ]

    # ended when a second, later file lacks it too, from the date of the first; the same file read again is no second one
    police = "SELECT valid_to::text, attrs ? 'missing_since' FROM entity WHERE attrs->>'origin' = 'osm:n2'"
    assert stations.run(db, tmp_path, again=True)["ended"] == 0 and db.execute(police).fetchone() == (None, True)
    (folder / "pois_20270201.zip").write_bytes(extract(POINTS[2:], moved))
    assert stations.run(db, tmp_path)["ended"] == 1 and db.execute(police).fetchone() == ("2027-01-01", False)
    # and it exists again when it is drawn again
    (folder / "pois_20270301.zip").write_bytes(extract(POINTS[1:], moved))
    got = stations.run(db, tmp_path)
    assert (got["new"], got["back"]) == (0, 1) and db.execute(police).fetchone() == (None, False)


def test_a_file_that_lost_many_places_is_refused(db, tmp_path):
    entities.sync_types(db)
    db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('municipality', 'O', ST_Multi(ST_MakeEnvelope(14, 45.5, 15, 46.5, 4326)))"
    )
    many = [(str(i), "fire_station", f"PGD {i}", [(14.1 + i / 50, 46.0)]) for i in range(20)]
    for name, rows in (("a_20270101.zip", many), ("b_20270201.zip", many[:10])):
        (tmp_path / name).write_bytes(extract(rows, []))
    assert stations.load(db, tmp_path / "a_20270101.zip")["places"] == 20
    with pytest.raises(ValueError, match="lacks 10 of the 20"):
        stations.load(db, tmp_path / "b_20270201.zip")
