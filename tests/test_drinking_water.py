"""Drinking water (``ingest/drinking_water.py``). Every sample here is invented; no real one belongs in the repository."""

import datetime as dt
import gzip
import json

import pandas as pd
import pytest
import requests

from soca_fm import semantics
from soca_fm.ingest import common
from soca_fm.ingest import drinking_water as dw
from soca_fm.ingest.contract import default_options
from soca_fm.registry import names, normalise, sources
from soca_fm.store.flags import flag_of

HEAD = ["Vzorec", "Skladnost", "Vzorčenje", "Regija", "Upravljavec", "Vodovod", "OO ID", "Območje", "Uporabnikov", "Ime mesta",
        "Naslov mesta", "Koordinate", "Opomba vzorca", "Opomba mesta", "Escherichia coli (E. coli)", "Enterokoki", "Motnost",
        "Nitrat", "Svinec", "Arzen", "Železo", "Mangan", "Pesticidi - vsota", "Trihalometani - vsota", "Kofein"]  # fmt: skip
PRIVATE = ["9-9999999", "stanovanjska hiša Izmišljeni", "Izmišljena ulica 7", "450500,100500", "pes na dvorišču"]


def sample(day="2025-03-05", area="7", name="Izmišljeno", users="800", **values):
    r = {**dict.fromkeys(HEAD, ""), "Vzorec": PRIVATE[0], "Skladnost": "Skladen", "Vzorčenje": day, "OO ID": area, "Območje": name,
         "Uporabnikov": users, "Ime mesta": PRIVATE[1], "Naslov mesta": PRIVATE[2], "Koordinate": PRIVATE[3],
         "Opomba mesta": PRIVATE[4]}  # fmt: skip
    return [{**r, **values}[h] for h in HEAD]


def csv_of(rows, head=HEAD) -> bytes:
    units = ["", *["mg/L"] * (len(head) - 1)]  # shifted in several years: must not matter
    units[head.index("Vzorčenje") if "Vzorčenje" in head else 1] = ""
    return ("\ufeff" + "\n".join(";".join(map(str, r)) for r in [head, units, *rows])).encode()


def days(n, year=2025, **kw):
    return [sample(f"{year}-0{i + 1}-05", **kw) for i in range(n)]


class Site:
    def __init__(self):
        self.tables = {}
        self.asked, self.status = [], {}

    def page(self):
        return "".join(f'<a href="/assets/docs/r-{y}.csv">\n<b>Rezultati {y}</b> {len(b)} KB</a>' for y, b in self.tables.items())

    def get(self, url, **kw):
        name = url.rsplit("/", 1)[-1]
        self.asked.append(name)
        status = self.status.get(name, 200)
        if status is None:
            raise requests.ConnectionError("https://example.invalid/?x=secret")
        body = self.page().encode() if name == "rezultati" else self.tables[int(name[2:6])]
        return type("R", (), {"status_code": status, "content": body, "__enter__": lambda s: s, "__exit__": lambda *a: None})()


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    s = Site()
    s.root, s.session = tmp_path / "drinking_water", {}
    monkeypatch.setattr(dw, "get_session", lambda **k: s.session.update(k) or s)
    return s


def run(day=(2026, 1, 10), **kw):
    o = default_options(dw.SPEC, **kw)
    o.today = dt.date(*day)
    return dw.run("samples", o)


def rows(s, key):
    d = pd.read_parquet(s.root / "samples.parquet")
    d = d[d["series_id"] == f"drinking_water:{key}"]
    return [(str(t)[:10], v, "" if pd.isna(f) else f) for t, v, f in zip(d["timestamp"], d["value"], d["quality_flag"], strict=True)]


def test_nothing_that_leads_to_a_home_is_kept(site):
    site.tables = {2025: csv_of(days(6, Nitrat="4,5"))}
    assert run() == ["samples"]
    text = ""
    for f in site.root.rglob("*"):
        if f.suffix == ".gz":
            text += gzip.decompress(f.read_bytes()).decode()
        elif f.is_file() and f.suffix != ".parquet":
            text += f.read_text("utf-8")
    assert "Izmišljeno" in text  # the supply area
    assert not [p for p in PRIVATE if p in text] and "Izmišljena ulica" not in text
    got = pd.read_csv(site.root / "files/samples_2025.csv.gz")
    assert list(got.columns) == dw.COLUMNS


def test_below_detection_is_marked_and_never_zero(site):
    site.tables = {2025: csv_of([*days(4, Svinec="<2"), sample("2025-08-05", Svinec="3,1")])}
    run()
    got = rows(site, "7:lead")
    assert got[0] == ("2025-01-05", 2.0, "below_detection") and got[-1] == ("2025-08-05", 3.1, "")
    for f in ("below_detection", "above_range", "fewer_than"):
        code, known = flag_of("drinking_water", f)
        assert known and code != 0


