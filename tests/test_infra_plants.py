"""Power plants and airfields of their owners' lists and of OpenStreetMap (D-144): connector ``osm``, product ``power``, and
the importer ``soca_fm.infra.plants``. The files here are hand-made and tiny; nothing asks the network."""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import hashlib
import json

import pytest

from soca_fm.infra import plants, utilities
from soca_fm.ingest import common, osm
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities, normalise

OSM = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6" generator="test">
  <node id="1" lat="46.0" lon="14.5" version="1"/><node id="2" lat="46.0" lon="14.501" version="1"/>
  <node id="3" lat="46.001" lon="14.501" version="1"/><node id="4" lat="46.001" lon="14.5" version="1"/>
  <node id="5" lat="46.1" lon="14.6" version="1">
    <tag k="power" v="generator"/><tag k="generator:source" v="solar"/><tag k="operator" v="Janez Novak s.p."/></node>
  <node id="6" lat="46.2" lon="14.6" version="1"><tag k="power" v="tower"/></node>
  <way id="7" version="1"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="1"/>
    <tag k="aeroway" v="aerodrome"/><tag k="name" v="Vzletišče Dol"/><tag k="phone" v="1"/></way>
  <way id="8" version="1"><nd ref="1"/><nd ref="2"/><nd ref="3"/></way>
  <way id="9" version="1"><nd ref="3"/><nd ref="4"/><nd ref="1"/></way>
  <relation id="10" version="1"><member type="way" ref="8" role="outer"/><member type="way" ref="9" role="outer"/>
    <tag k="power" v="plant"/><tag k="plant:source" v="solar"/><tag k="plant:output:electricity" v="105 kW"/></relation>
