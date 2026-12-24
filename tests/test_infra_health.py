"""Plan 12, register B4 (health and care): RIZDDZ, the register of providers of health care
(connector ``zzzs_rizddz``), placed with GURS's register of addresses (connector ``gurs_rn``),
importer ``soca_fm.infra.health``. The files here are hand-made and tiny.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from soca_fm.infra import health
from soca_fm.ingest import common, gurs_rn, jgp, zzzs_rizddz
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities

# (code, location, basic, superior, name, street, post, municipality, kind, status)
PROVIDERS = [
    ("4071", "0", "4071", None, "SB JESENICE", "CESTA MARŠALA TITA 112", "4270 JESENICE", "41", "3", "1"),
    ("4071", "1", "4071", None, "SB JESENICE", "CESTA MARŠALA TITA 112", "4270 JESENICE", "41", "3", "1"),
    ("50003", "0", "50003", "6001", "INTERNA KLINIKA", "ZALOŠKA CESTA 7", "1000 LJUBLJANA", "61", "13", "1"),
    ("50018", "0", "50018", "6001", "UKC LJUBLJANA", "ZALOŠKA CESTA 2", "1000 LJUBLJANA", "61", "13", "1"),
    ("50021", "0", "50021", "6001", "UKC LJUBLJANA", "ZALOŠKA CESTA 7", "1000 LJUBLJANA", "61", "13", "1"),
    (
        "10741",
        "0",
        "10741",
        None,
        "ZAVOD RS ZA TRANSFUZIJSKO MEDICINO",
        "ŠLAJMERJEVA ULICA 6",
        "1000 LJUBLJANA",
        "61",
        "13",
        "1",
    ),
    (
        "24130",
        "0",
        "24130",
        None,
        "KIRURŠKI SANATORIJ D.O.O.",
        "ROŽNA DOLINA, CESTA IV 45",
        "1000 LJUBLJANA",
        "61",
        "4",
        "2",
    ),
    ("5011", "0", "5011", None, "ZDRAVSTVENI DOM LJUBLJANA", "METELKOVA ULICA 9", "1000 LJUBLJANA", "61", "1", "1"),
    ("5011", "3", "5011", None, "ZD LJUBLJANA ŠIŠKA", "DERČEVA UL. 5", "1000 LJUBLJANA", "61", "1", "1"),
    ("777", "0", "777", None, "AMBULANTA NOVAK", "METELKOVA ULICA 9", "1000 LJUBLJANA", "61", "1", "3"),
    ("10961", "4", "10961", None, "LEKARNA LJUBLJANA", "JURČIČEVA 3", "1000 LJUBLJANA", "61", "5", "1"),
    ("900", "0", "900", None, "DOM STAREJŠIH TOPOLŠICA", "TOPOLŠICA 1", "3326 TOPOLŠICA", "126", "7", "1"),
    ("901", "0", "901", None, "DOM NA VASI", "ZGORNJA VAS NN", "3326 TOPOLŠICA", "126", "7", "1"),
    ("902", "0", "902", None, "ZASEBNA SPECIALISTKA", "ZALOŠKA CESTA 2", "1000 LJUBLJANA", "61", "2", "3"),
]
ENDED = ("4072", "0", "4072", None, "STARA BOLNIŠNICA", "CESTA 1", "4270 JESENICE", "41", "3", "1")
# (street, settlement, post, municipality, number, letter, E, N)
ADDRESSES = [
    ("Cesta maršala Tita", "Jesenice", "4270", "41", "112", "", 430000.0, 150000.0),
    ("Zaloška cesta", "Ljubljana", "1000", "61", "2", "", 463000.0, 101000.0),
    ("Zaloška cesta", "Ljubljana", "1000", "61", "7", "", 463100.0, 101000.0),
    ("Rožna dolina cesta IV", "Ljubljana", "1000", "61", "45", "", 460000.0, 100000.0),
    ("Metelkova ulica", "Ljubljana", "1000", "61", "9", "", 462000.0, 101500.0),
    ("Derčeva ulica", "Ljubljana", "1000", "61", "5", "", 459000.0, 102000.0),
    ("Jurčičeva ulica", "Ljubljana", "1000", "61", "3", "", 462500.0, 100500.0),
    ("", "Topolšica", "3326", "126", "1", "", 505000.0, 140000.0),
    ("", "Topolšica", "3326", "126", "3", "", 505200.0, 140200.0),
    ("", "Zgornja vas", "3326", "126", "4", "", 506000.0, 141000.0),
    ("Šlajmerjeva ulica", "Ljubljana", "1000", "61", "6", "", 462800.0, 100800.0),
]


def provider_xml(p, ended: bool = False) -> str:
    code, loc, basic, sup, name, street, post, mun, kind, status = p
    above = f"<SifraIVZNadrejeni>{sup}</SifraIVZNadrejeni>" if sup else ""
    return (
        f"<IVZIzvajalec><SifraIVZIzvajalca>{code}</SifraIVZIzvajalca><SifraLokacije>{loc}</SifraLokacije>"
        f"<OrganizacijskaStruktura>{above}<SifraIVZOsnovni>{basic}</SifraIVZOsnovni></OrganizacijskaStruktura>"
        f"<NazivInNaslov><NazivOrganizacijskeEnote>{name}</NazivOrganizacijskeEnote>"
        f"<UlicaOrganizacijskeEnote>{street}</UlicaOrganizacijskeEnote><PostaOrganizacijskeEnote>{post}</PostaOrganizacijskeEnote></NazivInNaslov>"
        f"<PravniStatus><PravniStatusSifra>{status}</PravniStatusSifra><PravniStatusOpis>{'JAVNI ZAVOD' if status == '1' else 'ZASEBNO'}</PravniStatusOpis></PravniStatus>"
        f"<TipIzvajalca><TipIzvajalcaSifra>{kind}</TipIzvajalcaSifra><TipIzvajalcaOpis>TIP {kind}</TipIzvajalcaOpis></TipIzvajalca>"
        f"<Obcina><ObcinaSifra>{mun}</ObcinaSifra></Obcina>"
        + ("<VeljaDo>2020-01-01</VeljaDo>" if ended else "")
        + "</IVZIzvajalec>"
    )


def register_zip(providers=PROVIDERS) -> bytes:
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Bpi xmlns="http://zzzs.si/b2b/bpi">'
           + "".join(map(provider_xml, providers)) + provider_xml(ENDED, ended=True) + "</Bpi>")  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("BPI.XML", xml)
    return out.getvalue()


def addresses_zip(rows=ADDRESSES) -> bytes:
    head = "EID_HISNA_STEVILKA,ULICA_NAZIV,NASELJE_NAZIV,POSTNI_OKOLIS_SIFRA,OBCINA_SIFRA,HS_STEVILKA,HS_DODATEK,ST_STANOVANJA,E,N\n"
    lines = [f"{i},{s},{t},{p},{m},{n},{x},,{e},{nn}\n" for i, (s, t, p, m, n, x, e, nn) in enumerate(rows)]
    lines.append(
        f"0,{rows[0][0]},{rows[0][1]},{rows[0][2]},{rows[0][3]},{rows[0][4]},,2,1,1\n"
    )  # a flat: the house counts once
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("RN_SLO_NASLOVI_register_naslovov_20261219.csv", "\ufeff" + head + "".join(lines))
    return out.getvalue()


@pytest.fixture
def files(tmp_path) -> Path:
    for source, name, data in (("zzzs_rizddz", "rizddz_20261220.zip", register_zip()),
                               ("gurs_rn", "addresses_20261219.zip", addresses_zip())):  # fmt: skip
        p = tmp_path / "raw" / source / "files" / name
        p.parent.mkdir(parents=True)
        p.write_bytes(data)
    return tmp_path


def municipalities(db) -> dict[str, int]:
    out = {}
    for code, name in (("41", "Jesenice"), ("61", "Ljubljana"), ("126", "Šoštanj")):
        eid = db.execute(
            "INSERT INTO entity (type, name) VALUES ('municipality', %s) RETURNING entity_id", [name]
        ).fetchone()[0]
        db.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'gurs_obcina', %s)", [eid, code])
        out[code] = eid
    return out


# ------------------------------------------------------------------ reading
def test_an_address_is_split_into_names_number_and_letter():
    assert health.split_address("RAKIČAN, UL DR. VRBNJAKA 6") == (
        ["ULICA DR VRBNJAKA", "RAKIČAN ULICA DR VRBNJAKA"],
        "6",
        "",
    )
    assert health.split_address("ULICA PADLIH BORCEV 13 A") == (["ULICA PADLIH BORCEV"], "13", "A")
    assert health.split_address("OBALA 112, LUCIJA") == (["OBALA"], "112", "")
    assert health.split_address("CESTA 27. APRILA 31") == (["CESTA 27 APRILA"], "31", "")
    assert health.split_address("KOČEVJE") is None


def test_the_register_keeps_what_is_valid_now_and_of_a_known_kind(files):
    rows = health.read_register(files / "raw/zzzs_rizddz/files/rizddz_20261220.zip")
    assert {r.code for r in rows} == {p[0] for p in PROVIDERS} - {"902"}  # ended and specialist rows are out
    ukc = next(r for r in rows if r.code == "50003")
    assert (ukc.institution, ukc.kind, ukc.status, ukc.municipality) == ("6001", "13", "1", "61")


def test_institutions_and_locations_become_places(files):
    found = {
        (p.type, p.code): p
        for p in health.places(health.read_register(files / "raw/zzzs_rizddz/files/rizddz_20261220.zip"))
    }
    assert sorted(found) == [("care_home", "900/0"), ("care_home", "901/0"), ("health_centre", "5011"), ("hospital", "24130"),
                             ("hospital", "4071"), ("hospital", "6001"), ("pharmacy", "10961/4")]  # fmt: skip
    ukc = found[("hospital", "6001")]
    assert (ukc.name, ukc.row.code, ukc.rows, ukc.register["public"]) == ("UKC LJUBLJANA", "50018", 3, True)
    assert found[("hospital", "4071")].rows == 2 and found[("hospital", "24130")].register["public"] is False
    assert (
        found[("health_centre", "5011")].row.location == "0"
    )  # the seat, and the private surgery is not a health centre


def test_addresses_are_found_by_post_number_and_name(files):
    book = health.Addresses.read(files / "raw/gurs_rn/files/addresses_20261219.zip")
    assert book.find("ZALOŠKA CESTA 7", "1000 LJUBLJANA", "61") == (463100.0, 101000.0, "exact")
    assert book.find("ROŽNA DOLINA, CESTA IV 45", "1000 LJUBLJANA", "61")[:2] == (460000.0, 100000.0)
    assert book.find("JURČIČEVA 3", "1000 LJUBLJANA", "61")[2] == "exact"  # "ULICA" left out
    assert book.find("DERČEVA UL. 5", "1001 LJUBLJANA", "61")[2] == "exact"  # a post box number: by municipality
    assert book.find("TOPOLŠICA 1", "3326 TOPOLŠICA", "126")[:2] == (505000.0, 140000.0)  # a settlement without streets
    assert book.find("ZGORNJA VAS NN", "3326 TOPOLŠICA", "126") == (506000.0, 141000.0, "settlement")
    assert book.find("NEZNANA ULICA 99", "9999 NIKJER", "999") is None
    assert book.find("ZALOŠKA CESTA 99", "1000 LJUBLJANA", "61")[2] == "settlement"  # the town of the post


# ------------------------------------------------------------------ writing
def test_the_entities_are_written_with_their_point_parent_and_access(db, files):
    entities.sync_types(db)
    mun = municipalities(db)
    res = health.run(db, files)
    assert {k: res[k] for k in ("hospital", "health_centre", "pharmacy", "care_home", "placed", "created", "missing")} == {
        "hospital": 3, "health_centre": 1, "pharmacy": 1, "care_home": 2, "placed": {"exact": 6, "settlement": 1},
        "created": 7, "missing": 0}  # fmt: skip
    assert res["without_municipality"] == 0
    row = db.execute(
        "SELECT e.name, e.geom_quality, e.parent_id, e.access_class, e.attrs->'register'->>'locations', "
        "round(ST_X(ST_Transform(e.geom, 3794))) FROM entity e JOIN entity_xref x USING (entity_id) "
        "WHERE x.scheme = 'rizddz' AND x.code = '6001'"
    ).fetchone()
    assert row == ("UKC LJUBLJANA", "exact", mun["61"], "restricted", "3", 463000)
    q = db.execute(
        "SELECT geom_quality FROM entity e JOIN entity_xref x USING (entity_id) WHERE x.code = '901/0'"
    ).fetchone()
    assert q == ("settlement",)
    assert db.execute("SELECT count(*) FROM entity WHERE name LIKE 'ZAVOD RS ZA TRANSFUZIJSKO%'").fetchone()[0] == 0


def test_a_second_run_writes_nothing_and_a_newer_register_ends_what_it_lacks(db, files):
    entities.sync_types(db)
    municipalities(db)
    health.run(db, files)
    assert health.run(db, files)["skipped"] is True
    again = health.run(db, files, again=True)
    assert (again["created"], again["updated"], again["missing"]) == (0, 0, 0)
    newer = files / "raw/zzzs_rizddz/files/rizddz_20261227.zip"
    newer.write_bytes(register_zip([p for p in PROVIDERS if p[0] != "900"]))
    res = health.run(db, files)
    assert (res["care_home"], res["created"], res["missing"], res["ended"]) == (1, 0, 1, 1)
    homes = "SELECT valid_to::text FROM entity WHERE type = 'care_home' ORDER BY 1"
    assert db.execute(homes).fetchall() == [("2026-12-27",), (None,)]  # kept, with the date of the file
    assert health.check(db)["care_homes"] == 1
    (files / "raw/zzzs_rizddz/files/rizddz_20270127.zip").write_bytes(register_zip())
    assert health.run(db, files)["back"] == 1 and db.execute(homes).fetchall() == [(None,), (None,)]


def test_a_register_that_lost_many_places_is_refused(db, files, monkeypatch):
    entities.sync_types(db)
    municipalities(db)
    health.run(db, files)
    db.execute(
        """WITH e AS (INSERT INTO entity (type, name) SELECT 'pharmacy', 'L' || i FROM generate_series(1, 9) i RETURNING entity_id)
           INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, 'rizddz', 'x' || entity_id FROM e"""
    )
    with pytest.raises(ValueError, match="lacks 9 of the 16"):
        health.run(db, files, again=True)
    assert db.execute("SELECT count(*) FROM entity WHERE valid_to IS NOT NULL").fetchone() == (0,)


def test_the_numbers_of_the_check(db, files):
    entities.sync_types(db)
    municipalities(db)
    health.run(db, files)
    c = health.check(db)
    assert (c["hospitals"], c["public_hospitals"], c["health_centres"], c["pharmacies"], c["care_homes"]) == (
        3,
        2,
        1,
        1,
        2,
    )
    assert c["reference_public_hospitals"] == 27 and "NIJZ" in c["reference"] and c["without_point"] == 0


def test_without_files_the_importer_says_what_to_run(db, tmp_path):
    with pytest.raises(FileNotFoundError, match="soca_fm.ingest zzzs_rizddz"):
        health.run(db, tmp_path)


# ------------------------------------------------------------------ the connectors
class Resp:
    status_code = 200

    def __init__(self, text="", content=b"", js=None):
        self.text, self.content, self.js = text, content, js

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def json(self):
        return self.js

    def iter_content(self, n):
        yield self.content


@pytest.fixture
def data(tmp_path, monkeypatch):
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    monkeypatch.setenv("SOCA_FM_NO_OUTBOX", "1")
    return tmp_path


PAGE = ('<a href="/ZZZS/pao/bpi.nsf/o/ABC/$FILE/bpi.zip">bpi.zip</a> Podatki so po stanju RIZDDZ na dan:'
        '&nbsp;&nbsp;20.12.2026&nbsp;&nbsp;ura: 02:30')  # fmt: skip


def test_the_register_is_kept_under_the_date_of_its_data(data, monkeypatch):
    asked = []

    class S:
        def get(self, url, **kw):
            asked.append(url)
            return Resp(text=PAGE) if url == zzzs_rizddz.INDEX else Resp(content=register_zip())

    monkeypatch.setattr(zzzs_rizddz, "calm_session", lambda *a, **k: S())
    assert zzzs_rizddz.run("providers", Options()) == ["rizddz_20261220.zip"]
    assert asked[1] == "https://api.zzzs.si/ZZZS/pao/bpi.nsf/o/ABC/$FILE/bpi.zip"
    assert zipfile.ZipFile(data / "raw/zzzs_rizddz/files/rizddz_20261220.zip").namelist() == ["BPI.XML"]
    assert zzzs_rizddz.run("providers", Options()) == [] and len(asked) == 3


def test_a_page_or_file_that_is_not_what_it_should_be(data, monkeypatch):
    class S:
        def __init__(self, page, body):
            self.page, self.body = page, body

        def get(self, url, **kw):
            return Resp(text=self.page) if url == zzzs_rizddz.INDEX else Resp(content=self.body)

    monkeypatch.setattr(zzzs_rizddz, "calm_session", lambda *a, **k: S("no link here", b""))
    with pytest.raises(RuntimeError, match="no date or no bpi.zip"):
        zzzs_rizddz.run("providers", Options())
    monkeypatch.setattr(zzzs_rizddz, "calm_session", lambda *a, **k: S(PAGE, b"<html>maintenance</html>"))
    with pytest.raises(RuntimeError, match="not a zip file"):
        zzzs_rizddz.run("providers", Options())
    assert not (data / "raw/zzzs_rizddz/files").exists()
    assert zzzs_rizddz.run("providers", Options(dry_run=True)) == ["providers"]


def test_the_addresses_come_through_jgp(data, monkeypatch):
    asked = []
    body = addresses_zip()

    class S:
        def get(self, url, params=None, **kw):
            asked.append(url)
            if url.endswith("/result"):
                return Resp(
                    js={"statusText": "OK", "file": {"name": "RN_SLO_NASLOVI_20261219.zip"}, "fileSize": len(body)}
                )
            if url.endswith("/file"):
                return Resp(js={"url": "https://example.invalid/download?token=t"})
            return Resp(content=body)

    monkeypatch.setattr(gurs_rn, "get_session", lambda *a, **k: S())
    assert gurs_rn.run("addresses", Options()) == ["addresses_20261219.zip"]
    assert asked[0] == jgp.api(120) + "281/result"
    assert gurs_rn.run("addresses", Options()) == [] and len(asked) == 4
    with pytest.raises(SystemExit, match="unknown layer"):
        gurs_rn.run("addresses", Options(only=("buildings",)))
