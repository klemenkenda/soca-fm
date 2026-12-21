"""Plan 12 step 5: the road network of the GURS cadastre of public infrastructure (connector
``gurs_kgi``, importer ``soca_fm.infra.roads``), and the bridges and tunnels on it.

The cadastre here is a hand-made GeoPackage:

    A --motorway--> B --regional II--> C --local--> D          one network, 3.6 km
                     \\___________ public path ________/
    C ==local, two parts== E                                   a line of two parts
    F --local-- G                                              an island of 100 m
    H --forest road-- I                                        not a public road

Structures: a bridge on B-C, a tunnel on C-D, an underpass (not an entity).
"""

from __future__ import annotations

import io
import sqlite3
import struct
import zipfile
from pathlib import Path

import pytest

from soca_fm.infra import roads
from soca_fm.ingest import common, gurs_kgi
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities

X0, Y0 = 460000.0, 100000.0
A, B, C, D, E = (0, 0), (1000, 0), (2000, 0), (2000, 1000), (3000, 500)
# ids of the code lists below: GJI_ATR1 id -> class, GJI_ATR2 id -> structure
ATR1 = {14: 1, 12: 6, 17: 9, 15: 10, 4: 17}
ATR2 = {9: 1, 8: 6, 6: 3}
LINES = [  # (EID, object type, ATR1 id, ATR2 id, section, name, parts)
    ("E1", 1, 14, 0, "0153", "RAZCEP A", [[A, (500, 0), B]]),
    ("E2", 1, 12, 0, "1208", "B-C", [[B, C]]),
    ("E3", 1, 17, 0, "130211", "LC - 130211", [[C, D]]),
    ("E4", 1, 15, 0, "630481", "JP - 630481", [[B, (1500, 800), D]]),
    ("E5", 1, 17, 0, "130212", "LC - 130212", [[C, (3000, 0)], [(3000, 0), E]]),
    ("E6", 1, 17, 0, "130213", "LC - 130213", [[(9000, 9000), (9100, 9000)]]),
    ("E7", 1, 4, 0, "047454", "POT V KOLIŠEVKE".encode().decode("cp1250"), [[(5000, 5000), (5000, 6000)]]),
    ("S1", 2, 12, 9, "1208", "most 128055", [[(1400, 0), (1450, 0)]]),
    ("S2", 2, 17, 8, "130211", "predor Golo", [[(2000, 200), (2000, 600)]]),
    ("S3", 2, 17, 6, "130211", "podvoz", [[(2000, 700), (2000, 720)]]),
]


def gpkg_geometry(parts) -> bytes:
    """A GeoPackage geometry: header without envelope, then ISO WKB with heights."""

    def line(points):
        out = struct.pack("<BII", 1, 1002, len(points))
        return out + b"".join(struct.pack("<3d", X0 + x, Y0 + y, 300.0) for x, y in points)

    body = line(parts[0]) if len(parts) == 1 else struct.pack("<BII", 1, 1005, len(parts)) + b"".join(map(line, parts))
    return b"GP\x00\x01" + struct.pack("<i", 3794) + body


