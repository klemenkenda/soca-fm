"""Sun, water and the price of electricity (dashboard "sun-price", D-156).

- ``day``: one day by the hour: load, output by kind, what comes over the borders, and the price.
- ``years``: from April to September of each year, the price of each hour of the day against the day's mean, and how
  much the other sources have to rise in the evening. Years before and after 1 September 2025 are compared only in
  load less sun and wind, where the newly counted solar plants cancel out.
- ``sun``: what goes together with 100 MW more sun. Of the imports the result of the study, fixed; of the prices here and
  in the neighbouring countries calculated here, once the store has all of them (D-179).

Everything is from Energy-Charts, CC BY 4.0. Its price of Croatia is for private use only, so it is not used.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from soca_fm.power_grid import ZONE, bounds
from soca_fm.store import read
from soca_fm.store.queries import registry

HOUR = dt.timedelta(hours=1)
POWER = "ec:si:public_power:"
LOAD, SOLAR, WIND = POWER + "load", POWER + "solar", POWER + "wind_onshore"
PRICE = "ec:si:price_day_ahead"
KINDS: dict[str, tuple[str, ...]] = {
    "nuclear": ("nuclear",), "coal": ("fossil_brown_coal___lignite",), "gas": ("fossil_gas",),
    "hydro": ("hydro_run_of_river",), "pumped_storage": ("hydro_pumped_storage",), "solar": ("solar",),
    "other": ("wind_onshore", "biomass", "waste", "fossil_oil", "other_renewables", "others"),
}  # fmt: skip
# what comes over each border and over all, in GW; plus is into Slovenia
ALL = "ec:si:cbpf:sum"
BORDERS = {"AT": "ec:si:cbpf:austria", "HR": "ec:si:cbpf:croatia", "HU": "ec:si:cbpf:hungary", "IT": "ec:si:cbpf:italy"}
# the price in the bidding zones of the neighbours
NEAR = {"AT": "ec:at:price_day_ahead", "HU": "ec:hu:price_day_ahead", "IT": "ec:it_north:price_day_ahead"}

FIRST_DAY, FIRST_YEAR = dt.date(2015, 1, 1), 2018
SUMMER = (4, 9)  # the months, from April to September
RISE = 3  # hours
EVENING = (16, 22)  # an hour of the rise begins from here to here, by the clock in Slovenia
FEWEST = 60  # days: a year with fewer in this summer is not shown yet
# MW: the country never takes so little, so a smaller load is an error of the source (3 hours since 2018)
LEAST = 450

# the study: the hours that begin from the first to before the second
FROM, TO = dt.datetime(2025, 8, 31, 22, tzinfo=dt.UTC), dt.datetime(2026, 12, 19, 23, tzinfo=dt.UTC)
STUDIED = dt.date(2026, 12, 24)
MORE = 100  # MW of sun
INPUTS = (SOLAR, LOAD, POWER + "hydro_run_of_river", POWER + "nuclear")  # the sun is the first
DRAWS, SEED = 1000, 1
# the change of what comes over the borders, in MW, with the 95 % range (D-156); `fit` gives the same from the store
IMPORTS = (
    ("all", -92.4, -98.1, -86.5), ("AT", -40.1, -67.9, -15.9), ("HR", -15.7, -41.9, 12.6),
    ("HU", -13.2, -22.3, -3.0), ("IT", -23.4, -40.1, -7.0),
)  # fmt: skip

Answer = tuple[dict[str, Any], set[int]]


def keys(view: str) -> list[str]:
    """The series behind a part of the dashboard: "day", "price", "evening" or "imports"."""
    of = {
        "price": [PRICE],
        "evening": [LOAD, SOLAR, WIND],
        "imports": [*INPUTS, ALL, *BORDERS.values(), PRICE, *NEAR.values()],
    }
    return of.get(view) or [LOAD, *(POWER + k for of in KINDS.values() for k in of), ALL, *BORDERS.values(), PRICE]


def _odd(conn: Any, access: Any, first: dt.datetime, end: dt.datetime) -> pd.DatetimeIndex:
    """The hours whose load is wrong at the source and marked so (D-215)."""
    return pd.DatetimeIndex([t for _, t in registry.marked(conn, access, [LOAD], "suspect", first, end)], tz="UTC")


def _hours(conn: Any, access: Any, found: Mapping[str, Any], first: dt.datetime, end: dt.datetime) -> pd.DataFrame:
    """A column for every series, a row for every hour from ``first`` to before ``end``: the mean of the hour.
    A load that is wrong at the source is left out."""
    times = pd.date_range(first, end - HOUR, freq="h")
    ids = {int(s["series_id"]): key for key, s in found.items()}
    rows = read.read_series(list(ids), first, end - HOUR, access=access, resolution="1h", conn=conn)
    if rows.empty:
        return pd.DataFrame(index=times, columns=list(found), dtype=float)
    wide = rows.assign(key=rows["series_id"].map(ids)).pivot_table(index="ts", columns="key", values="value")
    wide = wide.reindex(index=times, columns=list(found)).astype(float)
    if LOAD in wide:
        wide.loc[wide.index.isin(_odd(conn, access, first, end)), LOAD] = float("nan")
    return wide


def _list(column: pd.Series | None, times: float = 1, digits: int = 0) -> list[float | None]:
    if column is None:
        return []
    return [None if pd.isna(v) else round(float(v) * times, digits) for v in column]


def _sources(found: Mapping[str, Any]) -> set[int]:
    return {int(s["source_id"]) for s in found.values()}


# ------------------------------------------------------------------ one day
def day(conn: Any, access: Any, on: dt.date) -> Answer:
    found = registry.series_of_keys(conn, access, keys("day"))
    frame = _hours(conn, access, found, *bounds(on))
    newest = registry.newest(conn, access, LOAD)
    kinds = {}
    for name, of in KINDS.items():
        parts = [POWER + k for k in of if POWER + k in frame]
        if parts:  # a kind without a value counts as nothing only while another of the group has one
            kinds[name] = _list(frame[parts].sum(axis=1, min_count=1))
    return {
        "date": on, "first": bounds(on)[0], "first_day": FIRST_DAY,
        "last_day": newest["ts"].astimezone(ZONE).date() if newest else None,
        "load": _list(frame[LOAD].where(frame[LOAD] >= LEAST) if LOAD in frame else None),
        "kinds": kinds,
        "imports": _list(frame.get(ALL), 1000),
        "borders": {c: _list(frame[key], 1000) for c, key in BORDERS.items() if key in frame},
        "price": _list(frame.get(PRICE), digits=2), "left_out": len(_odd(conn, access, *bounds(on))),
    }, _sources(found)  # fmt: skip


# ------------------------------------------------------------------ the summers
def _summer(frame: pd.DataFrame) -> pd.DataFrame:
    """The hours of the months of ``SUMMER``, with their hour, day and year by the clock in Slovenia."""
    local = pd.DatetimeIndex(frame.index).tz_convert(ZONE)
    dated = frame.assign(hour=local.hour, day=local.date, year=local.year)
    return dated[(local.month >= SUMMER[0]) & (local.month <= SUMMER[1])]


def shapes(price: pd.Series) -> dict[int, list[float | None]]:
    """Of each summer the mean price of every local hour, in % of the mean of these 24."""
    of: dict[int, list[float | None]] = {}
    for year, rows in _summer(price.dropna().to_frame("v")).groupby("year"):
        means = rows.groupby("hour")["v"].mean().reindex(range(24))
        of[int(year)] = _list(means / means.mean(), 100, 1)  # type: ignore[call-overload]
    return of


def rises(rest: pd.Series) -> dict[int, dict[str, Any]]:
    """Of each summer the largest rise within ``RISE`` hours of each evening: the middle, and where 8 of 10 days lie."""
    rows = _summer((rest - rest.shift(RISE)).to_frame("v")).dropna(subset=["v"])
    most = rows[rows["hour"].between(*EVENING)].groupby(["year", "day"])["v"].max()
    of = {}
    for year, days in most.groupby(level="year"):
        found = dict(zip(("low", "middle", "high"), days.quantile([0.1, 0.5, 0.9]), strict=True))
        of[int(year)] = {"days": len(days), **{k: int(v + 0.5) for k, v in found.items()}}  # type: ignore[call-overload]
    return of


def years(conn: Any, access: Any, today: dt.date) -> Answer:
    found = registry.series_of_keys(conn, access, [LOAD, SOLAR, WIND, PRICE])
    first = bounds(dt.date(FIRST_YEAR, SUMMER[0], 1))[0]
    frame = _hours(conn, access, found, first - RISE * HOUR, bounds(today + dt.timedelta(days=1))[1])
    evenings = rises(frame[LOAD] - frame[SOLAR] - frame[WIND]) if {LOAD, SOLAR, WIND} <= set(frame) else {}
    prices = shapes(frame[PRICE]) if PRICE in frame else {}
    rows = [
        {"year": y, "over": today > dt.date(y, SUMMER[1], 30), "evening": evenings[y], "price": prices.get(y, [])}
        for y in sorted(evenings)
        if evenings[y]["days"] >= FEWEST
    ]
    odd = pd.Series(index=_odd(conn, access, first, bounds(today)[1]), dtype=float).to_frame("v")
    return {"years": rows, "left_out": len(_summer(odd))}, _sources(found)


# ------------------------------------------------------------------ 100 MW more sun
def fit(inputs: pd.DataFrame, outcomes: pd.DataFrame) -> tuple[int, dict[str, tuple[float, float, float]]]:
    """How much each outcome differs where the first input is ``MORE`` higher and the others are the same: the number of
    hours, and for each outcome the change with its 95 % range. What is usual for the month and the hour is taken away
    first; for the range whole weeks are drawn anew."""
    whole = inputs.join(outcomes).dropna()
    local = pd.DatetimeIndex(whole.index).tz_convert(ZONE)
    rest = (whole - whole.groupby([local.year, local.month, local.hour]).transform("mean")).to_numpy()
    x, y = rest[:, : inputs.shape[1]], rest[:, inputs.shape[1] :]
    begin = pd.Timestamp(FROM.astimezone(ZONE).date())
    week = (pd.DatetimeIndex(local.date) - begin).days.to_numpy() // 7
    of = [week == w for w in np.unique(week)]
    xx, xy = np.array([x[w].T @ x[w] for w in of]), np.array([x[w].T @ y[w] for w in of])
    change = np.linalg.solve(xx.sum(0), xy.sum(0))[0] * MORE
    drawn = np.random.default_rng(SEED).integers(0, len(of), (DRAWS, len(of)))
    again = np.linalg.solve(xx[drawn].sum(1), xy[drawn].sum(1))[:, 0] * MORE
    low, high = np.percentile(again, [2.5, 97.5], axis=0)
    return len(whole), {
        str(name): (float(change[i]), float(low[i]), float(high[i])) for i, name in enumerate(outcomes.columns)
    }


def sun(conn: Any, access: Any) -> Answer:
    """The study's result for the imports, and the same calculation for the prices, where the store has all of them."""
    found = registry.series_of_keys(conn, access, [*INPUTS, ALL, *BORDERS.values()])
    body: dict[str, Any] = {
        "more_mw": MORE, "first": FROM, "end": TO, "studied": STUDIED,
        "imports": [dict(zip(("place", "change", "low", "high"), row, strict=True)) for row in IMPORTS],
        "prices": None, "left_out": len(_odd(conn, access, FROM, TO)),
    }  # fmt: skip
    prices = {"SI": PRICE, **NEAR}
    near = registry.series_of_keys(conn, access, list(prices.values()))
    if set(near) == set(prices.values()) and set(INPUTS) <= set(found):
        found |= near
        frame = _hours(conn, access, {k: found[k] for k in (*INPUTS, *near)}, FROM, TO)
        asked = frame[list(prices.values())].rename(columns={key: c for c, key in prices.items()})
        whole = frame[list(INPUTS)].join(asked).dropna()
        if len(whole) > 0.9 * len(frame):  # not from a part of the time
            _, of = fit(whole[list(INPUTS)], whole[list(prices)])
            body["prices"] = [
                {"place": c, "change": round(v, 1), "low": round(low, 1), "high": round(high, 1)}
                for c, (v, low, high) in of.items()
            ]
    return body, _sources(found)
