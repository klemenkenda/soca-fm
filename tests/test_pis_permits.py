"""Building permits (``ingest/pis_permits.py``). Every act here is invented; no real one belongs in the repository."""

import datetime as dt
import gzip
import io
import json
import sqlite3
import struct
import zipfile

import numpy as np
import pandas as pd
import pytest
import requests

from soca_fm import semantics
from soca_fm.ingest import common, pis_permits
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise, sources

PERMIT, SIMPLE = "Gradbeno dovoljenje", "Gradbeno dovoljenje za nezahteven objekt"
A, B, NOWHERE = (450_500.0, 100_500.0), (451_500.0, 100_500.0), (1.0, 1.0)  # two squares of 1 km side by side
DAY = pd.Timestamp


def blob(xy):
    return b"GP\x00\x01" + struct.pack("<i", 3794) + struct.pack("<BI2d", 1, 1, *xy)


def zipped(acts, srid=3794) -> bytes:
    """``acts``: (type, procedure, point, applied, final, started)."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE gpkg_contents (table_name TEXT, srs_id INTEGER)")
    c.execute("INSERT INTO gpkg_contents VALUES ('tocke_ua_zakljuceni', ?)", [srid])
    c.execute(
        "CREATE TABLE tocke_ua_zakljuceni (ID_UA INTEGER, UPRAVORGAN TEXT, VRSTUA TEXT, VRSTPOSNAZ TEXT, "
        "STEVZADEVE TEXT, DATZACPOS DATE, DATPRAVNOM DATE, DATZACGRAD DATE, GEOM BLOB)"
    )
    for i, (act, procedure, xy, *days) in enumerate(acts):
        row = [770_000 + i, "UE Izmišljena", act, procedure, f"351-{i}/2099", *days, blob(xy)]
        c.execute("INSERT INTO tocke_ua_zakljuceni VALUES (?,?,?,?,?,?,?,?,?)", row)
    c.commit()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("tocke_ua_zakljuceni.gpkg", c.serialize())
    return out.getvalue()


def square(x, y, name):
    ring = [[x, y], [x + 1000, y], [x + 1000, y + 1000], [x, y + 1000], [x, y]]
    return {"properties": {"NAZIV": name}, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def act(final="2024-03-10", applied="2024-01-10", started=None, xy=A, procedure=PERMIT, kind="Gradbeno dovoljenje"):
    return kind, procedure, xy, applied, final, started


class Provider:
    """The ministry's site: one answer for every request, and how often it was asked."""

    def __init__(self):
        self.asked, self.read, self.status, self.day, self.body = 0, 0, 200, "2026_12_20", b""

    def get(self, url, params=None, **kw):
        assert params == pis_permits.ASK
        self.asked += 1
        if self.status is None:
            raise requests.ConnectionError("https://example.invalid/?x=secret")
        return self

    status_code = property(lambda self: self.status)
    headers = property(lambda self: {"Content-Disposition": f'filename="Zakljuceni akti - tocke UA ({self.day}).zip"'})

    @property
    def content(self):
        self.read += 1
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return None


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    fc = {
        "crs": {"properties": {"name": "urn:ogc:def:crs:EPSG::3794"}},
        "features": [square(450_000, 100_000, "Žalec"), square(451_000, 100_000, "Bled")],
    }
    common.save_raw(gzip.compress(json.dumps(fc).encode()), "gurs_rpe", pis_permits.OUTLINES)
    p = Provider()
    p.root = tmp_path / "pis_permits"
    p.body = zipped([act()] * 6)
    said = {}
    monkeypatch.setattr(pis_permits, "get_session", lambda **k: said.update(k) or p)
    p.session = said
    return p


def run(day=(2026, 12, 21), **kw):
    o = default_options(pis_permits.SPEC, **kw)
    o.today = dt.date(*day)
    return pis_permits.run("acts", o)


def stored(p) -> pd.DataFrame:
    df = pd.read_parquet(p.root / "monthly.parquet")
    return df.assign(timestamp=df["timestamp"].dt.tz_localize(None))


def series(p, key) -> pd.Series:
    df = stored(p)
    return df[df["series_id"] == f"pis_permits:{key}"].set_index("timestamp")["value"]


def test_what_counts_as_a_permit():
    kind = pis_permits.kind_of
    assert kind("Gradbeno dovoljenje", "Gradbeno dovoljenje ( ZGO –1 )") == "permits"
    assert kind("Integralni postopek", "Integralni postopek izdaje gradbenega dovoljenja") == "permits"
    assert kind("Gradbeno dovoljenje", SIMPLE) == "simple_permits"
    for act_, procedure in (
        ("Gradbeno dovoljenje", "Sprememba in dopolnitev gradbenega dovoljenja "),
        ("Gradbeno dovoljenje", "Podaljšanje gradbenega dovoljenja"),
        ("Gradbeno dovoljenje", "Razveljavitev gradbenega dovoljenja"),
        ("Gradbeno dovoljenje", "Enotno dovoljenje za rušitev objekta"),
        ("Gradbeno dovoljenje", None),
        ("Legalizacija objekta", "Gradbeno dovoljenje za legalizacijo objektov"),
        ("Uporabno dovoljenje", "Uporabno dovoljenje"),
        ("Upravni akti, izdani v inšpekcijskem postopku", "Inšpekcijski postopek gradbena inšpekcija"),
        (None, None),
    ):
        assert kind(act_, procedure) is None


