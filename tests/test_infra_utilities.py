"""Plan 12, B7 and parts of B4: power, gas, wastewater and airports of the GURS cadastre of public
infrastructure (importer ``soca_fm.infra.utilities``), from hand-made GeoPackages."""

from __future__ import annotations

import sqlite3
import struct
import zipfile

import pytest

from soca_fm.infra import utilities
from soca_fm.registry import entities

X0, Y0 = 460000.0, 100000.0
RTP, AREA = utilities.RTP, "Območje objekta elektro energetske infrastrukture"
KINDS = {1: "Nadzemni vod - daljnovod", 2: "Kablovod - podzemni kabelski vod", 3: RTP, 4: AREA,
         5: "Polizolirani nadzemni vod - daljnovod", 6: "Kabelski nadzemni vod - daljnovod",
         10: "Plinovod", 11: utilities.BORDER, 12: "Kompresorska postaja", 13: "Merilno regulatorska postaja",
         20: "Čistilna naprava za komunalno odpadno vodo", 30: "Območje letališča"}  # fmt: skip
ATR1 = {0: "Ni podatka", 1: utilities.RTP_AREA, 2: utilities.HYDRO_AREA, 3: "območje termoelektrarne"}
ATR2 = {0: "Ni podatka", 1: "110 kV", 4: "400 kV", 9: "20 kV"}


def wkb(shape) -> bytes:
    """A point, a line (list of points) or a square ((x, y), side) as WKB."""
    if isinstance(shape, list):
        return struct.pack("<BII", 1, 2, len(shape)) + b"".join(struct.pack("<2d", X0 + x, Y0 + y) for x, y in shape)
    if isinstance(shape[0], tuple):
        (x, y), a = shape
        ring = [(x, y), (x + a, y), (x + a, y + a), (x, y + a), (x, y)]
        return struct.pack("<BIII", 1, 3, 1, 5) + b"".join(struct.pack("<2d", X0 + p, Y0 + q) for p, q in ring)
    return struct.pack("<BI2d", 1, 1, X0 + shape[0], Y0 + shape[1])


def layer(folder, name, parts, runs=None, date="20261219"):
    """``parts``: {part: [(EID, kind, ATR1, ATR2, abandoned, name, shape)]}; ``runs``: {EID: registration number}."""
    path = folder / "raw" / "gurs_kgi" / "files" / f"{name}_{date}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = runs or {}
    with zipfile.ZipFile(path, "w") as z:
        for code_list, table in (("GJI_VRSTE_OBJEKTOV", KINDS), ("GJI_ATR1", ATR1), ("GJI_ATR2", ATR2)):
            z.writestr(
                f"sifranti/{code_list}.CSV", "\ufeffid,nazivSl\n" + "".join(f"{i},{n}\n" for i, n in table.items())
            )
        numbers = sorted(set(runs.values()))
        z.writestr("KGI_SLO_udelezenci_upr_izv_x.csv",
                   "UDELEZENEC_ID,MATICNA\n" + "".join(f"{i},{m}\n" for i, m in enumerate(numbers)))  # fmt: skip
        for part, eid_col in utilities.PARTS.items():
            rows = parts.get(part, [])
            z.writestr(f"KGI_SLO_upravljavci_izvajalci_x_{part}_x.csv",
                       f"UDELEZENEC_ID,{eid_col}\n" + "".join(f"{numbers.index(runs[r[0]])},{r[0]}\n" for r in rows if r[0] in runs))  # fmt: skip
            gpkg = folder / f"KGI_SLO_GJI_{part}_x.gpkg"
            con = sqlite3.connect(gpkg)
            con.execute("CREATE TABLE gpkg_geometry_columns (table_name, srs_id)")
            con.execute("INSERT INTO gpkg_geometry_columns VALUES ('T', 3794)")
            con.execute(
                f"CREATE TABLE T ({eid_col}, GJI_VRSTA_OBJEKTA_ID, GJI_ATR1_ID, GJI_ATR2_ID, GJI_OPUSCENOST_ID, OPIS, GEOM)"
            )
            for *head, shape in rows:
                con.execute(
                    "INSERT INTO T VALUES (?,?,?,?,?,?,?)",
                    [*head, b"GP\x00\x01" + struct.pack("<i", 3794) + wkb(shape)],
                )
            con.commit()
            con.close()
            z.write(gpkg, gpkg.name)
            gpkg.unlink()
    return path