def test_fewer_than_four_bacteria_are_some_bacteria(site):
    e = "Escherichia coli (E. coli)"
    said = ["0", "<1", "<4", ">0", ">100", "3"]
    site.tables = {2025: csv_of([sample(f"2025-0{i + 1}-05", **{e: v, "Enterokoki": v}) for i, v in enumerate(said)])}
    run()
    for p in ("ecoli", "enterococci"):
        got = [(v, f) for _, v, f in rows(site, f"7:{p}")]
        assert got == [(0, ""), (0, "below_detection"), (4, "fewer_than"), (1, "above_range"), (100, "above_range"), (3, "")]
        assert rows(site, f"SI:{p}_above")[0][1] == round(100 * 4 / 6, 3)


def test_what_people_read_says_what_a_value_below_detection_is():
    by_key = semantics.rows()[0]
    notes = {p: by_key["drinking_water", p]["note"] for p in dw.MAIN}
    for p in dw.MAIN:
        bacteria = p in ("ecoli", "enterococci")
        assert ("some were found" if bacteria else "given as the limit of detection") in notes[p]


def test_the_highest_measured_value_of_a_day(site):
    two = [sample("2025-08-05", Svinec=v) for v in ("<5", "1.5", "2.5")]
    ecoli = [sample("2025-09-05", **{"Escherichia coli (E. coli)": ">100"})]
    site.tables = {2025: csv_of([*days(5, Svinec="1", **{"Escherichia coli (E. coli)": "0"}), *two, *ecoli])}
    run()
    assert rows(site, "7:lead")[-1] == ("2025-08-05", 2.5, "")
    assert rows(site, "7:ecoli")[-1] == ("2025-09-05", 100.0, "above_range")


def test_five_days_for_a_series_and_fifty_users_for_an_area(site):
    site.tables = {2025: csv_of([*days(4, Nitrat="5"), *days(6, area="8", users="49", Nitrat="60"), *days(6, area="9", users="", Nitrat="5")])}
    run()
    d = pd.read_parquet(site.root / "samples.parquet")
    assert {k.split(":")[1] for k in d["series_id"]} == {"SI"}
    assert rows(site, "SI:nitrate_samples") == [("2025-01-01", 16.0, "provisional")]  # all count for the country
    kept = pd.read_csv(site.root / "files/samples_2025.csv.gz", dtype=str)
    assert set(kept["area"].dropna()) == {"7"} and set(kept["users"].dropna().astype(float)) == {800.0}


def test_the_share_above_the_limit_of_that_day(site):
    old = [sample(d, Svinec=v) for d, v in (("2013-10-31", "20"), ("2013-11-01", "20"), ("2013-12-05", "<30"), ("2013-12-06", "10"))]
    site.tables = {2013: csv_of(old), 2025: csv_of([sample("2025-12-05", Motnost="9", Nitrat="50")])}
    run()
    assert rows(site, "SI:lead_above") == [("2013-01-01", 25.0, "")]  # 25 until October; "<30" says nothing
    assert rows(site, "SI:nitrate_above") == [("2025-01-01", 0.0, "")] and rows(site, "SI:turbidity_above") == []
    assert rows(site, "SI:turbidity_samples") == [("2025-01-01", 1.0, "")]


def test_years_without_the_number_of_the_area_are_joined_by_one_name(site):
    cut = HEAD.index("OO ID")
    head = [h for h in HEAD if h != "OO ID"]
    old = [r[:cut] + r[cut + 1 :] for r in [*days(3, 2013, Nitrat="5"), *days(3, 2013, name="Dvojno", Nitrat="5")]]
    new = [*days(3, Nitrat="6"), *days(5, area="8", name="Dvojno", Nitrat="6"), *days(5, area="9", name="DVOJNO", Nitrat="6")]
    site.tables = {2013: csv_of(old, head), 2025: csv_of(new)}
    run()
    assert len(rows(site, "7:nitrate")) == 6
    assert len(rows(site, "8:nitrate")) == len(rows(site, "9:nitrate")) == 5  # "Dvojno" of 2013 can be either


def test_the_ways_a_day_is_written():
    assert {dw.day_of(x) for x in ("2024-12-23", "23.12.2024", 45649.0, dt.datetime(2024, 12, 23, 8), dt.date(2024, 12, 23))} == {"2024-12-23"}
    assert dw.day_of("3.2.2022") == "2022-02-03" and dw.day_of("") is None and dw.day_of("≤50") is None and dw.day_of(50.0) is None


