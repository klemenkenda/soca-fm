"""GURS register of property sales (Evidenca trga nepremičnin): what flats and houses are sold for.

product  JGP composite product                               size          what
sales    "Kupoprodajni posli za območje Slovenije po letih"  1-4 MB a year  a zip of CSVs per year: the deals, the
                                                                          parts of buildings and the land in them

GURS prepares the files through its download application JGP (``jgp.py``), by its own words weekly. A file
is kept under its year and the date in its name, ``raw/gurs_etn/files/sales_<yyyy>_<yyyymmdd>.zip``. This year's
and last year's are asked for once a week and fetched when their date is new; an older year is fetched once.

**No single deal leaves the raw files.** A deal has an address and a price, which can point to a person. What
is written is one table, ``monthly``, made anew from all files at every run, for every municipality and the country:

    gurs_etn:SI:flat_sales                 used flats sold in the month; for the country only
    gurs_etn:<obcina>:flat_sales_12m       used flats sold in the calendar year, in December; no row for 1 to 4
    gurs_etn:SI:flat_price_m2              median price per m2 of usable area, EUR; for the country only
    gurs_etn:<obcina>:flat_price_m2_12m    the same for the twelve months that end with this one
    gurs_etn:SI:house_sales                used houses sold in the month; for the country only
    gurs_etn:<obcina>:house_sales_12m      used houses sold in the calendar year, in December; no row for 1 to 4
    gurs_etn:<obcina>:house_price_12m      median price of a house with its land, twelve months, EUR

A median needs ``FEWEST`` sales, is rounded (``ROUND``), and is written only where no two of them give a single
deal away (``apart``): a small municipality has one value a year, in December. A municipality's count is given for whole calendar years, and
one below ``FEWEST`` is nowhere written: a missing year means 1 to 4 (from the year ``since`` in the series' metadata,
as two municipalities are younger than the register). Which deals count (``singles``): sold on the free market or at a voluntary auction,
not marked by GURS as another kind of deal; the whole of one flat or one house, with
nothing but parking spaces, garages, side rooms or land beside it, since a price for several things cannot be
divided; not newly built; within ``BOUNDS``; reported twice, once (``once``). The price is the one in the contract, with VAT where there is any. GURS gives
no price per m2 for houses with land, so there is none here.

**The month is that of the contract**, not that of the file: a file holds the deals registered in its year. Deals are
registered late (of the contracts of 2025, 83 % within 60 days of the end of the month, 94 % within 120), so
a month is written only ``LATE`` after its end, and only when the files of all that time are here (``complete``).
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import re
import zipfile
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from . import jgp, limits
from .common import RateLimiter, get_session, save_frame, source_dir, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta
from .textutil import slug

NAME = "gurs_etn"
DOMAIN = "socio"
DESCRIPTION = "GURS register of property sales: sales and median prices of flats and houses per municipality, monthly"
AUTH = None
PROVENANCE = dict(
    publisher="Geodetska uprava Republike Slovenije (GURS)",
    landing="https://www.gov.si/teme/trg-nepremicnin",
    endpoints=[jgp.api(127)],
    docs="https://www.e-prostor.gov.si/podrocja/trg-in-vrednosti-nepremicnin/trg-nepremicnin/",
    licence="CC BY 4.0. GURS general terms: the data are public information, free to use, share and adapt, "
    "commercially or not, when the source is named with the type of data and the date of the database",
    licence_short="CC BY 4.0",
    licence_url="https://www.e-prostor.gov.si/en/access-to-geodetic-data/",
    attribution="Surveying and Mapping Authority of the Republic of Slovenia, Real estate sales register[, <date>]; "
    "counts and medians by the project",
    notes="Deals as reported. GURS leaves the parties out. The way of reporting changed in the second half of 2013 and the "
    "first half of 2015: compare across them with care. Single deals are neither published nor shown.",
    watch=[],
    checked="2026-12-22",
)

HOME = ("SIFRA_KO", "STEVILKA_STAVBE", "STEVILKA_DELA_STAVBE")  # the number of a part of a building in the cadastre
SALES = jgp.api(127) + "321/"  # group "Kupoprodajni in najemni posli"
# the first month written is January of this year. The register began in 2007, but in 2008 three flats in five have no
# usable area, in 2009 one in five, and the prices of those that have one are well above what GURS published
START = 2010
FIRST_FILE = 2007
FEWEST = 5  # sales behind a median
LATE = pd.Timedelta(days=120)
WINDOW = 12  # months
TWICE = pd.Timedelta(days=60)  # a home sold again this soon is one sale that was reported twice
FLAT, HOUSE = 2, 1  # VRSTA_DELA_STAVBE
BESIDE = {3, 4, 14}  # parking space, garage, side rooms: sold with a flat or a house
MARKET = {1, 2}  # VRSTA_KUPOPRODAJNEGA_POSLA: free market, voluntary public auction
NOT_MARKET = {3}  # TRZNOST_POSLA: "another deal". Market deals "with unsuitable data" (2) count: so GURS marks nearly all of 2020 to 2022
ROUND = {FLAT: 10, HOUSE: 5_000}  # EUR per m2, EUR: the median of an odd number of sales is the price of one
SMALLEST = 10  # m2 of usable area: under it a flat's area is a typing error
BOUNDS = {FLAT: (200, 20_000), HOUSE: (5_000, 5_000_000)}  # EUR per m2, EUR per house
COUNTRY = "SI"
VARIABLES = {
    "flat_sales": ("Used flats sold", "sales", "sum"),
    "flat_price_m2": ("Price of used flats, median of the month", "EUR/m2", "median"),
    "flat_price_m2_12m": ("Price of used flats, median of the last 12 months", "EUR/m2", "median"),
    "flat_sales_12m": ("Used flats sold in the last 12 months", "sales", "sum"),
    "house_sales": ("Used houses sold", "sales", "sum"),
    "house_sales_12m": ("Used houses sold in the last 12 months", "sales", "sum"),
    "house_price_12m": ("Price of a used house, median of the last 12 months", "EUR", "median"),
}
YEARLY = ("flat_sales_12m", "house_sales_12m")  # what every municipality has, also without any row
# names of older files -> today's; a name that is neither here nor in the newest files belongs to no municipality
RENAMED = {
    "sv_trojica_v_slov_goricah": "sveta_trojica_v_slovenskih_goricah",
    "sveti_jurij_v_slov_goricah": "sveti_jurij_v_slovenskih_goricah",
}
# split off since the register began, with their first whole year in the files; Ankaran is in single rows of older ones,
# while its other sales of those years are still under Koper
YOUNGER = {"ankaran": 2015, "mirna": 2012}
_FILE = re.compile(r"^sales_(\d{4})_(\d{8})\.zip$")
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "sales",
            mode="periodic",
            every=dt.timedelta(days=7),
            job="gurs_etn",
            title="Property sales (GURS), weekly look",
            timeout=dt.timedelta(minutes=60),
            chunked=False,
        )
    ],
    aliases=[Alias("--start-year", to="start", year=True), Alias("--end-year", to="end", year=True)],
)


def held() -> dict[int, tuple[pd.Timestamp, Path]]:
    """{year: (date of the newest file on disk, the file)}"""
    out: dict[int, tuple[pd.Timestamp, Path]] = {}
    for p in sorted((source_dir(NAME) / "files").glob("sales_*.zip")):
        if m := _FILE.match(p.name):
            out[int(m[1])] = (pd.Timestamp(m[2]), p)  # sorted by date within a year
    return out


def _table(z: zipfile.ZipFile, what: str, columns: list[str]) -> pd.DataFrame:
    name = next((n for n in z.namelist() if n.endswith(".csv") and f"_KPP_{what}_" in n), None)
    if name is None:
        raise ValueError(f"no table {what} in the file: {z.namelist()}")
    return pd.read_csv(io.BytesIO(limits.member(z, name)), usecols=columns, dtype=str, encoding="utf-8-sig")


def singles(path: Path) -> pd.DataFrame:
    """The deals of one file that count: ``deal, kind, place, month, price`` (EUR per m2 of a flat, EUR of a house), and
    for ``once`` the ``day`` and the ``home``, the number of the part of the building in the cadastre."""
    with zipfile.ZipFile(path) as z:
        deals = _table(z, "POSLI", ["ID_POSLA", "VRSTA_KUPOPRODAJNEGA_POSLA", "DATUM_SKLENITVE_POGODBE",
                                    "POGODBENA_CENA_ODSKODNINA", "TRZNOST_POSLA"])  # fmt: skip
        parts = _table(z, "DELISTAVB", ["ID_POSLA", "OBCINA", *HOME, "VRSTA_DELA_STAVBE", "NOVOGRADNJA",
                                        "PRODANI_DELEZ_DELA_STAVBE", "UPORABNA_POVRSINA"])  # fmt: skip
    number = lambda s: pd.to_numeric(s, errors="coerce")  # noqa: E731
    deals = deals[
        number(deals["VRSTA_KUPOPRODAJNEGA_POSLA"]).isin(MARKET) & ~number(deals["TRZNOST_POSLA"]).isin(NOT_MARKET)
    ]
    kind = number(parts["VRSTA_DELA_STAVBE"])
    parts = parts.assign(kind=kind, main=kind.isin([FLAT, HOUSE]), other=~kind.isin(BESIDE))
    per = parts.groupby("ID_POSLA").agg(main=("main", "sum"), other=("other", "sum"))
    alone = per.index[(per["main"] == 1) & (per["other"] == 1)]
    d = parts[parts["main"] & parts["ID_POSLA"].isin(alone)].merge(deals, on="ID_POSLA")
    d = d[d["PRODANI_DELEZ_DELA_STAVBE"].isin(["1/1", "1"]) & (number(d["NOVOGRADNJA"]) != 1) & d["OBCINA"].notna()]
    price, area = number(d["POGODBENA_CENA_ODSKODNINA"]), number(d["UPORABNA_POVRSINA"])
    flat = d["kind"] == FLAT
    day = pd.to_datetime(d["DATUM_SKLENITVE_POGODBE"], format="%d.%m.%Y", errors="coerce")
    d = d.assign(
        day=day,
        home=d[HOME[0]].str.cat(d[list(HOME[1:])], sep="-"),
        price=price.where(~flat, (price / area).where(area >= SMALLEST)),
        month=day.dt.to_period("M"),
        place=d["OBCINA"].map(slug).replace(RENAMED),
    )
    low, high = (d["kind"].map({k: b[i] for k, b in BOUNDS.items()}) for i in (0, 1))
    d = d[d["price"].between(low, high) & d["month"].notna()]
    return d.rename(columns={"ID_POSLA": "deal"})[["deal", "kind", "place", "month", "price", "day", "home"]]


def once(deals: pd.DataFrame) -> pd.DataFrame:
    """Every sale once. Until the summer of 2013 two parties reported deals, and a quarter of the sales of single homes
    is in the register twice, under two numbers: the same home within days, mostly at the same price."""
    d = deals.drop_duplicates("deal", keep="last").sort_values(["home", "day", "deal"])
    again = d["home"].notna() & d["home"].eq(d["home"].shift()) & (d["day"] - d["day"].shift() <= TWICE)
    return d[~again].sort_index()


def suspicious(yearly: dict[int, float]) -> list[int]:
    """Years with less than half the sales of the years beside them. No market does that and comes back: a rule of ours
    does not fit the file any more (in 2020 to 2022 GURS gave nearly all deals a mark that we had left out)."""
    out = []
    for y, n in yearly.items():
        beside = [yearly[z] for z in (y - 1, y + 1) if z in yearly]
        if beside and n < sum(beside) / len(beside) / 2:
            out.append(y)
    return out


def complete(files: dict[int, pd.Timestamp]) -> pd.PeriodIndex:
    """The months whose deals are all in the files, but for the very late: from a month's first day until ``LATE``
    after its last, every year has its file, and the file of a year reaches to its date or the year's end."""
    out: list[pd.Period] = []
    for m in pd.period_range(f"{START}-01", max(files.values(), default=pd.Timestamp(START, 1, 1)), freq="M"):
        until = m.end_time.normalize() + LATE
        if all(y in files and min(until, pd.Timestamp(y, 12, 31)) <= files[y] for y in range(m.year, until.year + 1)):
            out.append(m)
    return pd.PeriodIndex(out, freq="M")


