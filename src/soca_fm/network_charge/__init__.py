"""The time blocks of the electricity network charge against load and price (dashboard "network-charge", D-191).

- ``RULES``: which hour of the day is in which block, in three versions: the day and night tariff until September 2024,
  the five blocks from 1 October 2024, and the hours that hold from 1 January 2027.
- ``billed``: what a household pays for a kW and a kWh in each month, as it is really billed: block 1 was made cheaper
  by law in January and February 2025, and is brought in step by step until 2027.
- ``years``: the usual working day and day off of each year: what the grid has to bring in (load less sun and wind),
  what people use, and the price; and how many of the 100 highest hours of a year lie in block 1.

Load and price are from Energy-Charts, CC BY 4.0; the hours and the tariffs from what the regulator and SODO published.
Load alone may not be compared over 1 September 2025, when the source began to count more solar plants (D-156); load
less sun and wind may.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd

from soca_fm.ingest.calendar_si import holidays
from soca_fm.power_grid import ZONE, bounds
from soca_fm.store import read
from soca_fm.store.queries import registry

HOUR = dt.timedelta(hours=1)
POWER = "ec:si:public_power:"
USE, SOLAR, WIND = POWER + "load", POWER + "solar", POWER + "wind_onshore"
PRICE = "ec:si:price_day_ahead"
KEYS = (USE, SOLAR, WIND, PRICE)
FIRST_YEAR = 2019
FEWEST = 330  # days: a year with fewer is not shown yet
LEAST = 450  # MW: a smaller load is an error of the source, as in `sun_price`
TOP = 100  # the highest hours of a year

WINTER = (11, 12, 1, 2)  # the high season; the other months are the low one
KINDS = ("winter_work", "winter_off", "summer_work", "summer_off")
# a digit for each hour of the day, from midnight by the clock in Slovenia
RULES: dict[str, dict[str, str]] = {
    # 1 is the higher daily tariff (VT), 2 the lower (MT)
    "before": {
        "winter_work": "222222111111111111111122", "winter_off": "2" * 24,
        "summer_work": "222222111111111111111122", "summer_off": "2" * 24,
    },
    "2024": {
        "winter_work": "333333211111112211112233", "winter_off": "444444322222223322223344",
        "summer_work": "444444322222223322223344", "summer_off": "555555433333334433334455",
    },
    "2027": {
        "winter_work": "333333111111222221112233", "winter_off": "444444333333444443333344",
        "summer_work": "555555333333444443333355", "summer_off": "555555444444555554444455",
    },
}  # fmt: skip
VALID = {"before": (None, dt.date(2024, 9, 30)), "2024": (dt.date(2024, 10, 1), dt.date(2026, 12, 31)),
         "2027": (dt.date(2027, 1, 1), None)}  # fmt: skip

# Households, low voltage, transmission and distribution together, without VAT and levies: for each block, EUR for a kW in
# a month and EUR for a kWh. From the price lists on sodo.si, read on 23 December 2026.
Prices = tuple[tuple[float, float], ...]
LISTS: tuple[tuple[dt.date, Prices], ...] = (
    (dt.date(2025, 1, 1), ((3.42250, 0.01998), (0.91224, 0.01833), (0.16297, 0.01809), (0.00407, 0.01855), (0, 0.01873))),
    (dt.date(2025, 11, 1), ((1.71126, 0.01998), (0.91224, 0.01833), (0.16297, 0.01809), (0.00407, 0.01855), (0, 0.01873))),
    (dt.date(2026, 3, 1), ((3.82301, 0.02217), (1.09230, 0.01998), (0.28902, 0.01717), (0.02436, 0.01805), (0.00245, 0.01299))),
    (dt.date(2026, 11, 1), ((2.67611, 0.02217), (1.09230, 0.01998), (0.28902, 0.01717), (0.02436, 0.01805), (0.00245, 0.01299))),
    (dt.date(2027, 1, 1), ((2.26759, 0.02174), (1.86803, 0.02114), (0.68853, 0.01969), (0.17385, 0.01626), (0.00544, 0.01886))),
    (dt.date(2027, 11, 1), ((2.91547, 0.02174), (1.86803, 0.02114), (0.68853, 0.01969), (0.17385, 0.01626), (0.00544, 0.01886))),
)  # fmt: skip
# The same for users with a direct connection: group 1 at the low-voltage busbar of a transformer station, group 2 on a
# medium-voltage line. A user on a low-voltage line is in group 0, the one above. For batteries (D-200). Same lists; block 1
# is charged from November to February only, so its price for the other months is not here.
DIRECT: dict[int, tuple[tuple[dt.date, Prices], ...]] = {
    1: (
        (dt.date(2025, 11, 1), ((2.61566, 0.01531), (1.37830, 0.01455), (0.18405, 0.01426), (0.00150, 0.01410), (0, 0.01427))),
        (dt.date(2026, 3, 1), ((3.43287, 0.01432), (1.29280, 0.01550), (0.28782, 0.01270), (0.01070, 0.01275), (0.00175, 0.00906))),
        (dt.date(2027, 1, 1), ((2.83251, 0.01407), (2.56402, 0.01391), (0.65238, 0.01331), (0.10021, 0.01239), (0.00184, 0.01271))),
        (dt.date(2027, 11, 1), ((3.64180, 0.01407), (2.56402, 0.01391), (0.65238, 0.01331), (0.10021, 0.01239), (0.00184, 0.01271))),
    ),
    2: (
        (dt.date(2025, 11, 1), ((1.87985, 0.01282), (1.05262, 0.01216), (0.12837, 0.01186), (0, 0.01164), (0, 0.01175))),
        (dt.date(2026, 3, 1), ((2.75777, 0.01239), (1.20210, 0.01352), (0.25096, 0.01096), (0.00447, 0.01152), (0.00236, 0.00758))),
        (dt.date(2027, 1, 1), ((2.28896, 0.01224), (2.07242, 0.01209), (0.63467, 0.01153), (0.06192, 0.01073), (0.00216, 0.01099))),
        (dt.date(2027, 11, 1), ((2.94295, 0.01224), (2.07242, 0.01209), (0.63467, 0.01153), (0.06192, 0.01073), (0.00216, 0.01099))),
    ),
}  # fmt: skip
# by an emergency law households paid the price of block 2 for the power in block 1; the list does not show it
BY_LAW = ((2025, 1), (2025, 2))
BILLED = (2025, 2026, 2027)
# the last tariff before the blocks, January to September 2024: a kW in a month, a kWh by day and by night
BEFORE = {"kw": 0.79600, "day": 0.04308, "night": 0.03311}

Answer = tuple[dict[str, Any], set[int]]


def is_off(day: dt.date) -> bool:
    """A Saturday, a Sunday or a day free of work by the calendar. The act's own list of days could not be read."""
    return day.weekday() >= 5 or any(free and on == day for on, _, free in holidays(day.year))