POWER = {
    "poligoni": [
        ("S1", 3, 0, 0, 1, "RTP Kleee", ((0, 0), 80)),  # named, at the end of the line
        ("S2", 4, 1, 0, 1, "OBMOČJE RTP", ((100, 0), 40)),  # the same station, 20 m away
        ("S3", 3, 0, 0, 1, "RTP 35/10 kV Vas", ((0, 5000), 50)),  # no line of 110 kV near it
        ("S4", 3, 0, 0, 1, None, ((20000, 0), 50)),
        ("H1", 4, 2, 0, 1, "he Reka", ((30000, 0), 100)),
        ("T1", 4, 3, 0, 1, "KINETA", ((40000, 0), 100)),
    ],
    "tocke": [("P1", 3, 0, 0, 1, "JAŠEK", (10000, 0)), ("P2", 3, 0, 0, 1, "RTP 110/20 kV Gora", (0, 9000))],
    "linije": [
        ("L1", 1, 0, 4, 1, "Kleče-Divača(SM1)", [(50, 90), (10000, 90)]),
        ("L2", 1, 0, 4, 1, "Kleče - Divača (SM2)", [(10000, 90), (20010, 60)]),
        ("L3", 1, 0, 1, 1, None, [(0, 20000), (3000, 20000)]),
        ("L4", 1, 0, 1, 1, "110 kV daljnovod", [(3000, 20000), (6000, 20000)]),  # says only what it is
        ("L5", 1, 0, 1, 1, None, [(0, 30000), (50, 30000)]),  # a stub
        ("L6", 2, 0, 4, 1, "A-B", [(0, 40000), (900, 40000)]),  # there is no underground 400 kV
        ("L7", 1, 0, 9, 1, "C-D", [(0, 50000), (900, 50000)]),  # distribution
        ("L8", 1, 0, 1, 2, "E-F", [(0, 60000), (900, 60000)]),  # abandoned
    ],
}
GAS = {
    "poligoni": [
        ("G1", 11, 0, 0, 1, "MMRP CERŠAK", ((0, 0), 30)),
        ("G2", 13, 0, 0, 1, "MRP LAŠKO", ((9000, 0), 10)),
        ("G3", 13, 0, 0, 1, "MRP MESTO", ((12000, 0), 10)),  # a distributor's
    ],
    "linije": [
        ("N1", 10, 0, 0, 1, "M1", [(0, 0), (5000, 0)]),
        ("N2", 10, 0, 0, 1, "M1", [(5000, 0), (9000, 0)]),
        ("N3", 10, 0, 0, 1, "ulica", [(0, 100), (500, 100)]),
    ],
}
GAS_RUNS = {"G1": "111", "G2": "111", "G3": "222", "N1": "111", "N2": "111", "N3": "222"}


@pytest.fixture
def ready(db, tmp_path):
    entities.sync_types(db)
    return db, tmp_path


def named(db, etype):
    return dict(db.execute("SELECT name, attrs->'register' FROM entity WHERE type = %s", [etype]).fetchall())


def test_names_are_made_readable_and_generic_ones_are_not_names():
    assert utilities.clean("ČN Miklav\x9e") == "ČN Miklavž"
    assert utilities.clean("he Fala") == "HE Fala" and utilities.clean(" ") is None
    assert utilities.line_name("Šoštanj-Podlog(SM3)") == "Šoštanj-Podlog"
    assert utilities.line_name("Raee-Slovenska Bistrica(SM 4*") == "Rače-Slovenska Bistrica"
    for generic in ("110 kV kablovod", "ODSEK 1 D-60", "KBV", None):
        assert utilities.line_name(generic) is None


def test_a_line_is_the_same_whichever_way_it_is_written():
    assert utilities.ends("DV 2x400 kV Bericevo-Krsko") == utilities.ends("krsko_bericevo") == {"bericevo", "krsko"}
    assert utilities.ends("Zagreb-Krško") == utilities.ends("tumbri_krsko")
    assert utilities.ends("Kleče-Okroglo I") != utilities.ends("Kleče-Okroglo II")