def apart(sales: pd.Series, windows: Iterable[pd.Period]) -> list[pd.Period]:
    """The windows that may be written for one place. Two windows that differ by one sale give its price away, so
    ``FEWEST`` sales must have come in, and as many dropped out, since the one written before. The window of a
    calendar year is what places are compared by: another is written only if enough drops out between it and
    December. Only months up to the window's own are looked at, so what is written does not change with time."""

    def sold(first: pd.Period, last: pd.Period) -> int:
        return int(sales[(sales.index >= first) & (sales.index <= last)].sum())

    out: list[pd.Period] = []
    for m in sorted(windows):
        december = pd.Period(year=m.year, month=12, freq="M")
        if m != december and sold(m - WINDOW + 1, december - WINDOW) < FEWEST:
            continue
        if out and (m - out[-1]).n < WINDOW:
            before = out[-1]
            if min(sold(before + 1, m), sold(before - WINDOW + 1, m - WINDOW)) < FEWEST:
                continue
        out.append(m)
    return out


def monthly(
    deals: pd.DataFrame, months: pd.PeriodIndex, places: Iterable[str], since: dict[str, int] | None = None
) -> pd.DataFrame:
    """``timestamp, series_id, value``. ``places``: the municipalities, which get a zero for a year in which nothing was
    sold; one of ``since`` has no value that looks at an earlier year. A sale in another place counts for the country."""
    if months.empty:
        return pd.DataFrame(columns=["timestamp", "series_id", "value"])
    deals = deals[deals["month"].isin(months)]
    every = [*sorted(places), COUNTRY]
    both = pd.concat([deals[deals["place"].isin(every)], deals.assign(place=COUNTRY)])
    out = []

    def add(variable: str, s: pd.Series) -> None:
        d = s.rename("value").reset_index()
        d["series_id"] = f"{NAME}:" + d["place"] + f":{variable}"
        out.append(d.assign(timestamp=d["month"].dt.to_timestamp())[["timestamp", "series_id", "value"]])

    def median(g, kind: int) -> pd.Series:
        got = g["price"].agg(["size", "median"])
        return (got.loc[got["size"] >= FEWEST, "median"] / ROUND[kind]).round() * ROUND[kind]

    grid = pd.MultiIndex.from_product([every, months], names=["place", "month"])
    for kind, word in ((FLAT, "flat"), (HOUSE, "house")):
        d = both[both["kind"] == kind]
        sales = d.groupby(["place", "month"]).size().reindex(grid, fill_value=0)
        add(f"{word}_sales", sales[sales.index.get_level_values("place") == COUNTRY].astype(float))
        if kind == FLAT:  # for the country only: beside a year of six sales, the median of five gives away the sixth
            add("flat_price_m2", median(d[d["place"] == COUNTRY].groupby(["place", "month"]), kind))
        # a deal counts in its own month and the eleven after it; a window needs all its months
        wide = pd.concat([d.assign(month=d["month"] + i) for i in range(WINDOW)])
        whole = [m for m in months if all(m - i in months for i in range(WINDOW))]
        name = "flat_price_m2_12m" if kind == FLAT else "house_price_12m"
        for y in sorted({m.year for m in whole if m.month == 12}):
            sold = sales[sales.index.get_level_values("month").year == y].groupby("place").sum()
            sold = sold[[y >= (since or {}).get(p, y) for p in sold.index]]
            sold = sold[(sold == 0) | (sold >= FEWEST)]
            sold.index = pd.MultiIndex.from_product([sold.index, [pd.Period(f"{y}-12", "M")]], names=["place", "month"])
            add(f"{word}_sales_12m", sold.astype(float))
        year = median(wide[wide["month"].isin(whole)].groupby(["place", "month"]), kind)
        year = year[[(m - WINDOW + 1).year >= (since or {}).get(p, 0) for p, m in year.index]]
        keep = [
            (p, m) for p, s in year.groupby(level="place") for m in apart(sales[p], s.index.get_level_values("month"))
        ]
        add(name, year[year.index.isin(keep)])
    return pd.concat(out, ignore_index=True).sort_values(["series_id", "timestamp"], ignore_index=True)