def kind_of(day: dt.date) -> str:
    return f"{'winter' if day.month in WINTER else 'summer'}_{'off' if is_off(day) else 'work'}"


def billed(year: int, month: int) -> Prices:
    """What a household is billed in a month, block by block."""
    prices = [p for first, p in LISTS if first <= dt.date(year, month, 1)][-1]
    if (year, month) in BY_LAW:
        return ((prices[1][0], prices[0][1]), *prices[1:])
    return prices


def rules_on(day: dt.date) -> str:
    """The version of the blocks that holds on a day."""
    return next(c for c, (first, last) in VALID.items() if (first is None or first <= day) and (last is None or day <= last))


def direct(group: int, year: int, month: int) -> Prices:
    """What a user of group 0, 1 or 2 is billed in a month, block by block, from 2026 on. After the last list: as in its year."""
    lists = LISTS if group == 0 else DIRECT[group]
    on = dt.date(min(year, lists[-1][0].year), month, 1)
    return [p for first, p in lists if first <= on][-1]


def _calendar(year: int) -> list[dict[str, int]]:
    """How many working days and days off each month has."""
    days = [d.date() for d in pd.date_range(f"{year}-01-01", f"{year}-12-31")]
    rows = [{"work": 0, "off": 0} for _ in range(12)]
    for d in days:
        rows[d.month - 1]["off" if is_off(d) else "work"] += 1
    return rows