def cadastre_zip(tmp: Path, lines=LINES, srs: int = 3794) -> bytes:
    gpkg = tmp / "KGI_SLO_GJI_CESTE_linije_20261219.gpkg"
    con = sqlite3.connect(gpkg)
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name, column_name, geometry_type_name, srs_id, z, m)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('CESTE_LINIJE', 'GEOM', 'LineString', ?, 1, 0)", [srs])
    con.execute(
        "CREATE TABLE CESTE_LINIJE (fid INTEGER PRIMARY KEY, EID_LINIJA TEXT, GJI_VRSTA_OBJEKTA_ID INTEGER, "
        "GJI_ATR1_ID INTEGER, GJI_ATR2_ID INTEGER, GJI_ATR4_ID TEXT, OPIS TEXT, GEOM BLOB)"
    )
    for eid, kind, atr1, atr2, section, name, parts in lines:
        con.execute(
            "INSERT INTO CESTE_LINIJE (EID_LINIJA, GJI_VRSTA_OBJEKTA_ID, GJI_ATR1_ID, GJI_ATR2_ID, GJI_ATR4_ID, OPIS, GEOM) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [eid, kind, atr1, atr2, section, name, gpkg_geometry(parts)],
        )
    con.commit()
    con.close()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.write(gpkg, gpkg.name)
        for name, table in (("GJI_ATR1", ATR1), ("GJI_ATR2", ATR2)):
            rows = "".join(f"{i},{code},naziv\n" for i, code in table.items())
            z.writestr(f"sifranti/{name}.CSV", "\ufeffid,sifra,nazivSl\n0,0,Ni podatka\n" + rows)
    gpkg.unlink()
    return out.getvalue()


@pytest.fixture
def cadastre(tmp_path) -> Path:
    p = tmp_path / "raw" / "gurs_kgi" / "files" / "roads_20261219.zip"
    p.parent.mkdir(parents=True)
    p.write_bytes(cadastre_zip(tmp_path))
    return p


def lonlat(db, xy) -> tuple[float, float]:
    return db.execute(
        "SELECT ST_X(g), ST_Y(g) FROM (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 3794), 4326) g) q",
        [X0 + xy[0], Y0 + xy[1]],
    ).fetchone()


# ------------------------------------------------------------------ reading
def test_a_name_read_once_in_the_wrong_code_page_is_turned_back():
    assert roads.fix_text("POT V KOLIŠEVKE".encode().decode("cp1250")) == "POT V KOLIŠEVKE"
    assert roads.fix_text("  Gregorčičeva ulica ") == "Gregorčičeva ulica"
    assert roads.fix_text("") is None and roads.fix_text(None) is None


def test_the_lines_and_their_codes_are_read_from_the_geopackage(cadastre):
    rows = {r[0]: r for r in roads.read(cadastre)}
    assert len(rows) == 10
    assert rows["E1"][1:6] == (1, 1, 0, "0153", "RAZCEP A")
    assert rows["S2"][1:4] == (2, 9, 6) and rows["E7"][5] == "POT V KOLIŠEVKE"
    assert rows["E5"][6][:5] == struct.pack("<BI", 1, 1005)


def test_a_file_in_another_grid_is_refused(tmp_path):
    p = tmp_path / "roads_20270101.zip"
    p.write_bytes(cadastre_zip(tmp_path, srs=3912))
    with pytest.raises(ValueError, match="not in EPSG:3794"):
        list(roads.read(p))


# ------------------------------------------------------------------ the connector
class Resp:
    status_code = 200

    def __init__(self, js=None, body: bytes = b""):
        self.js, self.body = js, body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def json(self):
        return self.js

    def iter_content(self, n):
        yield self.body


@pytest.fixture
def data(tmp_path, monkeypatch):
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    monkeypatch.setenv("SOCA_FM_NO_OUTBOX", "1")
    return tmp_path


def jgp(monkeypatch, name="KGI_SLO_GJI_CESTE_20261219.zip", body=b"zip", size=3, status="OK"):
    """JGP's interface: the prepared file, a short-lived address of it, and the file."""
    asked = []

    class S:
        def get(self, url, params=None, **kw):
            asked.append((url, params))
            if url.endswith("/result"):
                return Resp({"statusText": status, "file": {"name": name}, "fileSize": size})
            if url.endswith("/file"):
                return Resp({"url": "https://example.invalid/download?token=t"})
            return Resp(body=body)

    monkeypatch.setattr(gurs_kgi, "get_session", lambda *a, **k: S())
    return asked


