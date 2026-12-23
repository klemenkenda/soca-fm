"""Property sales (``ingest/gurs_etn.py``). Every deal here is invented; no real one belongs in the repository."""

import datetime as dt
import io
import json
import zipfile

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common, gurs_etn, jgp
from soca_fm.ingest.contract import default_options
from soca_fm.registry import entities, normalise

DEAL = "ID_POSLA,VRSTA_KUPOPRODAJNEGA_POSLA,DATUM_SKLENITVE_POGODBE,POGODBENA_CENA_ODSKODNINA,TRZNOST_POSLA"
PART = "ID_POSLA,OBCINA,VRSTA_DELA_STAVBE,NOVOGRADNJA,PRODANI_DELEZ_DELA_STAVBE,UPORABNA_POVRSINA,ULICA,SIFRA_KO,STEVILKA_STAVBE,STEVILKA_DELA_STAVBE"


def zipped(deals, parts) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for what, head, table in (("POSLI", DEAL, deals), ("DELISTAVB", PART, parts)):
            text = "\n".join([head, *(",".join(map(str, r)) for r in table)])
            z.writestr(f"ETN_SLO_2024_KPP_KPP_{what}_20250601.csv", text.encode("utf-8-sig"))
    return out.getvalue()


def flat(i, day="10.03.2024", home=None, price=100_000, area=50, place="ŽALEC", kind=1, market=5, new="", share="1/1", part=2):
    return (i, kind, day, price, market), (i, place, part, new, share, area, "Izmišljena ulica", 9999, 1, home or i)


def singles(tmp_path, *rows, beside=()):
    path = tmp_path / "f.zip"
    path.write_bytes(zipped([d for d, _ in rows], [p for _, p in rows] + list(beside)))
    return gurs_etn.singles(path).set_index("deal")["price"].to_dict()


def test_only_whole_single_used_market_sales_count(tmp_path):
    got = singles(
        tmp_path,
        flat(1),
        flat(2, kind=2),  # a voluntary auction
        flat(3, kind=3),  # an enforced sale
        flat(4, kind=4),  # within a family
        flat(5, market=2),  # a market deal "with unsuitable data": nearly all of 2020 to 2022
        flat(6, market=3),  # another kind of deal
        flat(7, new=1),
        flat(8, share="1/2"),
        flat(9, area=5),
        flat(10, area=""),
        flat(11, price=1),  # 0.02 EUR per m2
        flat(12, day=""),
        flat(13, part=1, price=200_000),  # a house: its price, not a price per m2
        flat(14),
        flat(15),
        flat(16, part=8),  # a shop
        beside=[
            (14, "ŽALEC", 3, "", "1/1", 12, ""),  # with a parking space
            (15, "ŽALEC", 2, "", "1/1", 60, ""),  # two flats for one price
        ],
    )
    assert got == {"1": 2000, "2": 2000, "5": 2000, "13": 200_000, "14": 2000}


def test_a_sale_reported_twice_counts_once(tmp_path):
    path = tmp_path / "f.zip"
    rows_ = [
        flat(1, day="10.03.2011", home=1),
        flat(2, day="14.03.2011", home=1),  # the other party's report
        flat(3, day="20.04.2011", home=1, price=101_000),  # and a corrected one
        flat(4, day="10.12.2011", home=1),  # sold again
        flat(5, day="10.03.2011", home=2),
    ]
    path.write_bytes(zipped([d for d, _ in rows_], [p for _, p in rows_]))
    deals_ = gurs_etn.singles(path)
    assert set(gurs_etn.once(pd.concat([deals_, deals_], ignore_index=True))["deal"]) == {"1", "4", "5"}
    nameless = deals_.assign(home=None)  # nothing says that they are the same
    assert len(gurs_etn.once(nameless)) == 5


def test_a_year_that_falls_out_of_line_stops_the_table():
    sales = {2018: 7652, 2019: 6991, 2020: 947, 2021: 270, 2022: 595, 2023: 3820, 2024: 3919, 2025: 6194}
    assert gurs_etn.suspicious(sales) == [2020, 2021, 2022]  # as it was on 23 Dec 2026
    assert gurs_etn.suspicious({2010: 6031, 2011: 5998, 2012: 5688, 2020: 100}) == []  # a fall of a third is a market
    assert gurs_etn.suspicious({2024: 6000, 2025: 2000}) == [2025] and gurs_etn.suspicious({2025: 0}) == []