def test_once_a_month_and_only_what_changed(site):
    site.tables = {2024: csv_of(days(5, 2024, Nitrat="5")), 2025: csv_of(days(5, Nitrat="5"))}
    run()
    assert site.session == {"retries": 0, "retry_429": False} and site.asked == ["rezultati", "r-2024.csv", "r-2025.csv"]
    site.asked.clear()
    assert run((2026, 1, 31)) == [] and site.asked == []
    assert run((2026, 2, 1), dry_run=True) == ["results"]
    assert run((2026, 2, 1)) == [] and site.asked == ["rezultati"]
    site.tables[2025] = csv_of(days(6, Nitrat="5"))
    site.asked.clear()
    assert run((2026, 3, 1)) == ["samples"] and site.asked == ["rezultati", "r-2025.csv"]


def test_what_a_newer_table_no_longer_has_is_taken_back(site):
    site.tables = {2025: csv_of([*days(9, Nitrat="5"), *days(9, area="8", Nitrat="5")])}
    run()
    site.tables = {2025: csv_of([*days(9, Nitrat="5"), *days(8, area="8", Nitrat="5")])}
    run((2026, 2, 1))
    t, v, f = rows(site, "8:nitrate")[-1]
    assert (t, f) == ("2025-09-05", "invalid") and v != v


@pytest.mark.parametrize("status", [403, 429, 503, None])
def test_after_a_refusal_nothing_is_asked_until_the_next_day(site, status):
    site.tables = {2025: csv_of(days(5, Nitrat="5"))}
    site.status = {"rezultati": status}
    for _ in range(2):
        with pytest.raises(RuntimeError, match="not asked again before tomorrow") as e:
            run()
        assert "secret" not in str(e.value)
    assert len(site.asked) == 1
    site.status = {}
    assert run((2026, 1, 11)) == ["samples"]


def test_a_table_we_cannot_read_is_said_every_day_and_the_others_go_on(site):
    site.tables = {2024: csv_of(days(5, 2024, Nitrat="5")), 2025: b"Nekaj;drugega\n1;2"}
    for day in (10, 11):
        with pytest.raises(RuntimeError, match="the table of 2025: .*other columns than we know"):
            run((2026, 1, day))
    assert site.asked.count("rezultati") == 1 and len(rows(site, "7:nitrate")) == 5


def test_a_table_that_lost_its_rows_replaces_nothing(site):
    site.tables = {2025: csv_of(days(9, Nitrat="5"))}
    run()
    site.tables = {2025: csv_of(days(2, Nitrat="5"))}
    with pytest.raises(RuntimeError, match="2 values in place of 9"):
        run((2026, 2, 1))
    assert len(rows(site, "7:nitrate")) == 9


def test_a_site_that_stands_still_is_said_every_day(site):
    site.tables = {2024: csv_of(days(5, 2024, Nitrat="5"))}
    for day in (10, 11):
        with pytest.raises(RuntimeError, match="stands still"):
            run((2026, 1, day))
    assert len(rows(site, "7:nitrate")) == 5


def test_every_series_finds_its_place_and_meaning_and_needs_a_login(site):
    every = {h: "0" for h in HEAD[14:]}
    site.tables = {2025: csv_of(days(5, **every))}
    run()
    metas = [json.loads(x) for x in (site.root / "series.jsonl").read_text("utf-8").splitlines()]
    assert len(metas) == 10 + 10 + 9  # turbidity has no limit in numbers
    n = {m["series_id"]: normalise.normalise("drinking_water", m, semantics.rows()) for m in metas}
    assert not [(k, x.review) for k, x in n.items() if x.review]
    p = n["drinking_water:7:nitrate"].place
    assert (p.type, p.scheme, p.code, p.name, p.access_class, p.lat) == ("drinking_water_area", "mpv_area", "7", "Izmišljeno", "restricted", None)
    assert n["drinking_water:7:nitrate"].unit == "mg/L" and sources.ACCESS["drinking_water"][0] == "restricted"


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("BREZJE PRI TREBELNEM", "Brezje pri Trebelnem"),
        ("IŠKA VAS", "Iška vas"),
        ("NOVO MESTO - STOPIČE", "Novo mesto - Stopiče"),
        ("TRAVA - VAS", "Trava - Vas"),
        ("KLEČE/HRASTJE - 1", "Kleče/Hrastje - 1"),
        ("SELO 1 PRI ŽIREH", "Selo 1 pri Žireh"),
        ("ZG. RADOVNA", "Zg. Radovna"),
        ("SV. FLORIJAN", "Sv. Florijan"),
        ("MIRNA VAS - V. STRMICA", "Mirna vas - V. Strmica"),
        ("GABERNIK II", "Gabernik II"),
        ("TKK SRPENICA", "TKK Srpenica"),
        ("KRSINJI VRH", "Krsinji Vrh"),
        ("Osrednji del VS Postojna-Pivka", "Osrednji del VS Postojna-Pivka"),
        ("1002", "1002"),
        ("", ""),
    ],
)
def test_names_in_capitals_are_written_as_slovenian_writes_them(written, read):
    assert names.spelled(written) == read