def test_a_point_in_a_hole_or_outside_is_in_no_area():
    outer = np.array([[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]], float)
    hole = np.array([[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]], float)
    x, y = np.array([1.0, 5.0, 11.0, 7.0, -1.0]), np.array([1.0, 5.0, 5.0, 5.0, 0.5])
    for block in (2, 500):
        assert pis_permits.inside(x, y, [outer, hole], block).tolist() == [True, False, False, True, False]


def test_nothing_that_leads_to_a_plot_is_kept(site):
    site.body = zipped([act()] * 5 + [act(xy=B, kind="Upravni akti, izdani v inšpekcijskem postopku")])
    assert run() == ["monthly"]
    files = {p.relative_to(site.root).as_posix() for p in site.root.rglob("*") if p.is_file()}
    assert files == {
        "files/acts.csv.gz", "files/counts_20261220.csv", "monthly.parquet", "series.jsonl", "_asked/asked.json",
    }  # fmt: skip
    acts = gzip.decompress((site.root / "files/acts.csv.gz").read_bytes()).decode()
    assert acts.splitlines()[0] == "kind,place,applied,final,started" and len(acts.splitlines()) == 6
    everything = acts + "".join((site.root / f).read_text("utf-8") for f in ("series.jsonl", "files/counts_20261220.csv"))
    for trace in ("351-", "77000", "450500", "100500", "Izmišljena", "inšpekcij", "bled,"):
        assert trace not in everything


def test_zero_unknown_few_and_incomplete_are_four_things(site):
    site.body = zipped(
        [act()] * 5                                                      # Žalec 2024: 5
        + [act("2025-05-05", "2025-01-01")] * 4                          # Žalec 2025: 4, not told
        + [act("2026-11-05", "2026-09-01"), act("2026-12-18", "2026-10-01")]
        + [act("2024-03-11", xy=B, procedure=SIMPLE)] * 5
    )  # fmt: skip
    run()
    month = series(site, "SI:permits")
    assert month[DAY("2024-03-01")] == 5 and month[DAY("2024-04-01")] == 0
    assert month.index.min() == DAY("2016-01-01") and month.index.max() == DAY("2026-12-01")  # nothing after the file
    df = stored(site)
    flagged = df[df["quality_flag"] == "provisional"]
    assert set(flagged["timestamp"]) == {DAY("2026-11-01"), DAY("2026-12-01")} and set(flagged["series_id"].str.split(":").str[1]) == {"SI"}
    year = series(site, "zalec:permits_year")
    assert year[DAY("2024-01-01")] == 5 and year[DAY("2023-01-01")] == 0
    assert DAY("2025-01-01") not in year.index and DAY("2026-01-01") not in year.index
    assert series(site, "SI:permits_year")[DAY("2025-01-01")] == 4  # the country's numbers are told whole
    assert series(site, "bled:permits_year")[DAY("2024-01-01")] == 0
    assert series(site, "bled:simple_permits_year")[DAY("2024-01-01")] == 5


def test_a_year_is_written_when_its_december_is_no_longer_open():
    d = pd.DataFrame({"kind": ["permits"], "place": ["bled"], "applied": [None], "final": ["2026-05-05"], "started": [None]})
    for published, last in (("2027-01-31", 2025), ("2027-02-01", 2026)):
        day = DAY(published)
        df = pis_permits.table(pis_permits.dated(d, day), day, ["bled"])
        assert df[df["series_id"] == "pis_permits:SI:permits_year"]["timestamp"].max().year == last


def test_impossible_dates_are_left_out_and_said(site, caplog):
    site.body = zipped(
        [act("2024-03-11", "2024-01-11")] * 5                 # 60 days
        + [act("2024-03-09", "2024-04-01")]                   # final before the application
        + [act("2024-03-09", "0221-01-01")]                   # counts, but its days do not
        + [act("2999-01-01", started="2923-03-28")]
        + [act("2024-03-09", None, started="2024-06-01")]
    )  # fmt: skip
    with caplog.at_level("WARNING"):
        run()
    assert series(site, "SI:permits_year")[DAY("2024-01-01")] == 7
    assert series(site, "SI:permit_days")[DAY("2024-03-01")] == 60
    assert series(site, "SI:starts_year").sum() == 1
    assert "final: 1 dates after" in caplog.text and "started: 1 dates after" in caplog.text
    assert "final: 1 dates before the application" in caplog.text