def test_a_month_is_written_when_the_late_deals_are_in():
    day = pd.Timestamp
    months = gurs_etn.complete({2024: day("2026-11-21"), 2025: day("2026-11-21"), 2026: day("2026-11-21")})
    # 120 days after the end of June is 28 October; after the end of July, 28 November
    assert (str(months[0]), str(months[-1]), len(months)) == ("2024-01", "2026-06", 30)
    # the deals of the autumn are in the file of the next year: without it the year ends in August
    alone = gurs_etn.complete({2024: day("2026-11-21")})
    assert (str(alone[0]), str(alone[-1])) == ("2024-01", "2024-08")
    # a file made while its year ran says nothing of the rest of that year
    assert str(gurs_etn.complete({2024: day("2024-09-30")})[-1]) == "2024-05"
    assert gurs_etn.complete({}).empty


def deals(n, month="2024-03", price=2000.0, place="zalec", kind=gurs_etn.FLAT):
    return pd.DataFrame(
        {"deal": range(n), "kind": kind, "place": place, "month": pd.Period(month, "M"), "price": price}
    )


def test_a_median_needs_five_sales_and_a_window_all_its_months():
    months = pd.period_range("2024-01", "2025-03", freq="M")
    df = gurs_etn.monthly(pd.concat([deals(4), deals(1, "2024-12", 9000.0)]), months, ["zalec", "bled"])
    got = {k: g.set_index("timestamp")["value"] for k, g in df.groupby("series_id")}
    sales = got["gurs_etn:SI:flat_sales"]
    assert len(sales) == 15 and sales["2024-03-01"] == 4 and sales["2024-04-01"] == 0
    assert got["gurs_etn:bled:flat_sales_12m"].to_dict() == {pd.Timestamp("2024-12-01"): 0}
    assert got["gurs_etn:zalec:flat_sales_12m"].to_dict() == {pd.Timestamp("2024-12-01"): 5}
    assert "gurs_etn:zalec:flat_price_m2" not in got  # four sales, and one
    year = got["gurs_etn:zalec:flat_price_m2_12m"]
    assert year.to_dict() == {pd.Timestamp("2024-12-01"): 2000}  # January and February differ from it by no sale
    # with only eleven months no window is whole
    assert not any("12m" in k for k in gurs_etn.monthly(deals(9), months[:11], ["zalec"])["series_id"])


def test_one_to_four_sales_are_nowhere_written():
    months = pd.period_range("2023-01", "2025-03", freq="M")
    sold = [deals(n, f"2024-{n + 1:02d}", place=f"p{n}") for n in range(1, 8)] + [deals(3, "2025-02", place="p6")]
    sold.append(deals(9, "2024-03", place="no_such_place"))
    df = gurs_etn.monthly(pd.concat(sold), months, [f"p{n}" for n in range(8)], since={"p0": 2024})
    here = df[~df["series_id"].str.contains(":SI:")]
    counts = here[here["series_id"].str.endswith("sales_12m")]
    assert set(here["series_id"].str.split(":").str[2]) == {"flat_sales_12m", "house_sales_12m", "flat_price_m2_12m"}
    assert set(counts["timestamp"].dt.month) == {12}  # no other window, from which a month could be taken away
    flats = counts[counts["series_id"].str.contains("flat") & (counts["timestamp"] == "2024-12-01")]
    assert dict(zip(flats["series_id"].str.split(":").str[1], flats["value"], strict=True)) == {
        "p0": 0, "p5": 5, "p6": 6, "p7": 7
    }  # fmt: skip
    before = counts[counts["timestamp"] == "2023-12-01"]["series_id"]
    assert "gurs_etn:p1:flat_sales_12m" in set(before) and "gurs_etn:p0:flat_sales_12m" not in set(before)
    si = df[df["series_id"] == "gurs_etn:SI:flat_sales_12m"].set_index("timestamp")["value"]
    assert si["2024-12-01"] == 28 + 9  # a sale in a place unknown today counts for the country


