"""Plan 12 step 4: the river network of the DRSV hydrography (connector ``drsv_hidro``, importer
``soca_fm.infra.rivers``) and the river gauges on it.

The register here is a hand-made one of 12 segments, written as a real shapefile:

    A --Sava Dolinka--> B --Sava--> C --Sava--> D --Sava--> E --Sava--> F      watercourse 1
                        |           ^           \\                 ^
                 side branch of 1   |            Mlinščica (1-9) /
                  (B -> S -> D)     Ljubljanica (1-5), two parts of one record
                        ^
                        unnamed brook (1-7) ends in B
"""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path

import pytest

from soca_fm.infra import rivers, shapefile
from soca_fm.ingest import common, drsv_hidro
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities

X0, Y0 = 460000.0, 100000.0
NO_NAME = "0000 (zemljepisno ime v viru ni določeno)"
FIELDS = (
    "HLINPV_ID",
    "VODE_ID",
    "HMZ_ID",
    "IME",
    "VRSTA_ID",
    "OS_ID",
    "VTOK_ID",
    "STALN_ID",
    "SIRINA_ID",
    "TIPPREH_ID",
)
A, B, C, D, E, F = (0, 0), (1000, 0), (2000, 0), (3000, 0), (4000, 0), (5000, 0)
SEGMENTS = [  # (id, watercourse, name, main, parts)
    ("H1", "1", "Sava Dolinka", True, [[A, (500, 0), B]]),
    ("H2", "1", "Sava", True, [[B, C]]),
    ("H3", "1", "Sava", True, [[C, D]]),
    ("H4", "1", "Sava", True, [[D, E]]),
    ("H5", "1", "Sava", True, [[E, F]]),
    ("H6", "1", NO_NAME, False, [[B, (2000, -500), D]]),
    ("H7", "1-5", "Ljubljanica", True, [[(2000, 1500), (2000, 700)], [(2000, 700), C]]),
    ("H8", "1-9", "Mlinščica", True, [[D, (3500, 300)]]),
    ("H9", "1-9", "Mlinščica", True, [[(3500, 300), E]]),
    ("H10", "1-7", NO_NAME, True, [[(1000, 800), B]]),
]


