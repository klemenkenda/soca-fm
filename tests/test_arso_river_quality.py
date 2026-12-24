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
from soca_fm.registry.sources import ACCESS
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
            if url == A.ROBOTS:
                return self.answer(*self.robots)
            self.asked.append(url)
            year = next(y for y, f in A.FILES.items() if url == A.BASE + A.quote(f))
            return self.answer(self.status, self.files[year])

        def answer(self, status, body):
            class Answer:
                status_code, content = status, body

                def raise_for_status(_):
                    if status >= 400:
                        raise OSError(f"HTTP {status}")

            return Answer()

    site = Site()
    site.asked = []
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


def test_each_file_is_asked_for_once_and_a_refusal_ends_it(arso):
    arso.status = 403
    with pytest.raises(OSError, match="403"):
        A.run("archive", default_options(A.SPEC))
    assert len(arso.asked) == 1 and not list((common.RAW_DIR / A.NAME).rglob("*.xlsx"))
    arso.status, arso.asked = 200, []
    arso.files[2020] = b"<html>Ni strani</html>"
    with pytest.raises(ValueError, match="2020: no workbook"):
        A.run("archive", default_options(A.SPEC))
    arso.files[2020], arso.asked = year_file(2020, sample(2020, nitrate=2)), []
    assert A.run("archive", default_options(A.SPEC)) == ["samples"]
    assert len(arso.asked) == 5  # 2020 to 2024: the others were on disk
    assert A.run("archive", default_options(A.SPEC)) == [] and len(arso.asked) == 5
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
        with pytest.raises((RuntimeError, OSError)):
            A.fetch()
        assert arso.asked == []
    arso.robots = (
        200,
        b"User-agent: Other\nDisallow: /\n\nUser-agent: *\nDisallow: /vode/\nAllow: /vode/podatki/ # open\nDisallow:\n",
    )
    assert len(A.fetch()) == 10
    assert A.forbidden("User-agent: soca-fm-ingest\nDisallow: /", [A.BASE]) == [A.BASE]
    assert A.forbidden("User-agent: *\nDisallow: /vode/podatki/arhiv/Podatki%20-%20reke%202016", arso.asked) == [
        arso.asked[1]
    ]


def test_the_page_of_the_source_links_to_the_files():
    links = json.loads((ROOT / "web" / "src" / "components" / "originals.json").read_text(encoding="utf-8"))
    assert links == {A.NAME: {str(y): A.BASE + A.quote(f) for y, f in A.FILES.items()}}


def test_series_places_and_words(arso):
    every = {v: 1 for v, _, _ in A.COLUMNS.values()}
    arso.files[2015] = year_file(
        2015, sample(2015, **every), sample(2015, code=8012, river="SOČA", place="Spodnja Trenta", nitrate=1)
    )
    A.fetch()
    df, meta = A.build()
    assert len(meta) == len(A.COLUMNS) + 1 and len(df) == len(A.COLUMNS) + 10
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
        assert "CC BY-ND 4.0" in words["sourceNote"][A.NAME] and "2024" in words["sourceNote"][A.NAME]


def test_no_queue_asks_arso_by_itself():
    assert not A.SPEC.downloads and all(p.mode == "backfill" for p in A.SPEC.products)


def test_no_rule_of_silence_watches_it():
    with (ROOT / "src" / "soca_fm" / "rules" / "rules.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            assert r["kind"] not in ("stale", "gap") or (r["sources"] and A.NAME not in r["sources"]), r["code"]