def test_older_names_and_younger_municipalities(tmp_path):
    def file(year, *names):
        rows_ = [flat(i, day=f"05.03.{year}", place=n) for i, n in enumerate(names)]
        p = tmp_path / f"sales_{year}.zip"
        p.write_bytes(zipped([d for d, _ in rows_], [q for _, q in rows_]))
        return pd.Timestamp("2026-11-21"), p

    files = {
        2010: file(2010, "ŽALEC", "SV. TROJICA V SLOV. GORICAH", "NEKJE"),
        2015: file(2015, "ŽALEC", "ANKARAN"),
        2025: file(2025, "ŽALEC", "ANKARAN", "SVETA TROJICA V SLOVENSKIH GORICAH"),
        2026: file(2026, "ŽALEC", "BLED"),
    }
    today, since, strange = gurs_etn._places(files)
    assert set(today) == {"zalec", "ankaran", "bled", "sveta_trojica_v_slovenskih_goricah"}
    assert since == {"ankaran": 2015} and strange == {"nekje"}
    # the names are in capitals: another source's name for the same municipality is the one shown, in any order
    meta = gurs_etn._meta(["gurs_etn:zalec:flat_sales_12m"], today, since, "2026-11-21")[0]
    raw = {"series_id": meta.series_id, "region": "obcina:zalec", "region_name": "ŽALEC"}
    ours, _ = normalise.place_of("gurs_etn", raw)
    theirs, _ = normalise.place_of("sos112", {**raw, "region_name": "Žalec (municipality)"})
    for order in ([ours, theirs], [theirs, ours]):
        assert [c.head.name for c in entities.clusters(order)] == ["Žalec"]
    assert "sveta_trojica_v_slovenskih_goricah" in set(gurs_etn.singles(files[2010][1])["place"])


def test_what_a_newer_table_no_longer_gives_is_taken_back():
    """What the store holds after two loads is what the second one gives."""
    months = pd.period_range("2023-01", "2025-06", freq="M")
    first = gurs_etn.monthly(pd.concat([deals(5, "2023-02"), deals(6, "2024-02")]), months, ["zalec"])
    # GURS has corrected two deals of 2023: four are left, which is no number and no price
    second = gurs_etn.monthly(pd.concat([deals(4, "2023-02"), deals(6, "2024-02")]), months, ["zalec"])
    window = pd.DataFrame(  # as written on the first day, for a municipality between two Decembers
        {"series_id": "gurs_etn:zalec:flat_price_m2_12m", "timestamp": [pd.Timestamp("2024-05-01")], "value": 2100.0}
    )
    table = gurs_etn.taken_back(first, first.head(0), {})
    assert table["value"].notna().all()
    table, store = pd.concat([table, window]), {}
    store.update({(s, t): v for s, t, v in table[["series_id", "timestamp", "value"]].itertuples(index=False)})
    for df in (second, second):
        table = gurs_etn.taken_back(df, table, {})
        assert (table["value"].isna() == (table["quality_flag"] == "invalid")).all()
        store.update({(s, t): v for s, t, v in table[["series_id", "timestamp", "value"]].itertuples(index=False)})
    left = {k: v for k, v in store.items() if v == v}
    assert left == {(s, t): v for s, t, v in second[["series_id", "timestamp", "value"]].itertuples(index=False)}
    here = {(s.split(":")[2], str(t)[:7]) for s, t in left if ":zalec:flat" in s}
    assert here == {("flat_sales_12m", "2024-12"), ("flat_price_m2_12m", "2024-12")}
    # the years before a municipality was one are taken back also when no table on disk has them
    young = gurs_etn.taken_back(second, second.head(0), {"zalec": 2010, "bled": 2010})
    gone = young[young["value"].isna()]
    assert set(gone["series_id"]) == {"gurs_etn:zalec:flat_sales_12m", "gurs_etn:zalec:house_sales_12m", "gurs_etn:zalec:flat_price_m2_12m"}
    assert (str(gone["timestamp"].min())[:7], str(gone["timestamp"].max())[:7]) == ("2008-01", "2010-11")