</osm>
"""


def test_the_extract_is_read_and_only_what_is_needed_is_kept(tmp_path, monkeypatch):
    osmium = pytest.importorskip("osmium")
    (tmp_path / "in.osm").write_text(OSM, encoding="utf-8")
    with osmium.SimpleWriter(str(tmp_path / "in.osm.pbf")) as w:
        for o in osmium.FileProcessor(str(tmp_path / "in.osm")):
            w.add(o)
    whole = (tmp_path / "in.osm.pbf").read_bytes()
    asked = []

    class Answer:
        headers = {"Last-Modified": "Tue, 22 Dec 2026 00:55:04 GMT"}
        text = hashlib.md5(whole).hexdigest() + "  slovenia-latest.osm.pbf"

        def raise_for_status(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, _n):
            return [whole[:100], whole[100:]]

    class Session:
        def head(self, url, **kw):
            return Answer()

        def get(self, url, **kw):
            asked.append(url)
            return Answer()

    monkeypatch.setattr(osm, "get_session", Session)
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    assert osm.run("power", Options(dry_run=True)) == ["power"] and not asked
    assert osm.run("power", Options()) == ["power_20261222.jsonl"]
    assert osm.run("power", Options()) == [] and len(asked) == 2  # the checksum and the file, once
    folder = tmp_path / "raw" / "osm" / "files"
    young = folder / f"power_{dt.datetime.now(dt.UTC) - dt.timedelta(days=20):%Y%m%d}.jsonl"
    keep = young.exists()
    young.touch()
    monkeypatch.setattr(osm, "get_session", lambda: pytest.fail("asked for a file that is younger than a month"))
    assert osm.run("power", Options()) == []
    monkeypatch.setattr(osm, "get_session", Session)
    if not keep:
        young.unlink()
    assert osm.run("power", Options(force=True)) == ["power_20261222.jsonl"] and len(asked) == 4
    text = (folder / "power_20261222.jsonl").read_text(encoding="utf-8")
    assert "Novak" not in text and "phone" not in text
    rows = {r["id"]: r for r in map(json.loads, text.splitlines())}
    assert sorted(rows) == ["n5", "r10", "w7"]
    for i in ("w7", "r10"):  # each corner counts once, though an outline ends where it begins
        assert (rows[i]["lon"], rows[i]["lat"]) == (14.5005, 46.0005) and 60 < rows[i]["reach"] < 75
    assert rows["r10"]["tags"]["plant:output:electricity"] == "105 kW" and rows["n5"]["reach"] == 0

    (folder / "power_20261222.jsonl").unlink()
    Answer.text = "0" * 32
    with pytest.raises(RuntimeError, match="checksum"):
        osm.run("power", Options())
    assert not list(folder.glob("power_*"))


def test_kind_power_and_name():
    k = plants.kind
    assert k({"power": "generator", "generator:source": "solar"}) == "solar"
    assert k({"power": "generator", "generator:method": "photovoltaic", "generator:source": "ruins"}) == "solar"
    assert k({"power": "generator", "generator:source": "solar", "generator:method": "thermal"}) is None
    assert k({"power": "generator", "generator:source": "diesel"}) is None and k({"power": "generator"}) is None
    assert k({"power": "plant", "plant:source": "hydro", "disused": "yes"}) is None
    assert k({"aeroway": "airstrip"}) == "airfield"
    assert k({"plant:source": "biomass", "plant:output:heat": "2 MW"}) is None  # a heating plant
    mw = plants.megawatts
    assert (
        mw({"plant:output:electricity": "105 kW"}) == 0.105 and mw({"generator:output:electricity": "2,5 MWp"}) == 2.5
    )
    assert mw({"generator:output:electricity": "yes"}) is None and mw({"plant:output:electricity": "250 W"}) is None
    name = lambda n, what="hydro": plants.own_name(n, what, {"log", "stara vas", "hubelj"})  # noqa: E731
    assert name("MHE Log") == "MHE Log" and name("HE Stara vas 2") == "HE Stara vas 2"
    assert name("MHE Novak") is None and name("hidroelektrarna") is None and name(None) is None
    assert name("Bovec", "airfield") == "Vzletišče Bovec" and name("Letališče B", "airfield") == "Letališče B"
    assert name("BIO PLINARNA, Janez Novak s.p", "biogas") is None and name("SE Šola", "solar") == "SE Šola"
    # of every small kind, not only hydropower
    for what, given in (("solar", "SE Novak"), ("solar", "Janez Novak"), ("wind", "VE Novak"), ("biogas", "Bioplinarna Novak"),
                        ("biomass", "Kmetija Novak"), ("solar", "MFE Šolar"), ("solar", "SE Javnik")):  # fmt: skip
        assert name(given, what) is None, given
    for what, given in (("solar", "SE Log 2"), ("solar", "Stara vas"), ("solar", "MFE Podjetje d.o.o."), ("solar", "OŠ Nekje"),
                        ("solar", "PGD Nekje"), ("biogas", "Bioplinarna Zadruga"), ("solar", "Kanalski Vrh 1")):  # fmt: skip
        assert name(given, what) == given


def test_the_table_is_whole():
    with plants.TABLE.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len({r["name"] for r in rows}) == len(rows)
    for r in rows:
        assert 13.3 < float(r["lon"]) < 16.7 and 45.4 < float(r["lat"]) < 46.9
        assert r["source"] in ("", *plants.PUBLISHERS) and r["position"] in ("seng", "wikidata", "plants_live", "osm")
        assert (r["type"] == "substation") == (r["position"] == "osm") == bool(r["osm"]) == bool(r["voltage_kv"])
        if r["type"] == "small_power_plant":
            assert not r["power_mw"] or float(r["power_mw"]) < plants.LARGE
        elif r["source"]:
            assert float(r["power_mw"]) >= plants.LARGE
    assert {r["type"] for r in rows} == {"power_plant", "small_power_plant", "airport", "substation"}
    assert [r["name"] for r in rows if r["likely"]] == ["RTP Kobarid"]


def solar(i, lon, lat, **tags):
    return {
        "id": i,
        "tags": {"power": "generator", "generator:source": "solar", **tags},
        "lon": lon,
        "lat": lat,
        "reach": 5,
    }


def hydro(i, lon, lat, name, reach=5):
    return {
        "id": i,
        "tags": {"power": "plant", "plant:source": "hydro", "name": name},
        "lon": lon,
        "lat": lat,
        "reach": reach,
    }


FIELDS = ("type", "name", "kind", "power_mw", "lon", "lat", "source", "position", "entity")
OWN = [
    dict(zip(FIELDS, v, strict=True))
    for v in (
        ("power_plant", "HE Velika", "hydro", "30", "14.2", "46.2", "seng", "seng", ""),
        ("small_power_plant", "HE Log", "hydro", "0.5", "14.3", "46.2", "seng", "seng", ""),
        ("power_plant", "TE X", "thermal", "", "14.4", "46.2", "", "wikidata", "eic:X"),
        ("power_plant", "TE Y", "thermal", "", "14.45", "46.2", "", "wikidata", "eic:Y"),
        ("airport", "Letališče A", "", "", "14.6", "46.2", "", "wikidata", ""),
    )
]
ROWS = [
    solar("w1", 14.5, 46.0),
    solar("w2", 14.5003, 46.0),  # 23 m away: the same roof
    solar("w3", 14.51, 46.0),
    solar("w4", 14.52, 46.0, name="SE Šola", **{"generator:output:electricity": "50 kW"}),
    solar("w5", 16.9, 46.0),  # over the border
    hydro("w6", 14.203, 46.2, "HE Velika 1"),  # 230 m from the owner's position
    hydro("w7", 14.32, 46.2, "MHE Log"),  # 1.5 km away, but the same name
    hydro("w8", 14.35, 46.0, "MHE Novak"),
    {
        "id": "w9",
        "tags": {"power": "plant", "plant:source": "gas"},
        "lon": 14.405,
        "lat": 46.2,
        "reach": 50,
    },  # a house of TE X
    {"id": "w10", "tags": {"aeroway": "aerodrome", "name": "Letališče B"}, "lon": 14.61, "lat": 46.2, "reach": 500},
    {"id": "n11", "tags": {"aeroway": "airstrip", "name": "Vzletišče C"}, "lon": 14.7, "lat": 46.2, "reach": 0},
]


def write(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


@pytest.fixture()
def land(db):
    entities.sync_types(db)
    for etype, name in (("municipality", "Občina"), ("settlement", "Dol")):
        db.execute(
            "INSERT INTO entity (type, name, geom) VALUES (%s, %s, ST_Multi(ST_MakeEnvelope(14, 45.5, 15, 46.5, 4326)))",
            [etype, name],
        )
    db.execute("INSERT INTO entity (type, name, attrs) VALUES ('power_plant', 'TE X', '{\"origin\": \"eic:X\"}')")
    db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('watercourse', 'Novak', ST_GeomFromText('POINT(14.9 46.4)', 4326))"
    )
    return db


HELD = """SELECT attrs->>'origin', type, name FROM entity WHERE type IN ('power_plant', 'small_power_plant', 'airport', 'airfield')
          AND attrs->>'origin' LIKE 'osm:%' ORDER BY 1"""


def test_the_owners_come_first(land):
    got = plants.owners(land, OWN)
    assert got == {"new": 3, "changed": 1, "not_here": 1, "places": 5}
    rows = land.execute(
        """SELECT name, type, ST_X(geom), geom_quality, attrs->'register'->'power_mw', attrs->>'origin', parent_id IS NOT NULL
             FROM entity WHERE type LIKE '%%power_plant' OR type = 'airport' ORDER BY name""",
        [],
    ).fetchall()
    assert rows == [
        ("HE Log", "small_power_plant", 14.3, "exact", 0.5, "places:HE Log", True),
        ("HE Velika", "power_plant", 14.2, "exact", 30.0, "places:HE Velika", True),
        ("Letališče A", "airport", 14.6, "exact", None, "places:Letališče A", True),
        ("TE X", "power_plant", 14.4, "exact", None, "eic:X", True),  # it was here, without a position
    ]
    assert plants.owners(land, OWN) == {"changed": 0, "not_here": 1, "places": 5}


def test_the_rest_comes_from_openstreetmap(land, tmp_path):
    plants.owners(land, OWN)
    got = plants.load(land, write(tmp_path / "power_20270101.jsonl", ROWS))
    assert (got["read"], got["plants"], got["new"], got["solar"], got["hydro"], got["airfield"]) == (11, 5, 5, 3, 1, 1)
    first = land.execute(HELD).fetchall()
    assert first == [
        ("osm:n11", "airfield", "Vzletišče C"),
        ("osm:w1", "small_power_plant", "Sončna elektrarna Dol 1"),
        ("osm:w3", "small_power_plant", "Sončna elektrarna Dol 2"),
        ("osm:w4", "small_power_plant", "SE Šola"),
        ("osm:w8", "small_power_plant", "Mala hidroelektrarna Dol"),  # not a family's name; the brook Novak is far
    ]
    assert "Novak" not in json.dumps(
        land.execute("SELECT attrs, name FROM entity WHERE attrs->>'origin' LIKE 'osm:%'").fetchall()
    )
    critical = "SELECT count(*) FROM entity e JOIN entity_type t ON t.code = e.type AND t.critical WHERE e.attrs->>'origin' LIKE 'osm:%'"
    assert land.execute(critical).fetchone() == (0,)
    assert plants.load(land, tmp_path / "power_20270101.jsonl")["skipped"]
    again = plants.load(land, tmp_path / "power_20270101.jsonl", again=True)
    assert again.get("new", 0) == again["changed"] == again["ended"] == again["missed"] == 0 and land.execute(HELD).fetchall() == first

    # the first roof was drawn anew, its neighbour stays: the same plant; a new one comes before it, one is gone
    ids = dict(land.execute("SELECT name, entity_id FROM entity WHERE attrs->>'origin' LIKE 'osm:%'").fetchall())
    later = [solar("w0", 14.53, 46.0), *(r for r in ROWS if r["id"] not in ("w1", "w8"))]
    got = plants.load(land, write(tmp_path / "power_20270401.jsonl", later))
    assert (got["new"], got["missed"], got["ended"]) == (1, 1, 0)
    now = dict(land.execute("SELECT name, entity_id FROM entity WHERE attrs->>'origin' LIKE 'osm:%'").fetchall())
    assert now.pop("Sončna elektrarna Dol 3") not in ids.values()
    assert now == ids
    # the second file without it ends it, from the date of the first; nothing is deleted (D-194)
    assert plants.load(land, write(tmp_path / "power_20270701.jsonl", later))["ended"] == 1
    ended = "SELECT name, valid_to::text FROM entity WHERE valid_to IS NOT NULL"
    assert land.execute(ended).fetchall() == [("Mala hidroelektrarna Dol", "2027-04-01")]
    # drawn again: it exists again
    assert plants.load(land, write(tmp_path / "power_20271001.jsonl", ROWS))["back"] == 1
    assert land.execute(ended).fetchall() == []


def test_a_plant_that_is_here_loses_a_name_that_is_no_longer_kept(land, tmp_path):
    """The file did not change, only what we take from it: the same plants, and the site finds none by the old name."""
    rows = [solar("w1", 14.5, 46.0, name="SE Novak"), solar("w3", 14.51, 46.0), solar("w4", 14.52, 46.0, name="SE Šola")]
    path = write(tmp_path / "power_20270101.jsonl", rows)
    plants.load(land, path)
    ids = dict(land.execute("SELECT attrs->>'origin', entity_id FROM entity WHERE attrs->>'origin' LIKE 'osm:%'").fetchall())
    land.execute("UPDATE entity SET name = 'SE Novak', attrs = jsonb_set(attrs, '{register,named}', 'true') WHERE entity_id = %s", [ids["osm:w1"]])
    got = plants.load(land, path, again=True)
    assert got["changed"] == 1 and got.get("new", 0) == got["ended"] == got["missed"] == 0
    held = land.execute(HELD).fetchall()
    assert [r[0] for r in held] == ["osm:w1", "osm:w3", "osm:w4"] and held[2][2] == "SE Šola"
    assert all(r[2].startswith("Sončna elektrarna Dol") for r in held[:2]) and held[0][2] != held[1][2]
    assert ids == dict(land.execute("SELECT attrs->>'origin', entity_id FROM entity WHERE attrs->>'origin' LIKE 'osm:%'").fetchall())
    assert plants.load(land, path, again=True)["changed"] == 0


def test_a_plant_that_a_better_source_now_has_is_ended_at_once(land, tmp_path):
    plants.load(land, write(tmp_path / "power_20270101.jsonl", ROWS))
    land.execute(
        """INSERT INTO entity (type, name, geom, attrs) SELECT 'power_plant', 'MHE', geom,
               '{"origin": "gurs_kgi:1", "register": {"kind": "hydro"}}' FROM entity WHERE attrs->>'origin' = 'osm:w8'"""
    )
    got = plants.load(land, write(tmp_path / "power_20270401.jsonl", ROWS))
    assert (got["ended"], got["missed"]) == (1, 0)


def test_a_plant_of_a_better_source_gets_the_power_of_openstreetmap(land, tmp_path):
    """D-166: with its source, never over a power we have, from the nearest of its kind, and it survives the registers."""
    from soca_fm.auth.access import Access
    from soca_fm.store.queries import registry

    def dam(name, lon, **register):
        return land.execute(
            "INSERT INTO entity (type, name, geom, attrs) VALUES ('power_plant', %s, ST_SetSRID(ST_MakePoint(%s, 46.3), 4326), %s) RETURNING entity_id",
            [name, lon, json.dumps({"origin": f"gurs_kgi:{name}", "register": {"kind": "hydro", "source": "gurs_kgi", **register}})],
        ).fetchone()[0]  # fmt: skip

    def drawn(i, lon, name, power):
        r = hydro(i, lon, 46.3, name)
        return r | {"tags": r["tags"] | {"plant:output:electricity": power}}

    fala, silent, known = dam("HE Fala", 14.1), dam("HE Tiha", 14.2), dam("HE Znana", 14.3, power_mw=30.0)
    lone, steam = dam("HE Sama", 14.4), dam("TE Para", 14.5, kind="thermal")
    rows = [
        drawn("w1", 14.104, "HE Fala", "58 MW"),  # 310 m away
        drawn("w2", 14.101, "mHE Fala", "0,9 MW"),  # nearer: the small one at the dam is not lost sight of
        drawn("w3", 14.2, "HE Tiha", "yes"),
        drawn("w4", 14.203, "mHE Tiha", "20 kW"),  # another plant's power is not taken
        drawn("w5", 14.3, "HE Znana", "31 MW"),
        drawn("w6", 14.41, "HE Daleč", "5 MW"),  # 770 m
        {"id": "w7", "tags": {"power": "plant", "plant:source": "gas", "plant:output:electricity": "9 MW"}, "lon": 14.5, "lat": 46.3, "reach": 5},
    ]  # fmt: skip

    def held():
        found = {i: registry.entity(land, Access.anonymous(), i) for i in (fala, silent, known, lone, steam)}
        return {f["name"]: (f["power_mw"], f["power_source"]) for f in found.values()}

    want = {
        "HE Fala": (0.9, "OpenStreetMap"),
        "HE Tiha": (None, None),
        "HE Znana": (30.0, "gurs_kgi"),
        "HE Sama": (None, None),
        "TE Para": (None, None),
    }
    first = write(tmp_path / "power_20270101.jsonl", rows)
    assert plants.load(land, first)["power_passed_on"] == 1 and held() == want
    assert plants.load(land, first, again=True)["power_passed_on"] == 0

    # an import of the register writes attrs.register anew: the power stays; one of its own goes before it
    renew = "UPDATE entity SET attrs = attrs || jsonb_build_object('register', attrs->'register' || %s::jsonb) WHERE entity_id = %s"
    land.execute(renew, ['{"objects": 2}', fala])
    assert held() == want
    land.execute(renew, ['{"power_mw": 58, "publisher": "Owner"}', fala])
    assert held()["HE Fala"] == (58.0, "Owner")
    assert plants.load(land, first, again=True)["power_passed_on"] == 1  # it is not kept beside the own one
    assert held()["HE Fala"] == (58.0, "Owner")

    # the other way round: a power gone from the drawing goes here too
    land.execute(
        'UPDATE entity SET attrs = attrs || \'{"power": {"mw": 7, "source": "osm"}}\' WHERE entity_id = %s', [lone]
    )
    assert held()["HE Sama"] == (7.0, "OpenStreetMap")
    plants.load(land, first, again=True)
    assert held()["HE Sama"] == (None, None)


def test_krsko_and_sostanj_have_the_power_of_entsoe(land):
    land.execute(
        "INSERT INTO entity (type, name, geom, attrs) VALUES ('power_plant', 'Nuclear power plant Krško', "
        'ST_SetSRID(ST_MakePoint(15.5159, 45.9382), 4326), \'{"origin": "plants_live:nek"}\')'
    )
    plants.owners(land)
    got = land.execute(
        "SELECT name, ST_X(geom), attrs->'register'->'power_mw', attrs->'register'->>'publisher' FROM entity "
        "WHERE attrs->>'origin' = 'plants_live:nek'"
    ).fetchall()
    assert got == [("Nuclear power plant Krško", 15.5159, 696.0, "ENTSO-E Transparency Platform")]


def test_a_file_that_lost_many_places_is_refused(land, tmp_path):
    many = [solar(f"w{i}", 14.1 + i / 50, 46.0) for i in range(20)]
    assert plants.load(land, write(tmp_path / "power_20270101.jsonl", many))["plants"] == 20
    with pytest.raises(ValueError, match="lacks 10 of the 20"):
        plants.load(land, write(tmp_path / "power_20270401.jsonl", many[:10]))
    with pytest.raises(FileNotFoundError):
        plants.run(land, tmp_path)


def test_airports_have_the_names_people_know():
    assert utilities.AIRPORTS["Letališče Orehova vas"].endswith("Maribor") and len(utilities.AIRPORTS) == 3


@pytest.mark.parametrize("key", [k for k in entities.KEPT_ATTRS if k != "locked"])  # a locked entity is left whole
def test_what_others_wrote_survives_the_update_of_the_registry(db, key):
    """D-166: OpenStreetMap's power of a plant that a feed brought was gone after the next sync of that feed."""
    assert {"register", "power"} <= set(entities.KEPT_ATTRS)  # what the importers of ``infra`` write
    entities.sync_types(db)
    place = normalise.Place("power_plant", "plants_live", "he_fala", "HE Fala", None, 46.548, 15.449, "exact")
    entities.apply(db, entities.clusters([place]))
    said = {"mw": 58, "source": "osm"}
    db.execute("UPDATE entity SET attrs = attrs || jsonb_build_object(%s::text, %s::jsonb)", [key, json.dumps(said)])
    entities.apply(db, entities.clusters([dataclasses.replace(place, name="HE Fala 2")]))  # something else changed
    got = db.execute("SELECT name, attrs->%s, attrs->>'origin' FROM entity WHERE type = 'power_plant'", [key]).fetchall()
    assert got == [("HE Fala 2", said, "plants_live:he_fala")]