def test_the_prepared_file_is_kept_under_its_date_and_not_fetched_twice(data, monkeypatch):
    asked = jgp(monkeypatch)
    assert gurs_kgi.run("infrastructure", Options(only=["roads"])) == ["roads_20261219.zip"]
    assert (data / "raw" / "gurs_kgi" / "files" / "roads_20261219.zip").read_bytes() == b"zip"
    assert asked[0] == (gurs_kgi.API + "221/result", {"filterParam": "DRZAVA", "filterValue": "1"})
    assert len(asked) == 3
    assert (
        gurs_kgi.run("infrastructure", Options(only=["roads"])) == [] and len(asked) == 4
    )  # only asked what is prepared
    assert roads.newest(data).name == "roads_20261219.zip"


def test_a_file_cut_short_or_not_prepared_is_not_kept(data, monkeypatch):
    jgp(monkeypatch, body=b"zi")
    with pytest.raises(RuntimeError, match="2 bytes read, 3 announced"):
        gurs_kgi.run("infrastructure", Options(only=["roads"]))
    jgp(monkeypatch, status="PREPARING")
    with pytest.raises(RuntimeError, match="no prepared file"):
        gurs_kgi.run("infrastructure", Options())
    assert not (data / "raw" / "gurs_kgi" / "files").exists()


def test_a_dry_run_and_an_unknown_layer(data, monkeypatch):
    jgp(monkeypatch)
    assert gurs_kgi.run("infrastructure", Options(dry_run=True)) == list(gurs_kgi.PRODUCTS)
    with pytest.raises(SystemExit, match="unknown layer"):
        gurs_kgi.run("infrastructure", Options(only=("railways",)))


# ------------------------------------------------------------------ edges, bridges, tunnels
def test_road_axes_become_edges_that_share_nodes(db, cadastre):
    entities.sync_types(db)
    res = roads.load(db, cadastre)
    assert res == {"file": "roads_20261219.zip", "lines": 10, "edges": 8, "bridges": 1, "tunnels": 1, "created": 2,
                   "updated": 0, "missing": 0}  # fmt: skip
    rows = db.execute(
        "SELECT ext_id, part, src_node, dst_node, class, public_road, length_m FROM road_edge ORDER BY 1, 2"
    ).fetchall()
    by = {(r[0], r[1]): r for r in rows}
    assert by[("E1", 0)][3] == by[("E2", 0)][2] == by[("E4", 0)][2]  # all meet in B
    assert by[("E5", 0)][3] == by[("E5", 1)][2] and by[("E5", 0)][2] == by[("E2", 0)][3]
    assert (by[("E1", 0)][4], by[("E2", 0)][4], by[("E7", 0)][4]) == (1, 6, 17)
    assert by[("E7", 0)][5] is False and by[("E6", 0)][5] is True
    assert by[("E4", 0)][6] == pytest.approx(943.4 + 538.5, abs=0.2)
    assert db.execute("SELECT name FROM road_edge WHERE ext_id = 'E7'").fetchone()[0] == "POT V KOLIŠEVKE"
    assert db.execute("SELECT ST_SRID(geom), GeometryType(geom) FROM road_edge LIMIT 1").fetchone() == (
        4326,
        "LINESTRING",
    )
    assert db.execute("SELECT file, rows FROM register_import WHERE register = 'gurs_kgi:roads'").fetchall() == [
        ("roads_20261219.zip", 8)]  # fmt: skip


def test_bridges_and_tunnels_are_entities_and_an_underpass_is_not(db, cadastre):
    entities.sync_types(db)
    roads.load(db, cadastre)
    rows = db.execute(
        "SELECT x.code, e.type, e.name, e.attrs->'register', e.attrs->>'origin' FROM entity e "
        "JOIN entity_xref x USING (entity_id) WHERE x.scheme = 'gurs_gji' ORDER BY 1"
    ).fetchall()
    assert [(r[0], r[1], r[2]) for r in rows] == [("S1", "bridge", "most 128055"), ("S2", "tunnel", "predor Golo")]
    assert rows[0][3] == {"source": "gurs_kgi", "eid": "S1", "kind": "most", "road_class": 6, "section": "1208"}
    assert rows[1][4] == "gurs_kgi:S2"