def taken_back(df: pd.DataFrame, before: pd.DataFrame, since: dict[str, int]) -> pd.DataFrame:
    """``df`` with a row without a value for everything that ``before`` had and it has not. A late sale can change which
    windows may be written, and the store keeps what no file takes back: an old window beside the new ones could differ
    from one of them by a single sale. ``since``: also every year before it, written until 23 Dec 2026."""
    had = before[["series_id", "timestamp"]].copy()
    had["timestamp"] = pd.to_datetime(had["timestamp"], utc=True).dt.tz_localize(None)
    old = [
        (f"{NAME}:{p}:{v}", day)
        for p, first in since.items()
        for v in VARIABLES if v.endswith("_12m")
        for day in pd.date_range("2008-01-01", f"{first}-11-01", freq="MS")
    ]  # fmt: skip
    known = {*before["series_id"], *df["series_id"]}
    old = [x for x in old if x[0] in known]
    had = pd.concat([had, pd.DataFrame(old, columns=["series_id", "timestamp"])]).drop_duplicates()
    here = pd.MultiIndex.from_frame(df[["series_id", "timestamp"]])
    gone = had[~pd.MultiIndex.from_frame(had).isin(here)]
    # the loader keeps a row without a value only when a flag says why
    out = pd.concat([df.assign(quality_flag=None), gone.assign(value=float("nan"), quality_flag="invalid")])
    return out.sort_values(["series_id", "timestamp"], ignore_index=True)