def test_power_keeps_the_transmission_grid_and_what_it_joins(ready):
    db, tmp = ready
    db.execute("INSERT INTO source (name, title, domain) VALUES ('eles', 'ELES', 'energy') ON CONFLICT DO NOTHING")
    for slug in ("400_kv_klece_divaca", "400_kv_klece_divaca_ii", "400_kv_maribor_krsko"):
        db.execute(
            "INSERT INTO series (key, source_id) SELECT 'eles:line_flow:' || %s, source_id FROM source WHERE name = 'eles'",
            [slug],
        )
    layer(tmp, "power", POWER)
    done = utilities.run(db, tmp)[0]
    assert (done["substation"], done["power_line"], done["power_plant"]) == (3, 2, 1)
    stations = named(db, "substation")
    assert set(stations) == {"RTP Kleče", "RTP 110/20 kV Gora", "RTP"}
    assert stations["RTP Kleče"]["objects"] == 2 and stations["RTP"]["unnamed"] is True
    lines = named(db, "power_line")
    assert lines["Kleče-Divača"]["voltage_kv"] == 400 and lines["Kleče-Divača"]["length_km"] == pytest.approx(
        19.96, abs=0.01
    )
    assert lines["Vod 110 kV"]["objects"] == 2 and "open data" in lines["Vod 110 kV"]["completeness"]
    joined = db.execute(
        "SELECT l.name, s.name, r.attrs->>'confidence' FROM relation r JOIN entity l ON l.entity_id = r.src_id "
        "JOIN entity s ON s.entity_id = r.dst_id WHERE r.type = 'connects' ORDER BY 2"
    ).fetchall()
    assert joined == [("Kleče-Divača", "RTP", "derived"), ("Kleče-Divača", "RTP Kleče", "derived")]
    assert done["eles_lines"] == 2  # both circuits have the one geometry
    assert set(named(db, "power_plant")) == {"HE Reka"}


def test_a_second_run_writes_nothing_and_a_new_file_finds_its_entities(ready):
    db, tmp = ready
    layer(tmp, "power", POWER)
    utilities.run(db, tmp)
    before = db.execute("SELECT count(*), max(entity_id) FROM entity").fetchone()
    assert utilities.run(db, tmp)[0]["skipped"] is True
    again = utilities.run(db, tmp, again=True)[0]
    assert (again["created"], again["updated"], again["adopted"]) == (0, 0, 0)
    changed = {**POWER, "poligoni": [("S1", 3, 0, 0, 1, "RTP Kleče nova", ((0, 0), 80)), *POWER["poligoni"][1:]]}
    layer(tmp, "power", changed, date="20270101")
    newer = utilities.run(db, tmp)[0]
    assert (newer["created"], newer["updated"]) == (0, 1)
    assert db.execute("SELECT count(*), max(entity_id) FROM entity").fetchone() == before


def test_a_plant_of_another_source_is_not_made_twice_and_keeps_its_name(ready):
    db, tmp = ready
    db.execute(
        """INSERT INTO entity (type, name, geom, geom_quality, attrs)
           SELECT 'power_plant', n, ST_Transform(ST_SetSRID(ST_MakePoint(%s + dx, %s), 3794), 4326), 'exact', '{"origin": "plants_live:x"}'
             FROM (VALUES ('HE Reka (kanal)', 300), ('Jez Reka', 900)) v(n, dx)""",
        [X0 + 30000, Y0],  # fmt: skip
    )
    layer(tmp, "power", POWER)
    assert utilities.run(db, tmp)[0]["adopted"] == 1
    plants = named(db, "power_plant")
    assert plants["HE Reka (kanal)"]["kind"] == "hydro" and plants["Jez Reka"] is None and len(plants) == 2


def test_gas_is_what_the_operator_of_the_border_stations_runs(ready):
    db, tmp = ready
    layer(tmp, "gas", GAS, GAS_RUNS)
    done = utilities.run(db, tmp)[0]
    assert (done["gas_point"], done["gas_pipeline"]) == (2, 1)
    assert {n: a["kind"] for n, a in named(db, "gas_point").items()} == {
        "MMRP CERŠAK": "border",
        "MRP LAŠKO": "metering-regulation",
    }
    assert named(db, "gas_pipeline")["M1"]["length_km"] == 9
    no_border = {**GAS, "poligoni": GAS["poligoni"][1:]}
    layer(tmp, "gas", no_border, GAS_RUNS, date="20270201")
    with pytest.raises(ValueError, match="0 operators"):
        utilities.run(db, tmp)