def test_a_substation_of_the_table_is_tied_to_the_lines_of_its_voltage(land):
    """The yard of HE Formin: a line of 400 kV passes 150 m from it and does not end there (D-147)."""
    row = dict.fromkeys(OWN[0], "") | {"type": "substation", "name": "RP A", "lon": "14.5", "lat": "46.0"}
    row |= {"position": "osm", "voltage_kv": "110", "likely": "", "osm": "w7"}
    for name, kv, lat in (("A-B", 110, 46.0005), ("C-D", 400, 46.001), ("E-F", 110, 46.01)):
        land.execute(
            "INSERT INTO entity (type, name, geom, attrs) VALUES ('power_line', %s, "
            "ST_SetSRID(ST_MakeLine(ST_MakePoint(14.4, %s), ST_MakePoint(14.6, %s)), 4326), %s)",
            [name, lat, lat, json.dumps({"register": {"voltage_kv": kv}})],
        )
    # a station of the cadastre says nothing of its voltages: as before, every line near it counts
    land.execute(
        "INSERT INTO entity (type, name, geom, attrs) VALUES ('substation', 'RTP K', "
        "ST_SetSRID(ST_MakePoint(14.45, 46.0), 4326), '{\"register\": {}}')"
    )
    assert plants.owners(land, [row])["new"] == 1 and utilities.connect(land) == 3
    ties = land.execute(
        "SELECT s.name, l.name FROM relation r JOIN entity l ON l.entity_id = r.src_id JOIN entity s ON s.entity_id = r.dst_id "
        "WHERE r.type = 'connects' ORDER BY 1, 2"
    ).fetchall()
    assert ties == [("RP A", "A-B"), ("RTP K", "A-B"), ("RTP K", "C-D")]
    got = land.execute("SELECT attrs FROM entity WHERE name = 'RP A'").fetchone()[0]
    assert got["origin"] == "osm:w7" and got["register"]["voltage_kv"] == [110] and "likely" not in got["register"]
    assert plants.owners(land, [row])["changed"] == 0 and utilities.connect(land) == 0