def _meta(series: Iterable[str], names: dict[str, str], since: dict[str, int], database: str) -> list[SeriesMeta]:
    out = []
    for sid in series:
        _, place, variable = sid.split(":")
        title, unit, statistic = VARIABLES[variable]
        region = {"region": COUNTRY} if place == COUNTRY else {"region": f"obcina:{place}", "region_name": names[place]}
        window: dict[str, object] = {"window": f"{WINDOW} months"} if variable.endswith("_12m") else {}
        if variable in YEARLY and place in since:
            window["since"] = since[place]
        if place == COUNTRY:
            window["database"] = database
        out.append(
            SeriesMeta(
                sid,
                domain=DOMAIN,
                variable=variable,
                unit=unit,
                period="1 year" if variable in YEARLY else "1 month",
                statistic=statistic,
                time_label="local_day",
                time_source="feed",
                extra={"title": title, **region, **window},
            )
        )
    return out


def _places(files: dict[int, tuple[pd.Timestamp, Path]]) -> tuple[dict[str, str], dict[str, int], set[str]]:
    """The municipalities of today, which are those of the two newest years, by the slug of their name; the first
    year of the younger ones; the names of older files that are none of them."""
    named: dict[int, dict[str, str]] = {}
    for y, (_, p) in files.items():
        with zipfile.ZipFile(p) as z:
            named[y] = {slug(n): n for n in _table(z, "DELISTAVB", ["OBCINA"])["OBCINA"].dropna().unique()}
    today = {k: n for y in sorted(files)[-2:] for k, n in named[y].items() if k not in RENAMED}
    since = {k: y for k, y in YOUNGER.items() if k in today}
    return today, since, {k for found in named.values() for k in found} - today.keys() - RENAMED.keys()