def test_every_year_with_five_sales_has_its_price_and_no_two_values_share_a_sale():
    months = pd.period_range("2022-01", "2026-06", freq="M")
    rows_ = [
        deals((i * 7 + n) % (n + 2), str(m), place=f"p{n}", kind=kind, price=price)
        for kind, price in ((gurs_etn.FLAT, 2000.0), (gurs_etn.HOUSE, 100_000.0))
        for n in range(5)
        for i, m in enumerate(months)
    ]
    df = gurs_etn.monthly(pd.concat(rows_), months, [f"p{n}" for n in range(5)])
    here = df[~df["series_id"].str.contains(":SI:")]
    assert set(here["timestamp"].dt.month) == {12}
    for sales, price in (("flat_sales_12m", "flat_price_m2_12m"), ("house_sales_12m", "house_price_12m")):
        of = {
            v: {(s.split(":")[1], t.year) for s, t, n in x.itertuples(index=False) if n >= 5}
            for v in (sales, price)
            for x in [here.loc[here["series_id"].str.endswith(":" + v), ["series_id", "timestamp", "value"]]]
        }
        assert of[sales] == of[price] and len(of[price]) >= 12
    country = df[df["series_id"] == "gurs_etn:SI:flat_price_m2_12m"]
    assert len(country) == len(months) - 11  # the country keeps its windows


def overlapping(table, sold):
    """Pairs of written 12-month medians that share months, with the sales between them."""
    t = {k: g.set_index(g["timestamp"].dt.to_period("M"))["value"] for k, g in table.groupby("series_id")}
    for key, medians in t.items():
        if key.endswith("_12m") and "price" in key:
            _, place, what = key.split(":")
            here = sold[sold["kind"] == (gurs_etn.FLAT if "flat" in what else gurs_etn.HOUSE)]
            here = here if place == "SI" else here[here["place"] == place]
            counts = here.groupby("month").size().reindex(pd.period_range("2023-01", "2026-12", freq="M"), fill_value=0)
            for a, b in ((a, b) for a in medians.index for b in medians.index if a < b and (b - a).n < 12):
                yield key, a, b, counts[a + 1 : b].sum(), counts[a - 11 : b - 12].sum()


def test_counts_beside_medians_give_no_single_sale_away():
    months = pd.period_range("2024-01", "2025-12", freq="M")
    # five sales in the first year, then one more in March: with a median for March its price would be known
    one_more = pd.concat([deals(5, "2024-06", 2000.0), deals(1, "2025-03", 9000.0)])
    got = gurs_etn.monthly(one_more, months, ["zalec"])
    here = got[got["series_id"] == "gurs_etn:zalec:flat_price_m2_12m"]
    assert [str(x)[:7] for x in here["timestamp"]] == ["2024-12"]
    counts = got[got["series_id"] == "gurs_etn:zalec:flat_sales_12m"]
    assert counts["value"].to_list() == [5]  # that there was one in 2025 is not written
    # places of all sizes, both kinds: judged by what a reader sees
    many = [
        deals((i * size + size) % (size + 2), str(m), 1000.0 + 37 * i, f"p{size}", kind)
        for size in range(1, 12) for i, m in enumerate(months) for kind in (gurs_etn.FLAT, gurs_etn.HOUSE)
    ]  # fmt: skip
    many = pd.concat(many)
    pairs = list(overlapping(gurs_etn.monthly(many, months, [f"p{s}" for s in range(1, 12)]), many))
    assert len(pairs) > 50 and all(came >= 5 and went >= 5 for *_, came, went in pairs)


def test_prices_are_rounded_and_a_months_median_is_for_the_country_alone():
    months = pd.period_range("2024-01", "2024-12", freq="M")
    both = pd.concat([deals(5, price=2004.0), deals(5, price=203_100.0, kind=gurs_etn.HOUSE)])
    got = gurs_etn.monthly(both, months, ["zalec"]).set_index("series_id")["value"]
    assert got["gurs_etn:SI:flat_price_m2"] == got["gurs_etn:zalec:flat_price_m2_12m"] == 2000
    assert got["gurs_etn:zalec:house_price_12m"] == 205_000 and "gurs_etn:zalec:flat_price_m2" not in got


