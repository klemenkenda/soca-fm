"""ARSO's yearly files of river quality (D-206). The headings are the real ones; all numbers and some places are made up."""

import csv
import datetime as dt
import io
import json
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from soca_fm.ingest import _arso_net, common
from soca_fm.ingest import arso_river_quality as A
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise
from soca_fm.registry.sources import ACCESS, describe
from soca_fm.store import flags

ROOT = Path(__file__).resolve().parents[1]
FIRST = ["Šifra vodnega telesa", "Ime vodnega telesa", "Vodotok", "Ime postaje", "Šifra postaje", "Koordinata X", "Koordinata Y", "Datum"]  # fmt: skip


def workbook(**sheets):
    """The smallest .xlsx with these sheets; days are written as Excel does, a number with the format of a date."""
    out = io.BytesIO()
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def cell(v):
        if isinstance(v, dt.date):
            return f'<c s="1"><v>{(v - dt.date(1899, 12, 30)).days}</v></c>'
        if isinstance(v, (int, float)):
            return f"<c><v>{v}</v></c>"
        return f'<c t="inlineStr"><is><t>{escape(v)}</t></is></c>' if v else "<c/>"

    with zipfile.ZipFile(out, "w") as z:
        names = list(sheets)
        z.writestr(
            "[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
        )
        z.writestr("_rels/.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')  # fmt: skip
        z.writestr("xl/workbook.xml", f'<workbook {main} xmlns:r="{rel}"><sheets>' + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="r{i}"/>' for i, n in enumerate(names, 1)) + "</sheets></workbook>")  # fmt: skip
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="r{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(names) + 1)) + f'<Relationship Id="s" Type="{rel}/styles" Target="styles.xml"/></Relationships>')  # fmt: skip
        z.writestr("xl/styles.xml", f'<styleSheet {main}><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14" applyNumberFormat="1"/></cellXfs></styleSheet>')  # fmt: skip
        for i, n in enumerate(names, 1):
            rows = "".join("<row>" + "".join(map(cell, r)) + "</row>" for r in sheets[n])
            z.writestr(f"xl/worksheets/sheet{i}.xml", f"<worksheet {main}><sheetData>{rows}</sheetData></worksheet>")
    return out.getvalue()


def sample(year, code=9999, river="IZMIŠLJENI POTOK", place="Vas", x=173792, y=551338, day=None, **values):
    known = {v: k for k, (v, _, _) in A.COLUMNS.items()}
    given = {known[k]: v for k, v in values.items()}
    return ["SI1", "VT", river, place, code, x, y, day or dt.date(year, 7, 2), *(given.get(c, "") for c in A.COLUMNS)]


def year_file(year, *samples, first=FIRST, units=None, columns=None):
    units = units or [u[0] for _, _, u in A.COLUMNS.values()]
    head = [*first, *(columns or A.COLUMNS)]
    return workbook(
        Podatki_voda=[["AGENCIJA REPUBLIKE SLOVENIJE"], [""], head, [""] * len(first) + units, *samples, ["Podatki so izpisani do meje LOQ."]],
        Metode=[["Parameter", "LOQ"]],
    )  # fmt: skip


@pytest.fixture
def arso(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")

    class Site:
        files = {y: year_file(y, sample(y, nitrate=1.5)) for y in A.FILES}
        asked, status = [], 200
        robots = (404, b"<html>Ni strani</html>")

        def get(self, url, **kw):
            assert kw["allow_redirects"] is False
            if url == A.ROBOTS:
                return self.answer(*self.robots)
            self.asked.append(url)
            if url in self.other:
                return self.answer(*self.other[url])
            year = next(y for y, f in A.FILES.items() if url == A.BASE + A.quote(f))
            return self.answer(self.status, self.files[year])

        def answer(self, status, body):
            class Answer:
                status_code, content = status, body

            return Answer()

    site = Site()
    site.asked, site.other = [], {}
    monkeypatch.setattr(_arso_net, "arso_session", lambda **kw: site)
    monkeypatch.setattr(_arso_net, "YIELD_S", 0)
    monkeypatch.setattr(_arso_net, "_locked", lambda *a, **kw: __import__("contextlib").nullcontext())
    monkeypatch.setattr(_arso_net, "turn", lambda *a, **kw: __import__("contextlib").nullcontext())
    return site


def test_values_and_units_stay_as_in_the_file():
    content = year_file(
        2021,
        sample(2021, code=1010, total_phosphorus_po4=0.306, ammonium="<0,02", nitrite="<0.01", ph=8, chloride="< 1"),
    )
    df, places = A.read(content, 2021)
    got = {r.variable: (r.value, r.flag) for r in df.itertuples()}
    assert got == {"total_phosphorus_po4": (0.306, ""), "ammonium": (0.02, "below_detection"), "nitrite": (0.01, "below_detection"),
                   "ph": (8.0, ""), "chloride": (1.0, "below_detection")}  # fmt: skip
    assert set(df["code"]) == {"1010"} and flags.flag_of(A.NAME, "below_detection") == (flags.BELOW_DETECTION, True)
    assert places["1010"]["at"] == pytest.approx((46.70613, 15.66658), abs=3e-5)  # where the EEA has it


def test_the_forms_of_the_years():
    # 2024: another grid; 2023: another spelling of 25 °C; 2018: another word for the river
    new = [h.replace("Koordinata X", "Koordinata N").replace("Koordinata Y", "Koordinata E") for h in FIRST]
    _, p = A.read(year_file(2024, sample(2024, x=174277, y=550970, ph=7), first=new), 2024)
    _, q = A.read(
        year_file(
            2018, sample(2018, x=173792, y=551338, ph=7), first=[h.replace("Vodotok", "Vodotoki") for h in FIRST]
        ),
        2018,
    )
    assert p["9999"]["at"] == pytest.approx(q["9999"]["at"], abs=3e-5)
    A.read(year_file(2023, sample(2023, ph=7), columns=[c.replace("25 0C", "25 °C") for c in A.COLUMNS]), 2023)
    # 2025: another word for the place
    now = [h.replace("Ime postaje", "Merilno mesto") for h in new]
    ions = {"mg NH4/l": "mg NH4+/l", "mg NO2/l": "mg NO2-/l", "mg NO3/l": "mg NO3-/l", "mg PO4/l": "mg PO43-/l"}
    units = [ions.get(u[0], u[0]) for _, _, u in A.COLUMNS.values()]
    row = sample(2025, x=174277, y=550970, ph=7, nitrate="<0,5")
    df, r = A.read(year_file(2025, row, first=now, units=units), 2025)
    assert r["9999"] == p["9999"] and dict(zip(df.variable, df.flag, strict=True)) == {"ph": "", "nitrate": "below_detection"}
    # 2015: the positions stand on a sheet of their own
    book = workbook(
        Podatki=[FIRST[2:5] + FIRST[7:] + list(A.COLUMNS), [""] * 4 + [u[0] for _, _, u in A.COLUMNS.values()],
                 sample(2015, ph=7)[2:5] + sample(2015, ph=7)[7:]],
        **{"Mreža merilnih mest 2015": [["Vodotok", "Ime postaje", "GKY", "GKX"], ["IZMIŠLJENI POTOK", "Vas", 551338.0, 173792.0]]},
    )  # fmt: skip
    assert A.read(book, 2015)[1]["9999"]["at"] == q["9999"]["at"]


def test_what_is_not_understood_is_an_error():
    units = [u[0] for _, _, u in A.COLUMNS.values()]
    bad = {
        "unit": year_file(2021, sample(2021, ph=7), units=["mg P/l" if u == "mg PO4/l" else u for u in units]),
        "missing": year_file(2021, sample(2021), columns=["Nitrat" if c == "Nitrati" else c for c in A.COLUMNS]),
        "neither a number": year_file(2021, sample(2021, nitrate="ni podatka")),
        "a sample of 2020": year_file(2021, sample(2021, day=dt.date(2020, 1, 1))),
        "two samples of one day": year_file(2021, sample(2021, ph=7), sample(2021, ph=8)),
        "no heading": workbook(Novice=[["Danes"]]),
    }
    for why, content in bad.items():
        with pytest.raises(ValueError, match=why):
            A.read(content, 2021)


def test_all_that_is_not_understood_is_named_at_once_with_counts():
    units = [u[0] for _, _, u in A.COLUMNS.values()]
    names = ["Nitrat" if c == "Nitrati" else c for c in A.COLUMNS]
    rows = [sample(2025, code=c, ph=7, sulfate="ni podatka") for c in (1, 2)]
    with pytest.raises(ValueError) as e:
        A.read(year_file(2025, *rows, units=["mg P/l" if u == "mg PO4/l" else u for u in units], columns=names), 2025)
    for said in ("Nitrati: missing (1x)", "Ortofosfati: unit 'mg P/l' (1x)", "sulfate: neither a number", "(2x)"):
        assert said in str(e.value)


@pytest.mark.parametrize("change, said", [({"place": "Drugje"}, "Vas -> "), ({"y": 561338}, "9999: (")])
def test_a_new_year_whose_station_numbers_mean_other_places_is_left_out(arso, caplog, change, said):
    arso.files[2025] = year_file(2025, sample(2025, nitrate=1, **change))
    arso.files[2016] = year_file(2016, sample(2016, nitrate=1, **change))  # an older year: known
    if "place" in change:
        arso.files[2016] = year_file(2016, sample(2016, nitrate=1))
    A.run("archive", default_options(A.SPEC))
    assert "2025 cannot be read" in caplog.text and "1 stations are not as before" in caplog.text and said in caplog.text
    assert set(A.build()[0]["timestamp"].dt.year) == set(A.FILES) - {2025}


def test_each_file_is_asked_for_once_and_a_refusal_ends_it(arso):
    for arso.status in (403, 429, 503, 302):
        arso.asked = []
        with pytest.raises(RuntimeError, match=f"HTTP {arso.status}"):
            A.run("archive", default_options(A.SPEC))
        assert len(arso.asked) == 1 and not list((common.RAW_DIR / A.NAME).rglob("*.xlsx"))
    arso.status, arso.asked = 200, []
    arso.files[2020] = b"<html>Ni strani</html>"
    with pytest.raises(ValueError, match="2020: no workbook"):
        A.run("archive", default_options(A.SPEC))
    arso.files[2020], arso.asked = year_file(2020, sample(2020, nitrate=2)), []
    assert A.run("archive", default_options(A.SPEC)) == ["samples"]
    assert len(arso.asked) == 6  # 2020 to 2025: the others were on disk
    assert A.run("archive", default_options(A.SPEC)) == [] and len(arso.asked) == 6
    assert all(re.fullmatch(r"https://www\.arso\.gov\.si/vode/podatki/arhiv/[\w%().-]+\.xlsx", u) for u in arso.asked)


def test_robots_txt_is_asked_first_and_obeyed(arso):
    no = [
        (200, b"User-agent: *\nDisallow: /vode/podatki/arhiv/"),
        (200, b"User-agent: Other\nUser-agent: *\nDisallow: /*2018*.xlsx$"),
        (200, b"<html>Stran</html>"),
        (200, b"Stran je v prenovi"),
        (403, b""),
        (503, b""),
    ]
    for arso.robots in no:
        with pytest.raises(RuntimeError):
            A.fetch()
        assert arso.asked == []
    arso.robots = (
        200,
        b"User-agent: Other\nDisallow: /\n\nUser-agent: *\nDisallow: /vode/\nAllow: /vode/podatki/ # open\nDisallow:\n",
    )
    assert len(A.fetch()) == 11
    assert A.forbidden("User-agent: soca-fm-ingest\nDisallow: /", [A.BASE]) == [A.BASE]
    assert A.forbidden("User-agent: *\nDisallow: /vode/podatki/arhiv/Podatki%20-%20reke%202016", arso.asked) == [
        arso.asked[1]
    ]


def address(year):
    return A.BASE + A.quote(A.FILES[year])


def listed(year, *links):
    return ("<!-- <a href='x'>REKE</a> <a href=\"/vode/podatki/arhiv/reke_%d_old.xlsx\">reke</a> -->" % year
            + "".join(f'<a href="{h}">{t}</a>' for h, t in links)).encode()  # fmt: skip


def test_where_an_address_is_gone_the_page_of_the_year_tells_the_present_one(arso, caplog):
    new = "/vode/podatki/arhiv/Podatki%20-%20reke%202015_popravek_X.xlsx"
    lakes = ("/vode/podatki/arhiv/Podatki_jezera%202015.xlsx", "Podatki - jezera 2015")
    arso.other = {
        address(2015): (404, b""),
        A.PAGE.format(2015): (200, listed(2015, lakes, (new, "Podatki - <b>reke</b> 2015"))),
        "https://www.arso.gov.si" + new: (200, arso.files[2015]),
    }
    assert A.originals(common.RAW_DIR) == []
    A.run("archive", default_options(A.SPEC))
    # robots.txt and 11 more: the last year is over the limit, is named, and is all that a second run asks for
    assert len(arso.asked) == A.MOST - 1 and arso.asked[-1] == address(2023)
    assert "no file for 2024, 2025" in caplog.text
    got = A.originals(common.RAW_DIR)
    assert got[0] == {"name": "2015", "url": "https://www.arso.gov.si" + new, "fetched": dt.date.today().isoformat()}
    assert [g["name"] for g in got] == [str(y) for y in range(2015, 2024)]
    assert json.loads(describe(A.NAME, A, common.RAW_DIR)["meta"])["originals"] == got
    assert "originals" not in json.loads(describe(A.NAME, A)["meta"])
    arso.asked = []
    A.run("archive", default_options(A.SPEC))
    assert arso.asked == [address(2024), address(2025)] and len(A.originals(common.RAW_DIR)) == 11


def test_a_year_without_a_file_is_left_out_and_a_page_that_is_gone_ends_the_run(arso, caplog):
    arso.other = {address(2016): (404, b""), A.PAGE.format(2016): (200, listed(2016))}
    A.run("archive", default_options(A.SPEC))
    assert "no file for 2016" in caplog.text and len(arso.asked) == 11 and "2025" in caplog.text
    arso.other[A.PAGE.format(2016)] = (404, b"")
    with pytest.raises(RuntimeError, match="page of 2016 is gone"):
        A.fetch()


def test_a_link_is_taken_only_if_it_is_the_one():
    a, b = ("/vode/podatki/arhiv/a_reke_2016.xlsx", "2016"), ("b_reke_2016.xlsx", "2016")
    assert A.link_of(listed(2016, a).decode(), 2016) == A.BASE + "a_reke_2016.xlsx"
    assert A.link_of(listed(2016, b).decode(), 2016) == A.BASE + "b_reke_2016.xlsx"
    assert A.link_of(listed(2016, a, b).decode(), 2016) is None
    assert A.link_of(listed(2016, ("https://example.org/reke_2016.xlsx", "reke 2016")).decode(), 2016) is None
    assert A.link_of(listed(2016, a).decode(), 2017) is None


def test_a_corrected_file_in_a_new_form_is_kept_and_left_out(arso, caplog):
    arso.files[2017] = workbook(Novice=[["Danes"]])
    A.run("archive", default_options(A.SPEC))
    assert "file of 2017 cannot be read" in caplog.text and A._file(2017).exists() and len(arso.asked) == 11
    assert set(A.build()[0]["timestamp"].dt.year) == set(A.FILES) - {2017}


def test_units_and_stations_are_named_in_one_run(arso, caplog):
    units = ["?" if u[0] == "mg C/l" else u[0] for _, _, u in A.COLUMNS.values()]
    arso.files[2025] = year_file(2025, sample(2025, place="Drugje", nitrate=1), units=units)
    A.run("archive", default_options(A.SPEC))
    said = next(r.getMessage() for r in caplog.records if "2025 cannot be read" in r.getMessage())
    assert "DOC: unit '?' (1x)" in said and "1 stations are not as before: 9999" in said


def test_the_corrected_name_of_a_village_is_the_same_station_only_there():
    def place(name, at=(46.3, 15.1), river="SAVINJA"):
        return {"river": river, "place": name, "at": at}

    old, new = place("Grušovje"), place("Grušovlje")
    assert A._changed({"6060": old}, {"6060": new}) == []
    for code, was, now in (("6061", old, new), ("6060", new, old), ("6060", old, place("Grušovlje", (46.4, 15.1))),
                           ("6060", old, place("Grušovlje", river="SAVA"))):  # fmt: skip
        assert len(A._changed({code: was}, {code: now})) == 1


def test_a_kept_file_is_loaded_once_it_can_be_read_without_asking_again(arso):
    arso.files[2025] = workbook(Novice=[["Danes"]])
    run = lambda: A.run("archive", default_options(A.SPEC))  # noqa: E731
    run()
    A._file(2025).write_bytes(year_file(2025, sample(2025, nitrate=1)))  # stands for a reader that was mended
    arso.asked = []
    assert run() == ["samples"] and A._unread() == [] and run() == [] and arso.asked == []


def test_series_places_and_words(arso):
    every = {v: 1 for v, _, _ in A.COLUMNS.values()}
    arso.files[2015] = year_file(
        2015, sample(2015, **every), sample(2015, code=8012, river="SOČA", place="Spodnja Trenta", nitrate=1)
    )
    A.fetch()
    df, meta = A.build()
    assert len(meta) == len(A.COLUMNS) + 1 and len(df) == len(A.COLUMNS) + len(A.FILES)
    assert str(df["timestamp"].iloc[0]) == "2015-07-01 22:00:00+00:00"
    n = {m.series_id: normalise.normalise(A.NAME, m.record()) for m in meta}
    assert {k: v.review for k, v in n.items() if v.needs_review} == {}
    p, q = n[f"{A.NAME}:9999:nitrate"].place, n[f"{A.NAME}:8012:nitrate"].place
    assert (p.xref, p.kind, p.name) == (("arso_water_quality", "9999"), "water_quality", "Izmišljeni potok, Vas")
    assert (q.xref, q.name) == (("eea_water", "SIV8012"), "Soča, Spodnja Trenta")  # the place river_quality has as well
    codes = {k.split(":")[2]: v.quantity_code for k, v in n.items()}
    # not converted, and no temperature of the past among those of now
    assert (
        codes["total_phosphorus_po4"] == "water_total_phosphorus_po4"
        and codes["water_temperature"] == "water_temperature_sample"
    )
    assert ACCESS[A.NAME][0] == "public" and "BY-ND" in ACCESS[A.NAME][1]
    for lang in ("sl", "en"):
        words = json.loads((ROOT / "web" / "src" / "i18n" / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
        assert set(words["riverQuality"]) >= set(codes)
        assert "CC BY-ND 4.0" in words["sourceNote"][A.NAME] and "2025" in words["sourceNote"][A.NAME]


def test_no_queue_asks_arso_by_itself():
    assert not A.SPEC.downloads and all(p.mode == "backfill" for p in A.SPEC.products)


def test_no_rule_of_silence_watches_it():
    with (ROOT / "src" / "soca_fm" / "rules" / "rules.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            assert r["kind"] not in ("stale", "gap") or (r["sources"] and A.NAME not in r["sources"]), r["code"]
