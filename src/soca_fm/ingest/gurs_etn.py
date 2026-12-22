"""GURS register of property sales (Evidenca trga nepremičnin): what flats and houses are sold for.

product  JGP composite product                               size          what
sales    "Kupoprodajni posli za območje Slovenije po letih"  1-4 MB a year  a zip of CSVs per year: the deals, the
                                                                          parts of buildings and the land in them

GURS prepares the files through its download application JGP (``jgp.py``), by its own words weekly. A file
is kept under its year and the date in its name, ``raw/gurs_etn/files/sales_<yyyy>_<yyyymmdd>.zip``. This year's
and last year's are asked for once a month and fetched when their date is new; an older year is fetched once.

**No single deal leaves the raw files.** A deal has an address and a price, which can point to a person. What
is written is one table, ``monthly``, made anew from all files at every run, for every municipality and the country:

    gurs_etn:<obcina>:flat_sales           used flats sold in the month
    gurs_etn:SI:flat_price_m2              median price per m2 of usable area, EUR; for the country only
    gurs_etn:<obcina>:flat_price_m2_12m    the same for the twelve months that end with this one
    gurs_etn:<obcina>:house_sales          used houses sold in the month
    gurs_etn:<obcina>:house_price_12m      median price of a house with its land, twelve months, EUR

A median needs ``FEWEST`` sales, is rounded (``ROUND``), and is written only where no two of them give a single
deal away (``apart``): a small municipality has one value a year, in December. Which deals count (``singles``): sold on the free market or at a voluntary auction,
not marked by GURS as another kind of deal or as having unsuitable data; the whole of one flat or one house, with
nothing but parking spaces, garages, side rooms or land beside it, since a price for several things cannot be
divided; not newly built; within ``BOUNDS``. The price is the one in the contract, with VAT where there is any. GURS gives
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

SALES = jgp.api(127) + "321/"  # group "Kupoprodajni in najemni posli"
START = 2008  # the first month written is January of this year: the register began in 2007, and that year is thin
FIRST_FILE = 2007
FEWEST = 5  # sales behind a median
LATE = pd.Timedelta(days=120)
WINDOW = 12  # months
FLAT, HOUSE = 2, 1  # VRSTA_DELA_STAVBE
BESIDE = {3, 4, 14}  # parking space, garage, side rooms: sold with a flat or a house
MARKET = {1, 2}  # VRSTA_KUPOPRODAJNEGA_POSLA: free market, voluntary public auction
NOT_MARKET = {2, 3}  # TRZNOST_POSLA: a market deal with unsuitable data, another deal
ROUND = {FLAT: 10, HOUSE: 5_000}  # EUR per m2, EUR: the median of an odd number of sales is the price of one
SMALLEST = 10  # m2 of usable area: under it a flat's area is a typing error
BOUNDS = {FLAT: (200, 20_000), HOUSE: (5_000, 5_000_000)}  # EUR per m2, EUR per house
COUNTRY = "SI"
VARIABLES = {
    "flat_sales": ("Used flats sold", "sales", "sum"),
    "flat_price_m2": ("Price of used flats, median of the month", "EUR/m2", "median"),
    "flat_price_m2_12m": ("Price of used flats, median of the last 12 months", "EUR/m2", "median"),
    "house_sales": ("Used houses sold", "sales", "sum"),
    "house_price_12m": ("Price of a used house, median of the last 12 months", "EUR", "median"),
}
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
            every=dt.timedelta(days=30),
            job="gurs_etn",
            title="Property sales (GURS), monthly",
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
    """The deals of one file that count: ``deal, kind, place, month, price`` (EUR per m2 of a flat, EUR of a house)."""
    with zipfile.ZipFile(path) as z:
        deals = _table(z, "POSLI", ["ID_POSLA", "VRSTA_KUPOPRODAJNEGA_POSLA", "DATUM_SKLENITVE_POGODBE",
                                    "POGODBENA_CENA_ODSKODNINA", "TRZNOST_POSLA"])  # fmt: skip
        parts = _table(z, "DELISTAVB", ["ID_POSLA", "OBCINA", "VRSTA_DELA_STAVBE", "NOVOGRADNJA",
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
    d = d.assign(
        price=price.where(~flat, (price / area).where(area >= SMALLEST)),
        month=pd.to_datetime(d["DATUM_SKLENITVE_POGODBE"], format="%d.%m.%Y", errors="coerce").dt.to_period("M"),
        place=d["OBCINA"].map(slug),
    )
    low, high = (d["kind"].map({k: b[i] for k, b in BOUNDS.items()}) for i in (0, 1))
    d = d[d["price"].between(low, high) & d["month"].notna()]
    return d.rename(columns={"ID_POSLA": "deal"})[["deal", "kind", "place", "month", "price"]]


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


def monthly(deals: pd.DataFrame, months: pd.PeriodIndex, places: Iterable[str]) -> pd.DataFrame:
    """``timestamp, series_id, value``. ``places``: the municipalities that get a zero where nothing was sold."""
    if months.empty:
        return pd.DataFrame(columns=["timestamp", "series_id", "value"])
    deals = deals[deals["month"].isin(months)]
    both = pd.concat([deals, deals.assign(place=COUNTRY)])
    every = [*sorted(places), COUNTRY]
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
        add(f"{word}_sales", sales.astype(float))
        if kind == FLAT:  # for the country only: beside a year of six sales, the median of five gives away the sixth
            add("flat_price_m2", median(d[d["place"] == COUNTRY].groupby(["place", "month"]), kind))
        # a deal counts in its own month and the eleven after it; a window needs all its months
        wide = pd.concat([d.assign(month=d["month"] + i) for i in range(WINDOW)])
        whole = [m for m in months if all(m - i in months for i in range(WINDOW))]
        name = "flat_price_m2_12m" if kind == FLAT else "house_price_12m"
        year = median(wide[wide["month"].isin(whole)].groupby(["place", "month"]), kind)
        keep = [
            (p, m) for p, s in year.groupby(level="place") for m in apart(sales[p], s.index.get_level_values("month"))
        ]
        add(name, year[year.index.isin(keep)])
    return pd.concat(out, ignore_index=True).sort_values(["series_id", "timestamp"], ignore_index=True)


def _meta(series: Iterable[str], names: dict[str, str]) -> list[SeriesMeta]:
    out = []
    for sid in series:
        _, place, variable = sid.split(":")
        title, unit, statistic = VARIABLES[variable]
        region = {"region": COUNTRY} if place == COUNTRY else {"region": f"obcina:{place}", "region_name": names[place]}
        window = {"window": f"{WINDOW} months"} if variable.endswith("_12m") else {}
        out.append(
            SeriesMeta(
                sid,
                domain=DOMAIN,
                variable=variable,
                unit=unit,
                period="1 month",
                statistic=statistic,
                time_label="local_day",
                time_source="feed",
                extra={"title": title, **region, **window},
            )
        )
    return out


def build() -> list[str]:
    """The table ``monthly`` from all files on disk."""
    files = held()
    months = complete({y: day for y, (day, _) in files.items()})
    if months.empty:
        log.warning("[%s] no month is complete with the files on disk (%s)", NAME, sorted(files))
        return []
    deals = pd.concat([singles(p) for _, p in files.values()]).drop_duplicates("deal", keep="last")
    names: dict[str, str] = {}
    for _, p in files.values():
        with zipfile.ZipFile(p) as z:
            for n in _table(z, "DELISTAVB", ["OBCINA"])["OBCINA"].dropna().unique():
                names[slug(n)] = n
    df = monthly(deals, months, names)
    save_frame(df, NAME, "monthly")
    write_series_meta(NAME, _meta(df["series_id"].unique(), names))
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