def test_days_need_five_permits(site):
    site.body = zipped([act()] * 4 + [act("2023-03-10", "2023-03-01")] * 5)
    run()
    days = series(site, "zalec:permit_days_year")
    assert days.to_dict() == {DAY("2023-01-01"): 9}
    assert series(site, "SI:permit_days").to_dict() == {DAY("2023-03-01"): 9}


def test_what_a_newer_file_no_longer_has_is_taken_back(site):
    site.body = zipped([act()] * 6 + [act("2023-05-05", "2023-01-01", xy=B)] * 20)
    run()
    assert series(site, "zalec:permits_year")[DAY("2024-01-01")] == 6
    site.body, site.day = zipped([act()] * 4 + [act("2023-05-05", "2023-01-01", xy=B)] * 20), "2026_12_27"
    run((2026, 12, 28))
    df = stored(site)
    gone = df[df["quality_flag"] == "invalid"]
    assert set(gone["series_id"]) == {"pis_permits:zalec:permits_year", "pis_permits:zalec:permit_days_year",
                                      "pis_permits:SI:permit_days", "pis_permits:SI:permit_days_year"}  # fmt: skip
    assert gone["value"].isna().all() and series(site, "SI:permits")[DAY("2024-03-01")] == 4
    # both weeks' counts are kept as made
    first, second = (pd.read_csv(site.root / f"files/counts_{d}.csv") for d in ("20261220", "20261227"))
    at = lambda d: d[(d["series_id"] == "pis_permits:SI:permits") & (d["timestamp"] == "2024-03-01")]["value"].item()  # noqa: E731
    assert (at(first), at(second)) == (6, 4)


def test_one_request_a_week_and_the_same_file_is_not_read_again(site):
    run((2026, 12, 21))
    assert site.session == {"retries": 0, "retry_429": False}
    for day in range(22, 28):
        assert run((2026, 12, day)) == []
    assert site.asked == 1
    assert run((2026, 12, 28)) == [] and (site.asked, site.read) == (2, 1)  # Monday: still the file of the 20th
    site.day = "2027_01_03"
    assert run((2027, 1, 4)) == ["monthly"] and (site.asked, site.read) == (3, 2)
    assert run((2027, 1, 4), dry_run=True) == [] and run((2027, 1, 11), dry_run=True) == ["acts"]


@pytest.mark.parametrize("status", [403, 429, 503, None])
def test_after_a_refusal_nothing_is_asked_until_the_next_day(site, status):
    site.status = status
    for _ in range(3):
        with pytest.raises(RuntimeError, match="not asked again before tomorrow|refused today") as e:
            run()
        assert "secret" not in str(e.value)
    assert site.asked == 1
    site.status = 200
    assert run((2026, 12, 22)) == ["monthly"] and site.asked == 2


def test_a_file_we_cannot_use_is_said_every_day_and_replaces_nothing(site):
    site.body = zipped([act()] * 20)
    run()
    before = (site.root / "files/acts.csv.gz").read_bytes()
    for body, why in (
        (zipped([act()] * 10), "10 permits in place of 20"),
        (zipped([act()] * 20, srid=3912), "expected 3794"),
        (zipped([act(xy=NOWHERE)] * 20), "in no municipality"),
        (zipped([act(kind="Building permit")]), "other names than we know"),
    ):
        site.body, site.day = body, "2026_12_27"
        (site.root / "_asked/asked.json").write_text(json.dumps({"published": "2026-12-20", "built": "2026-12-20"}))
        site.asked = 0
        for day in (28, 29):
            with pytest.raises((ValueError, RuntimeError), match=why):
                run((2026, 12, day))
        assert site.asked == 1 and (site.root / "files/acts.csv.gz").read_bytes() == before


def test_a_weekly_file_that_stands_still_is_an_error(site):
    run((2026, 12, 21))
    with pytest.raises(RuntimeError, match="stands still"):
        run((2027, 1, 11))


def test_without_the_municipalities_nothing_is_asked(site):
    (site.root.parent / "gurs_rpe" / "files" / pis_permits.OUTLINES).unlink()
    with pytest.raises(FileNotFoundError, match="gurs_rpe"):
        run()
    assert site.asked == 0


def test_every_series_finds_its_place_and_meaning_and_needs_a_login(site):
    run()
    metas = [json.loads(x) for x in (site.root / "series.jsonl").read_text("utf-8").splitlines()]
    assert len(metas) == 4 * 2 + 2 * 4
    n = {m["series_id"]: normalise.normalise("pis_permits", m, semantics.rows()) for m in metas}
    assert not [k for k, x in n.items() if x.review]
    one = n["pis_permits:zalec:permits_year"]
    assert (one.place.scheme, one.place.code, one.quantity_code) == ("obcina", "zalec", "building_permits")
    assert n["pis_permits:SI:permit_days"].quantity_code == "permit_duration"
    assert n["pis_permits:SI:permit_days"].statistic == "median"
    assert sources.ACCESS["pis_permits"][0] == "restricted"