class Resp:
    def __init__(self, js=None, content=b"", status=200):
        self.js, self.content, self.status_code = js, content, status

    def json(self):
        return self.js

    def raise_for_status(self):
        assert self.status_code < 400

    def iter_content(self, n):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return None


@pytest.fixture
def jgp_answers(tmp_path, monkeypatch):
    """GURS with a file for 2024 and 2025 and none yet for 2026."""
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    rows_ = [flat(100 * m + i, day=f"05.{m:02d}.2024") for m in range(1, 13) for i in range(5)]
    body = zipped([d for d, _ in rows_], [p for _, p in rows_])
    asked = []

    class S:
        def get(self, url, params=None, **kw):
            year = (params or {}).get("filterYear")
            asked.append((url.rsplit("/", 1)[-1], year))
            if year == "2026":
                return Resp(status=404)
            if url.endswith("/result"):
                name = f"ETN_SLO_{year}_KPP_20260103.zip"
                return Resp({"statusText": "OK", "file": {"name": name}, "fileSize": len(body)})
            return Resp({"url": "https://example.invalid/x"}) if url.endswith("/file") else Resp(content=body)

    monkeypatch.setattr(gurs_etn, "get_session", lambda *a, **k: S())
    return tmp_path, asked


def options(**kw):
    o = default_options(gurs_etn.SPEC, start=dt.date(2024, 1, 1), **kw)
    o.today = dt.date(2026, 1, 5)
    return o


def test_a_run_writes_one_table_and_no_single_deal(jgp_answers):
    root, asked = jgp_answers
    assert gurs_etn.run("sales", options()) == ["sales_2024_20260103.zip", "sales_2025_20260103.zip", "monthly"]
    asked.clear()
    assert gurs_etn.run("sales", options()) == ["monthly"]
    assert asked == [("result", "2025"), ("result", "2026")]  # 2024 has ended and is here
    raw = root / "gurs_etn"
    df = pd.read_parquet(raw / "monthly.parquet")
    assert sorted(df.columns) == ["quality_flag", "series_id", "timestamp", "value"] and df["value"].notna().all()
    got = df[df["series_id"] == "gurs_etn:SI:flat_price_m2"]
    assert len(got) == 12 and set(got["value"]) == {2000.0}
    metas = [json.loads(x) for x in (raw / "series.jsonl").read_text("utf-8").splitlines()]
    assert "Izmišljena" not in json.dumps(metas, ensure_ascii=False)
    # nothing finer than the municipality in a key or beside it
    assert {k.split(":")[1] for k in df["series_id"]} == {"SI", "zalec"}
    assert {m["database"] for m in metas if ":SI:" in m["series_id"]} == {"2026-01-03"}
    assert all(set(m) & {"address", "street", "settlement"} == set() and m.get("lat") is None for m in metas)
    n = {m["series_id"]: normalise.normalise("gurs_etn", m, semantics.rows()) for m in metas}
    one, si = n["gurs_etn:zalec:flat_price_m2_12m"], n["gurs_etn:SI:flat_sales"]
    assert (one.place.scheme, one.place.code, one.quantity_code, one.statistic) == (
        "obcina",
        "zalec",
        "flat_price",
        "median",
    )
    assert si.place.type == "country" and si.quantity_code == "property_sales" and not one.review and not si.review


def test_a_year_that_has_ended_must_have_its_file(jgp_answers):
    o = options()
    o.today = dt.date(2027, 2, 1)
    with pytest.raises(jgp.NotPrepared):
        gurs_etn.run("sales", o)


def test_no_table_is_written_when_a_year_falls_out_of_line(jgp_answers, monkeypatch):
    root, _ = jgp_answers
    gurs_etn.run("sales", options())
    before = (root / "gurs_etn" / "monthly.parquet").read_bytes()
    monkeypatch.setattr(gurs_etn, "suspicious", lambda yearly: [2024])
    with pytest.raises(ValueError, match=r"far fewer sales in \[2024\]"):
        gurs_etn.run("sales", options())
    assert (root / "gurs_etn" / "monthly.parquet").read_bytes() == before