def tariff() -> dict[str, Any]:
    """The rules and prices, for the calculator."""
    return {
        "rules": [
            {"code": code, "first": VALID[code][0], "last": VALID[code][1], "hours": {k: [int(b) for b in h] for k, h in of.items()}}
            for code, of in RULES.items()
        ],
        "before": BEFORE,
        "billed": [
            {"year": y, "rules": "2027" if y >= 2027 else "2024",
             "months": [{**days, "prices": [{"kw": kw, "kwh": kwh} for kw, kwh in billed(y, m)]} for m, days in enumerate(_calendar(y), 1)]}
            for y in BILLED
        ],
    }  # fmt: skip


def _hours(conn: Any, access: Any, found: dict[str, Any], first: dt.datetime, end: dt.datetime) -> pd.DataFrame:
    ids = {int(s["series_id"]): key for key, s in found.items()}
    rows = read.read_series(list(ids), first, end - HOUR, access=access, resolution="1h", conn=conn)
    if rows.empty:
        return pd.DataFrame(columns=list(KEYS), dtype=float)
    wide = rows.assign(key=rows["series_id"].map(ids)).pivot_table(index="ts", columns="key", values="value")
    return wide.reindex(columns=list(KEYS)).astype(float)


def usual(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Of each year the middle value of every hour, by kind of day, and the hits of block 1 among the highest hours."""
    local = pd.DatetimeIndex(frame.index).tz_convert(ZONE)
    kinds = {d: kind_of(d) for d in set(local.date)}
    use = frame[USE].where(frame[USE] >= LEAST)
    rows = pd.DataFrame({
        "use": use, "grid": use - frame[SOLAR].fillna(0) - frame[WIND].fillna(0), "price": frame[PRICE],
        "hour": local.hour, "year": local.year, "day": local.date, "kind": [kinds[d] for d in local.date],
    }, index=frame.index)  # fmt: skip
    out = []
    for year, of in rows.groupby("year"):
        if of.dropna(subset=["use"])["day"].nunique() < FEWEST:
            continue
        middle = of.groupby(["kind", "hour"])[["grid", "use", "price"]].median()
        hits = {}
        for measure in ("grid", "use"):
            top = of.nlargest(TOP, measure)
            hits[measure] = {
                code: sum(RULES[code][k][h] == "1" for k, h in zip(top["kind"], top["hour"], strict=True))
                for code in ("2024", "2027")
            }
        out.append({
            "year": int(year), "hits": hits,  # type: ignore[call-overload]
            "days": [
                {"kind": k, **{
                    c: [None if pd.isna(v) else round(float(v), 1 if c == "price" else 0) for v in middle.loc[k][c].reindex(range(24))]
                    for c in ("grid", "use", "price")
                }}
                for k in KINDS if k in middle.index.get_level_values(0)
            ],
        })  # fmt: skip
    return out


def years(conn: Any, access: Any, today: dt.date) -> Answer:
    found = registry.series_of_keys(conn, access, list(KEYS))
    whole = {USE, SOLAR, WIND, PRICE} <= set(found)
    span = bounds(dt.date(FIRST_YEAR, 1, 1))[0], bounds(today)[1]
    frame = _hours(conn, access, found, *span) if whole else None
    newest = registry.newest(conn, access, USE)
    odd = [t for _, t in registry.marked(conn, access, [USE], "suspect", *span)] if whole else []
    if frame is not None:  # hours whose load is wrong at the source (D-215)
        frame.loc[frame.index.isin(odd), USE] = float("nan")
    return {
        "years": usual(frame) if frame is not None and len(frame) else [], "top": TOP, "left_out": len(odd),
        "last_day": newest["ts"].astimezone(ZONE).date() if newest else None, **tariff(),
    }, {int(s["source_id"]) for s in found.values()}  # fmt: skip