def test_an_unnamed_installation_is_called_after_its_settlement(ready):
    db, tmp = ready
    db.execute(
        "INSERT INTO entity (type, name, geom) SELECT t, n, ST_Transform(ST_MakeEnvelope(%s, %s, %s, %s, 3794), 4326) "
        "FROM (VALUES ('settlement', 'Dol'), ('municipality', 'Občina Dol')) v(t, n)",
        [X0 - 500, Y0 - 500, X0 + 500, Y0 + 500],  # fmt: skip
    )
    rows = [
        ("W1", 20, 0, 0, 1, "ČISTILNA NAPRAVA", ((0, 0), 30)),
        ("W2", 20, 0, 0, 1, "primarni usedalnik", ((50, 0), 10)),
        ("W3", 20, 0, 0, 1, "ČN Osp", ((9000, 0), 30)),
        ("W4", 20, 0, 0, 1, "LOVILEC LAHKIH TEKOČIN", ((200, 200), 5)),
    ]
    layer(tmp, "sewage", {"poligoni": rows})
    layer(tmp, "airports", {"poligoni": [("A1", 30, 0, 0, 1, None, ((0, 0), 300))]})
    assert [d["layer"] for d in utilities.run(db, tmp)] == ["sewage", "airports"]
    assert set(named(db, "wastewater_plant")) == {"Čistilna naprava Dol", "ČN Osp"}
    assert set(named(db, "airport")) == {"Letališče Dol"}
    parent = db.execute(
        "SELECT p.name FROM entity e JOIN entity p ON p.entity_id = e.parent_id WHERE e.type = 'airport'"
    ).fetchone()
    assert parent == ("Občina Dol",)
    got = utilities.check(db)
    assert got["entities"]["wastewater_plant"] == {"n": 2, "unnamed": 1}


def test_nothing_on_disk_says_what_to_download(ready):
    db, tmp = ready
    with pytest.raises(FileNotFoundError, match="gurs_kgi --layers power,gas"):
        utilities.run(db, tmp)


def test_the_registry_gives_a_flow_series_to_its_line_and_keeps_it_there(db):
    """ELES's metadata names no line, so without the code of the importer the series is the country's."""
    entities.sync_types(db)
    ids = [
        db.execute("INSERT INTO entity (type, name) VALUES (%s, %s) RETURNING entity_id", row).fetchone()[0]
        for row in (("country", "Slovenia"), ("power_line", "Beričevo-Podlog"))
    ]
    db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'iso3166', 'SI')", [ids[0]])
    db.execute(
        "INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'eles_line', '400_kv_bericevo_podlog')", [ids[1]]
    )
    from soca_fm.registry import series

    keys = ("eles:line_flow:400_kv_bericevo_podlog", "eles:line_flow:400_kv_maribor_krsko")
    normals = series.normalised("eles", [{"series_id": k, "variable": "line_flow", "unit": "MW"} for k in keys])
    series.sync(db, "eles", normals)
    assert series.sync(db, "eles", normals) == 0
    assert dict(db.execute("SELECT key, entity_id FROM series").fetchall()) == {keys[0]: ids[1], keys[1]: ids[0]}


def test_the_registry_gives_the_production_of_one_plant_to_the_plant(db):
    """ELES publishes Krško's production among its national figures; it is not Slovenia's production."""
    entities.sync_types(db)
    ids = [
        db.execute("INSERT INTO entity (type, name) VALUES (%s, %s) RETURNING entity_id", row).fetchone()[0]
        for row in (("country", "Slovenia"), ("power_plant", "Nuclear power plant Krško"))
    ]
    db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'iso3166', 'SI')", [ids[0]])
    from soca_fm.registry import series

    keys = ("eles:si:production_nuclear_nek", "eles:si:production_hydro")
    normals = series.normalised("eles", [{"series_id": k, "variable": k.split(":")[-1], "unit": "MW"} for k in keys])
    series.sync(db, "eles", normals)  # the plant is not known yet: the country's, as before
    assert set(dict(db.execute("SELECT key, entity_id FROM series").fetchall()).values()) == {ids[0]}
    db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'plants_live', 'nek')", [ids[1]])
    series.sync(db, "eles", normals)
    assert dict(db.execute("SELECT key, entity_id FROM series").fetchall()) == {keys[0]: ids[1], keys[1]: ids[0]}


def test_a_station_of_a_distribution_company_needs_no_name(ready):
    """Four of the five companies register a station as one point called "0" or "Razdelilna trans.postaja"."""
    db, tmp = ready
    points = [
        ("P1", 3, 0, 0, 1, "Razdelilna trans.postaja", (0, 100)),  # beside a line of 110 kV
        ("P2", 3, 0, 0, 1, "0", (0, 9000)),  # of a lower voltage: no such line near it
        ("P3", 3, 0, 0, 1, None, (5000, 100)),  # the transmission operator's: a pole or a manhole
    ]
    lines = [("L1", 1, 0, 1, 1, "Vas-Gora", [(0, 0), (9000, 0)])]
    path = layer(tmp, "power", {"tocke": points, "linije": lines}, {"P1": "5223067", "P2": "5231698", "P3": "5427223"})
    assert utilities.load(db, path, "power")["substation"] == 1
    register = named(db, "substation")["RTP"]
    assert register["operators"] == ["Elektro Celje"] and register["unnamed"] is True