def test_the_same_file_is_not_imported_twice_and_again_changes_nothing(db, cadastre):
    entities.sync_types(db)
    roads.load(db, cadastre)
    before = db.execute("SELECT count(*), max(entity_id) FROM entity").fetchone()
    assert roads.load(db, cadastre) == {"file": "roads_20261219.zip", "skipped": True}
    res = roads.load(db, cadastre, again=True)
    assert (res["edges"], res["created"], res["updated"], res["missing"]) == (8, 0, 0, 0)
    assert db.execute("SELECT count(*), max(entity_id) FROM entity").fetchone() == before


def test_a_newer_file_without_a_structure_leaves_its_entity(db, cadastre):
    entities.sync_types(db)
    roads.load(db, cadastre)
    newer = cadastre.with_name("roads_20261226.zip")
    newer.write_bytes(cadastre_zip(cadastre.parent, [x for x in LINES if x[0] not in ("S2", "E6")]))
    res = roads.run(db, cadastre.parents[3])
    assert (res["file"], res["edges"], res["tunnels"], res["missing"]) == ("roads_20261226.zip", 7, 0, 1)
    assert db.execute("SELECT count(*) FROM entity WHERE type = 'tunnel'").fetchone()[0] == 1


def test_a_file_whose_identifiers_repeat_is_refused(db, tmp_path):
    entities.sync_types(db)
    p = tmp_path / "roads_20270101.zip"
    p.write_bytes(cadastre_zip(tmp_path, [*LINES, LINES[1]]))
    with pytest.raises(ValueError, match="occur twice"):
        roads.load(db, p)


# ------------------------------------------------------------------ the graph
def test_the_share_of_the_largest_connected_part():
    share, parts = roads.giant_share([(1, 2, 900.0), (2, 3, 0.0), (4, 5, 100.0)])
    assert share == pytest.approx(0.9) and parts == 2
    assert roads.giant_share([]) == (0.0, 0)


def test_the_shortest_way_takes_the_shorter_of_two_roads_and_none_across_islands():
    edges = [(1, 2, 1000.0), (2, 3, 1000.0), (3, 4, 1000.0), (2, 4, 1650.0), (5, 6, 100.0)]
    assert roads.shortest(edges, 1, 4) == 2650.0
    assert roads.shortest(edges, 4, 1) == 2650.0  # roads are not directed
    assert roads.shortest(edges, 1, 6) is None


def test_a_route_between_two_points_and_the_numbers_of_the_check(db, cadastre):
    entities.sync_types(db)
    roads.load(db, cadastre)
    km = roads.route_km(db, lonlat(db, (10, 30)), lonlat(db, (1990, 1010)))
    assert km == pytest.approx(2.48, abs=0.01)  # A-B and the public path, not B-C-D (3.0 km)
    assert roads.nearest_node(db, *lonlat(db, (10, 30)))[1] == pytest.approx(30, abs=1)
    assert roads.route_km(db, lonlat(db, A), lonlat(db, (9050, 9010))) is None
    check = roads.check(db)
    assert (check["public_edges"], check["bridges"], check["tunnels"], check["parts"]) == (7, 1, 1, 2)
    assert check["giant_share_pct"] == pytest.approx(
        100 * (1 - 100 / (1000 + 1000 + 1000 + 1481.9 + 1500 + 100)), abs=0.01
    )
    assert check["reference_km"] == 125.7 and "OpenStreetMap" in check["reference"]


def test_without_a_file_the_importer_says_what_to_run(db, tmp_path):
    with pytest.raises(FileNotFoundError, match="soca_fm.ingest gurs_kgi"):
        roads.run(db, tmp_path)