def shapefile_zip(segments=SEGMENTS, stem: str = rivers.STEM, width: int = 60) -> bytes:
    """The segments as a zip of ``<stem>.shp`` and ``<stem>.dbf`` (PolyLineZ, text in UTF-8)."""
    shp, dbf = io.BytesIO(), io.BytesIO()
    records = []
    for n, (ext, watercourse, name, main, parts) in enumerate(segments, 1):
        points = [(X0 + x, Y0 + y) for part in parts for x, y in part]
        starts, at = [], 0
        for part in parts:
            starts.append(at)
            at += len(part)
        z = [500.0 - i for i in range(len(points))]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        body = struct.pack("<i4dii", 13, min(xs), min(ys), max(xs), max(ys), len(parts), len(points))
        body += struct.pack(f"<{len(parts)}i", *starts)
        body += struct.pack(f"<{2 * len(points)}d", *[c for p in points for c in p])
        body += struct.pack(f"<2d{len(z)}d", min(z), max(z), *z)
        records.append(struct.pack(">ii", n, len(body) // 2) + body)
        values = {"HLINPV_ID": ext, "VODE_ID": watercourse, "HMZ_ID": "3", "IME": name, "VRSTA_ID": "1", "OS_ID": "1",
                  "VTOK_ID": "1" if main else "2", "STALN_ID": "4", "SIRINA_ID": "9999", "TIPPREH_ID": "2"}  # fmt: skip
        dbf.write(b" " + b"".join(values[f].encode("utf-8").ljust(width) for f in FIELDS))
    payload = b"".join(records)
    head = struct.pack(">i5ii", 9994, 0, 0, 0, 0, 0, (100 + len(payload)) // 2) + struct.pack(
        "<ii8d", 1000, 13, *([0.0] * 8)
    )
    shp.write(head + payload)
    rows = dbf.getvalue()
    table = struct.pack("<B3BIHH20x", 3, 126, 12, 20, len(segments), 33 + 32 * len(FIELDS), 1 + width * len(FIELDS))
    table += b"".join(f.encode("ascii").ljust(11, b"\0") + b"C" + bytes(4) + bytes([width]) + bytes(15) for f in FIELDS)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(stem + ".shp", shp.getvalue())
        z.writestr(stem + ".dbf", table + b"\r" + rows)
    return out.getvalue()


@pytest.fixture
def register(tmp_path) -> Path:
    p = tmp_path / "raw" / "drsv_hidro" / "files" / "lines_20261214.zip"
    p.parent.mkdir(parents=True)
    p.write_bytes(shapefile_zip())
    return p


def gauge(db, name: str, water: str | None, xy: tuple[float, float] | None, quality: str = "exact") -> int:
    geom = "NULL" if xy is None else f"ST_Transform(ST_SetSRID(ST_MakePoint({X0 + xy[0]}, {Y0 + xy[1]}), 3794), 4326)"
    attrs = '{"kind": "hydro"' + (f', "water_body": "{water}"' if water else "") + "}"
    row = db.execute(
        f"INSERT INTO entity (type, name, geom, geom_quality, attrs) VALUES ('monitoring_station', %s, {geom}, %s, %s::jsonb) "
        "RETURNING entity_id",
        [name, quality if xy else "unknown", attrs],
    ).fetchone()
    return row[0]


@pytest.fixture
def network(db, register):
    """The register imported, and eight gauges."""
    entities.sync_types(db)
    rivers.load(db, register)
    return {
        "Radovljica": gauge(db, "Radovljica", "Sava", (500, 20)),
        "Šentjakob": gauge(db, "Šentjakob", "Sava", (2500, -10)),
        "Litija": gauge(db, "Litija", "Sava", (4500, 5)),
        "Moste": gauge(db, "Moste", "Ljubljanica", (2010, 1000)),
        "Mlin": gauge(db, "Mlin", "Mlinščica - kanal", (3500, 300)),
        "Daleč": gauge(db, "Daleč", "Sava", (2500, 900)),
        "Napačna": gauge(db, "Napačna", "Krka", (2900, 10)),
        "Brez": gauge(db, "Brez", "Sava", None),
    }


# ------------------------------------------------------------------ the shapefile reader
def test_lines_and_attributes_are_read_from_a_zip():
    with zipfile.ZipFile(io.BytesIO(shapefile_zip())) as z:
        lines = list(shapefile.read_lines(z, rivers.STEM, keep=("HLINPV_ID", "IME")))
    assert len(lines) == 10
    assert lines[0].attrs == {"HLINPV_ID": "H1", "IME": "Sava Dolinka"}
    assert lines[0].parts == [[(X0, Y0), (X0 + 500, Y0), (X0 + 1000, Y0)]]
    assert (lines[0].z_first, lines[0].z_last) == (500.0, 498.0)
    assert [len(p) for p in lines[6].parts] == [2, 2] and lines[7].attrs["IME"] == "Mlinščica"


def test_an_attribute_the_table_does_not_have_is_an_error():
    with zipfile.ZipFile(io.BytesIO(shapefile_zip())) as z, pytest.raises(ValueError, match="no attribute"):
        list(shapefile.read_lines(z, rivers.STEM, keep=("IME", "NI_GA")))


# ------------------------------------------------------------------ the connector
class Resp:
    status_code = 200

    def __init__(self, body: bytes, stamp: str | None, announce: int | None = None):
        self.body, self.read = body, False
        self.headers = {"Content-Length": str(len(body) if announce is None else announce)}
        if stamp:
            self.headers["Last-Modified"] = stamp

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        self.read = True
        yield self.body


@pytest.fixture
def data(tmp_path, monkeypatch):
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    monkeypatch.setenv("SOCA_FM_NO_OUTBOX", "1")
    return tmp_path


def server(monkeypatch, *responses):
    asked, queue = [], list(responses)

    class S:
        def get(self, url, **kw):
            asked.append(url)
            return queue.pop(0)

    monkeypatch.setattr(drsv_hidro, "get_session", lambda *a, **k: S())
    return asked


def test_a_file_is_kept_under_the_date_the_server_gives_and_not_fetched_twice(data, monkeypatch):
    stamp = "Mon, 14 Dec 2026 07:49:59 GMT"
    again = Resp(b"zip", stamp)
    asked = server(monkeypatch, Resp(b"zip", stamp), again, Resp(b"zip2", "Mon, 21 Dec 2026 07:00:00 GMT"))
    opts = Options(only=("lines",))
    assert drsv_hidro.run("hydrography", opts) == ["lines_20261214.zip"]
    assert drsv_hidro.run("hydrography", opts) == [] and not again.read
    assert drsv_hidro.run("hydrography", opts) == ["lines_20261221.zip"]
    folder = data / "raw" / "drsv_hidro" / "files"
    assert sorted(p.name for p in folder.iterdir()) == ["lines_20261214.zip", "lines_20261221.zip"]
    assert (folder / "lines_20261214.zip").read_bytes() == b"zip"
    assert asked == [drsv_hidro.BASE + "DRSV_HIDRO5_LIN_PV.zip"] * 3
    assert rivers.newest(data).name == "lines_20261221.zip"


def test_a_file_cut_short_is_not_kept(data, monkeypatch):
    server(monkeypatch, Resp(b"zi", "Mon, 14 Dec 2026 07:49:59 GMT", announce=3))
    with pytest.raises(RuntimeError, match="2 bytes read, 3 announced"):
        drsv_hidro.run("hydrography", Options(only=("lines",)))
    assert not (data / "raw" / "drsv_hidro" / "files").exists()


def test_a_dry_run_and_an_unknown_layer(data, monkeypatch):
    server(monkeypatch)
    assert drsv_hidro.run("hydrography", Options(dry_run=True)) == list(drsv_hidro.LAYERS)
    with pytest.raises(SystemExit, match="unknown layer"):
        drsv_hidro.run("hydrography", Options(only=("rivers",)))


# ------------------------------------------------------------------ edges and watercourses
def test_segments_become_edges_that_share_nodes(db, register):
    entities.sync_types(db)
    res = rivers.load(db, register)
    assert res == {
        "file": "lines_20261214.zip",
        "edges": 11,
        "watercourses": 3,
        "created": 3,
        "updated": 0,
        "missing": 0,
    }
    rows = db.execute(
        "SELECT ext_id, part, src_node, dst_node, name, main, length_m FROM river_edge ORDER BY edge_id"
    ).fetchall()
    by = {(r[0], r[1]): r for r in rows}
    assert by[("H1", 0)][3] == by[("H2", 0)][2] == by[("H6", 0)][2] == by[("H10", 0)][3]  # all meet in B
    assert by[("H7", 0)][3] == by[("H7", 1)][2] and by[("H7", 1)][3] == by[("H3", 0)][2]  # the two parts, then C
    assert by[("H6", 0)][4] is None and by[("H6", 0)][5] is False
    assert by[("H8", 0)][6] == pytest.approx(583.1, abs=0.1)
    assert db.execute("SELECT ST_SRID(geom), ST_NPoints(geom) FROM river_edge WHERE ext_id = 'H1'").fetchone() == (
        4326,
        3,
    )
    assert db.execute("SELECT file, rows FROM register_import").fetchall() == [("lines_20261214.zip", 11)]


def test_a_watercourse_with_a_name_is_an_entity_called_as_most_of_its_length(db, register):
    entities.sync_types(db)
    rivers.load(db, register)
    rows = db.execute(
        "SELECT x.code, e.name, e.attrs->'register', GeometryType(e.geom), e.attrs->>'origin' FROM entity e "
        "JOIN entity_xref x USING (entity_id) WHERE e.type = 'watercourse' AND x.scheme = 'drsv_vode' ORDER BY 1"
    ).fetchall()
    assert [(r[0], r[1]) for r in rows] == [("1", "Sava"), ("1-5", "Ljubljanica"), ("1-9", "Mlinščica")]
    assert rows[0][2] == {"source": "drsv_hidro", "code": "1", "names": ["Sava", "Sava Dolinka"], "length_km": 7.2}
    assert rows[0][3] == "MULTILINESTRING" and rows[1][3] == "LINESTRING" and rows[1][4] == "drsv_hidro:1-5"
    linked = db.execute(
        "SELECT r.watercourse, count(*), count(r.entity_id) FROM river_edge r GROUP BY 1 ORDER BY 1"
    ).fetchall()
    assert linked == [("1", 6, 6), ("1-5", 2, 2), ("1-7", 1, 0), ("1-9", 2, 2)]


def test_the_same_file_is_not_imported_twice_and_again_changes_nothing(db, register):
    entities.sync_types(db)
    rivers.load(db, register)
    before = db.execute("SELECT count(*), max(entity_id) FROM entity").fetchone()
    assert rivers.load(db, register) == {"file": "lines_20261214.zip", "skipped": True}
    res = rivers.load(db, register, again=True)
    assert (res["edges"], res["created"], res["updated"], res["missing"]) == (11, 0, 0, 0)
    assert db.execute("SELECT count(*), max(entity_id) FROM entity").fetchone() == before
    assert db.execute("SELECT count(*) FROM river_edge").fetchone()[0] == 11


def test_a_file_whose_identifiers_repeat_is_refused(db, tmp_path):
    entities.sync_types(db)
    p = tmp_path / "lines_20270101.zip"
    p.write_bytes(shapefile_zip([*SEGMENTS, SEGMENTS[1]]))
    with pytest.raises(ValueError, match="occur twice"):
        rivers.load(db, p)


# ------------------------------------------------------------------ gauges
def test_a_station_names_its_water_in_several_ways():
    assert rivers.same_water("Mura - kanal Vizjak", {"Mura"}) == "same"
    assert rivers.same_water("SAVA", {"Sava Dolinka", "Sava"}) == "same"
    assert rivers.same_water("Mlinscica", {"Mlinščica"}) == "same"
    assert rivers.same_water("Bistrica", {"Mučka Bistrica"}) == "part"
    assert rivers.same_water("Sava Bohinjka", {"Sava", "Sava Dolinka"}) is None
    assert rivers.same_water(None, {"Sava"}) is None and rivers.same_water("Sava", set()) is None


def test_gauges_are_placed_by_distance_and_name_and_the_rest_is_listed(db, network):
    res = rivers.gauges(db)
    assert (res["gauges"], res["placed"], res["placed_by_settlement"], res["not_placed"]) == (8, 5, 0, 3)
    why = {g["name"]: g["why"] for g in res["open"]}
    assert why == {
        "Daleč": "nothing within 200 m",
        "Napačna": "no watercourse of that name within 200 m",
        "Brez": "no position",
    }
    wrong = next(g for g in res["open"] if g["name"] == "Napačna")
    assert wrong["nearest"] == ["Sava", "Sava Dolinka"] and wrong["distance_m"] == 10 and wrong["position"] == "exact"
    measures = db.execute(
        "SELECT g.name, w.name, (r.attrs->>'distance_m')::int, r.attrs->>'confidence', r.source FROM relation r "
        "JOIN entity g ON g.entity_id = r.src_id JOIN entity w ON w.entity_id = r.dst_id WHERE r.type = 'measures' ORDER BY 1"
    ).fetchall()
    assert measures == [
        ("Litija", "Sava", 5, "derived", "derived:river_network"),
        ("Mlin", "Mlinščica", 0, "derived", "derived:river_network"),
        ("Moste", "Ljubljanica", 10, "derived", "derived:river_network"),
        ("Radovljica", "Sava", 20, "derived", "derived:river_network"),
        ("Šentjakob", "Sava", 10, "derived", "derived:river_network"),
    ]


def test_the_next_gauge_downstream_and_the_kilometres_between(db, network):
    res = rivers.gauges(db)
    assert res["gauge_links"] == 4
    links = db.execute(
        "SELECT a.name, b.name, (r.attrs->>'river_km_between')::float FROM relation r JOIN entity a ON a.entity_id = r.src_id "
        "JOIN entity b ON b.entity_id = r.dst_id WHERE r.type = 'upstream_of' AND r.attrs ? 'river_km_between' ORDER BY 1"
    ).fetchall()
    assert links == [
        ("Mlin", "Litija", 1.1),
        ("Moste", "Šentjakob", 1.5),
        ("Radovljica", "Šentjakob", 2.0),
        ("Šentjakob", "Litija", 2.0),
    ]
    assert [(n, km) for _i, n, km in rivers.downstream(db, network["Radovljica"])] == [
        ("Radovljica", 0.0), ("Šentjakob", 2.0), ("Litija", 4.0)]  # fmt: skip
    assert [n for _i, n, _km in rivers.downstream(db, network["Litija"])] == ["Litija"]


def test_a_watercourse_that_ends_in_another_is_upstream_of_it(db, network):
    assert rivers.gauges(db)["tributaries"] == 2
    rows = db.execute(
        "SELECT a.name, b.name FROM relation r JOIN entity a ON a.entity_id = r.src_id JOIN entity b ON b.entity_id = r.dst_id "
        "WHERE r.type = 'upstream_of' AND a.type = 'watercourse' ORDER BY 1"
    ).fetchall()
    assert rows == [
        ("Ljubljanica", "Sava"),
        ("Mlinščica", "Sava"),
    ]  # the Sava goes on at D: not upstream of the channel


def test_a_gauge_known_by_its_settlement_is_put_on_its_river_nearby_and_says_so(db, network):
    far = gauge(db, "Vas", "Sava", (3400, -900), quality="settlement")
    lost = gauge(db, "Druga vas", "Sava", (2500, 2600), quality="settlement")
    res = rivers.gauges(db)
    assert (res["placed"], res["placed_by_settlement"]) == (6, 1)
    assert {g["entity_id"]: g["why"] for g in res["open"]}[lost] == "no watercourse of that name within 2000 m"
    about = dict(
        db.execute(
            "SELECT b.name, r.attrs FROM relation r JOIN entity b ON b.entity_id = r.dst_id WHERE r.src_id = %s", [far]
        ).fetchall()
    )
    assert about["Sava"] == {"confidence": "derived", "position": "settlement", "distance_m": 900}
    assert about["Litija"] == {"confidence": "derived", "position": "settlement", "river_km_between": 1.1}
    before = db.execute(
        "SELECT r.attrs FROM relation r WHERE r.src_id = %s AND r.dst_id = %s", [network["Šentjakob"], far]
    ).fetchone()[0]
    assert before == {"confidence": "derived", "position": "settlement", "river_km_between": 0.9}
    exact = db.execute(
        "SELECT r.attrs FROM relation r WHERE r.src_id = %s AND r.type = 'upstream_of'", [network["Radovljica"]]
    ).fetchone()[0]
    assert exact == {"confidence": "derived", "river_km_between": 2.0}


def test_the_same_name_wins_over_a_longer_one_that_is_nearer(db, register):
    entities.sync_types(db)
    p = register.with_name("lines_20261221.zip")
    extra = ("H11", "1-8", "Mala Ljubljanica", True, [[(2100, 1500), (2100, 700)]])
    p.write_bytes(shapefile_zip([*SEGMENTS, extra]))
    rivers.load(db, p)
    between = gauge(db, "Med", "Ljubljanica", (2060, 1000))  # 40 m from the Mala Ljubljanica, 60 m from the Ljubljanica
    alone = gauge(db, "Sam", "Ljubljanica", (2250, 1000))  # only the Mala Ljubljanica within 200 m
    rivers.gauges(db)
    rows = dict(
        db.execute(
            "SELECT r.src_id, jsonb_build_array(w.name, r.attrs->>'name') FROM relation r JOIN entity w ON w.entity_id = r.dst_id "
            "WHERE r.type = 'measures'"
        ).fetchall()
    )
    assert rows == {between: ["Ljubljanica", None], alone: ["Mala Ljubljanica", "part"]}


def test_two_gauges_on_one_segment_are_in_order_along_it():
    edges = {1: (1, 2, 1000.0, "1", True), 2: (2, 3, 500.0, "1", True)}
    placed = {7: (1, 0.8), 5: (1, 0.2), 9: (2, 0.5), 6: (1, 0.2)}
    assert rivers.chain(edges, placed) == [(5, 6, 0.0), (6, 7, pytest.approx(0.6)), (7, 9, pytest.approx(0.45))]


def test_a_ring_in_the_network_ends_the_walk():
    edges = {1: (1, 2, 100.0, "1", True), 2: (2, 1, 100.0, "1", True)}
    assert rivers.chain(edges, {5: (1, 0.5)}) == []


def test_a_second_run_writes_nothing_and_a_gauge_that_moved_away_loses_its_relations(db, network):
    first = rivers.gauges(db)
    assert first["relations_written"] == 2 + 5 + 4 and first["relations_removed"] == 0
    second = rivers.gauges(db)
    assert (second["relations_written"], second["relations_removed"]) == (0, 0)
    db.execute("UPDATE entity SET geom = NULL WHERE entity_id = %s", [network["Šentjakob"]])
    third = rivers.gauges(db)
    assert third["placed"] == 4 and third["relations_removed"] == 4 and third["relations_written"] == 2
    assert [(n, km) for _i, n, km in rivers.downstream(db, network["Radovljica"])] == [
        ("Radovljica", 0.0),
        ("Litija", 4.0),
    ]


def test_a_relation_somebody_else_wrote_is_left_alone(db, network):
    db.execute(
        "INSERT INTO relation (src_id, dst_id, type, source) VALUES (%s, %s, 'upstream_of', 'manual')",
        [network["Brez"], network["Litija"]],
    )
    rivers.gauges(db)
    assert db.execute("SELECT count(*) FROM relation WHERE source = 'manual'").fetchone()[0] == 1


def test_a_newer_file_without_a_watercourse_leaves_its_entity_and_takes_its_edges(db, network, register):
    rivers.gauges(db)
    newer = register.with_name("lines_20261221.zip")
    newer.write_bytes(shapefile_zip([s for s in SEGMENTS if s[1] != "1-5"]))
    assert rivers.newest(register.parents[3]) == newer
    res = rivers.run(db, register.parents[3])
    assert (res["edges"], res["created"], res["missing"], res["placed"]) == (9, 0, 1, 4)
    assert db.execute("SELECT count(*) FROM entity WHERE type = 'watercourse'").fetchone()[0] == 3
    assert db.execute("SELECT count(*) FROM river_edge WHERE watercourse = '1-5'").fetchone()[0] == 0
    check = rivers.check(db)
    assert check == {
        "file": "lines_20261221.zip",
        "edges": 9,
        "km": 9,
        "watercourses": 3,
        "gauges_placed": 4,
        "gauge_links": 3,
    }


def test_without_a_file_the_importer_says_what_to_run(db, tmp_path):
    with pytest.raises(FileNotFoundError, match="soca_fm.ingest drsv_hidro"):
        rivers.run(db, tmp_path)