def build() -> list[str]:
    """The table ``monthly`` from all files on disk."""
    files = held()
    months = complete({y: day for y, (day, _) in files.items()})
    if months.empty:
        log.warning("[%s] no month is complete with the files on disk (%s)", NAME, sorted(files))
        return []
    deals = once(pd.concat([singles(p) for _, p in files.values()], ignore_index=True))
    names, since, strange = _places(files)
    if strange:
        log.warning("[%s] in no municipality of today, counted for the country only: %s", NAME, sorted(strange))
    df = monthly(deals, months, names, since)
    for v in YEARLY:
        whole = df[df["series_id"] == f"{NAME}:{COUNTRY}:{v}"]
        odd = suspicious(dict(zip(whole["timestamp"].dt.year, whole["value"], strict=True)))
        if odd:
            raise ValueError(f"{v}: far fewer sales in {odd} than in the years beside; look at the codes in the files")
    table = source_dir(NAME) / "monthly.parquet"
    before = pd.read_parquet(table) if table.exists() else df.head(0)
    df = taken_back(df, before, since)
    save_frame(df, NAME, "monthly")
    every = {*df["series_id"], *(f"{NAME}:{p}:{v}" for p in names for v in YEARLY)}
    write_series_meta(NAME, _meta(sorted(every), names, since, f"{max(day for day, _ in files.values()):%Y-%m-%d}"))
    log.info("[%s] %d sales, %s to %s, %d municipalities", NAME, len(deals), months[0], months[-1], len(names))
    return ["monthly"]


def run(product: str, opts: Options) -> list[str]:
    """Fetch what is new, then make the table. Returns the names written (in a dry run: the years asked for)."""
    first = max(opts.start.year if opts.start else FIRST_FILE, FIRST_FILE)
    last = min(opts.end.year if opts.end else opts.today.year, opts.today.year)
    have = held()
    # a year before last is done when its file was made after it ended
    years = [
        y for y in range(first, last + 1)
        if opts.force or y >= opts.today.year - 1 or y not in have or have[y][0].year == y
    ]  # fmt: skip
    if opts.dry_run:
        return [f"sales_{y}" for y in years]
    sess, lim = get_session(), RateLimiter(1.0)
    written = []
    for y in years:
        with lim:
            try:
                written.append(jgp.fetch(sess, NAME, SALES, f"sales_{y}", year=y))
            except jgp.NotPrepared:
                if y < opts.today.year:  # in January the new year has no file yet
                    raise
                log.info("[%s] no file for %d yet", NAME, y)
    return [x for x in written if x] + build()
