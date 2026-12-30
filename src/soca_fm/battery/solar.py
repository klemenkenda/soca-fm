"""A battery with solar panels behind the same connection to the grid (D-230).

    python -m soca_fm.battery --solar            at most once in ``REST`` days, and when a rule changes
    python -m soca_fm.battery --solar --force

Everything goes by the ratio of the two, kW of panels for each kWh of battery (``RATIOS``): 200 kW with 1,500 kWh are the
same as 400 kW with 3,000 kWh, twice. The days are the same for the panels alone, the battery alone and both together: the
365 up to the last one that has both the prices and ARSO's measured radiation, whose archive ends some days back. A day
without one of them is named and left out on all sides.

The panels give what ARSO measured at one station, turned to a roof (``power``). They stand still when the price is below
zero. What goes from them into the battery pays no price, no network charge and none of the fees of what is bought.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
import pandas as pd

from soca_fm import battery
from soca_fm import network_charge as charge
from soca_fm.power_grid import ZONE, bounds
from soca_fm.store import read
from soca_fm.store.queries import battery as store
from soca_fm.store.queries import registry

from . import plan

log = logging.getLogger("soca_fm.battery")


@dataclass(frozen=True)
class Station:
    name: str
    lat: float
    lon: float
    whole: str  # the radiation on the flat ground, W/m2, means of the half hours that end at their stamps
    sky: str  # the part of it that does not come straight from the sun


STATION = Station(
    "Letališče Jožeta Pučnika Ljubljana", 46.224, 14.457,
    "arso:meteo:halfhourly:3047:energija_gl", "arso:meteo:halfhourly:3047:energija_di",
)  # fmt: skip
TILT = 25.0  # degrees, to the south
KEPT = 0.84  # of what an ideal panel gives: heat, dirt, wiring, inverter
GROUND = 0.2  # of the light is thrown back by the ground
LOW_SUN = 0.087  # sine of 5 degrees: under it the direct part is not turned to the roof
RATIOS = (0.0, 0.05, 2 / 15, 0.25, 0.5, 1.0, 2.0, 4.0)  # kW for each kWh; 200 kW with 1,500 kWh is the third
PROOF = (
    2,
    "lv",
    0.35,
)  # hours, connection and ratio: reckoned directly, to tell how near the straight lines in between are
REST = dt.timedelta(days=28)
VERSION = 1


def sun(times: pd.DatetimeIndex, lat: float, lon: float) -> tuple[plan.Array, plan.Array]:
    """The sine of the sun's height, and how far it stands to the south: its direction as a vector of length one.
    By the short formula of the Astronomical Almanac, right to a hundredth of a degree."""
    days = np.asarray((times - pd.Timestamp("2000-01-01T12:00Z")) / pd.Timedelta(days=1), float)
    mean = np.radians(357.529 + 0.98560028 * days)
    along = np.radians(280.459 + 0.98564736 * days + 1.915 * np.sin(mean) + 0.02 * np.sin(2 * mean))
    lean = np.radians(23.439 - 4e-7 * days)
    right = np.arctan2(np.cos(lean) * np.sin(along), np.cos(along))
    height = np.arcsin(np.sin(lean) * np.sin(along))
    hour = np.radians((18.697374558 + 24.06570982441908 * days) * 15 + lon) - right
    at = np.radians(lat)
    up = np.sin(at) * np.sin(height) + np.cos(at) * np.cos(height) * np.cos(hour)
    south = np.sin(at) * np.cos(height) * np.cos(hour) - np.cos(at) * np.sin(height)
    return cast(plan.Array, up), cast(plan.Array, south)


def power(whole: pd.Series, sky: pd.Series, quarters: pd.DatetimeIndex, station: Station = STATION) -> pd.Series:
    """What a kW of panels gives in these quarter-hours (UTC, their beginnings), in kW; NaN where a measurement is missing
    by day."""
    up, south = sun(quarters + pd.Timedelta(minutes=7.5), station.lat, station.lon)
    ends = (quarters + pd.Timedelta(seconds=1)).ceil("30min")
    total = np.maximum(whole.reindex(ends).to_numpy(float), 0)
    of_sky = np.minimum(np.maximum(sky.reindex(ends).to_numpy(float), 0), total)
    tilt = np.radians(TILT)
    turned = np.maximum(up * np.cos(tilt) + south * np.sin(tilt), 0) / np.maximum(up, LOW_SUN)
    on_roof = (
        (total - of_sky) * np.where(up > LOW_SUN, turned, 1.0)
        + of_sky * (1 + np.cos(tilt)) / 2
        + GROUND * total * (1 - np.cos(tilt)) / 2
    )
    out = np.clip(on_roof / 1000 * KEPT, 0, 1)
    night = np.isnan(out) & (up < -0.02)  # nothing is missing when a station is silent at night
    return pd.Series(np.where(night, 0.0, out), index=quarters)


def _days(prices: battery.Quarters, panels: pd.Series) -> tuple[battery.Quarters, plan.Array, list[dt.date]]:
    """The days with the output of every quarter-hour, that output, and the days without."""
    of = panels.reindex(pd.DatetimeIndex(prices.index).tz_convert("UTC")).to_numpy(float)
    day = pd.Series(pd.DatetimeIndex(prices.index).date)
    bad = set(day[np.isnan(of)])
    good = ~day.isin(bad).to_numpy()
    return prices[good], of[good], sorted(bad)


def case(
    prices: battery.Quarters, made: plan.Plan, ratio: float, hours: int, grid: str, net: plan.Charge | None
) -> dict[str, Any]:
    """The sums of a year for each kWh of battery, the panels' own sales with them."""
    assert made.stored is not None and made.direct is not None
    out = battery.case(prices, made, hours, grid, "published", net)
    each, price = plan.STEP / plan.KWH, prices.to_numpy() / 1000
    return {
        "solar": round(ratio, 4),
        **{k: out[k] for k in ("hours", "grid", "bought", "network_energy", "network_power", "charged_kwh", "cycles", "limits")},
        "sold": round(float(((made.given + made.direct) * price).sum() * each), 4),
        "stored_kwh": round(float(made.stored.sum() * each), 2),
        "direct_kwh": round(float(made.direct.sum() * each), 2),
    }  # fmt: skip


def left(of: dict[str, Any]) -> float:
    """What a case leaves in a year, before upkeep and the investment, EUR for each kWh of battery."""
    paid = of["bought"] + of["network_energy"] + of["network_power"] + of["charged_kwh"] * battery.FEE / 1000
    return float(of["sold"] - paid)


def between(cases: list[dict[str, Any]], hours: int, grid: str, ratio: float) -> float:
    """``left`` for a ratio that was not reckoned, on the straight line between its neighbours, as the page does."""
    row = sorted((c["solar"], left(c)) for c in cases if c["hours"] == hours and c["grid"] == grid)
    return float(np.interp(ratio, [x for x, _ in row], [y for _, y in row]))


def alone(prices: battery.Quarters, panels: plan.Array) -> dict[str, Any]:
    """A year of the panels by themselves, for each kW: they sell all they give, and stand still below zero."""
    price = prices.to_numpy() / 1000
    sold = np.where(price < 0, 0.0, panels) * plan.STEP
    month = pd.DatetimeIndex(prices.index).month
    by_month = pd.DataFrame({"kwh": sold, "income": sold * price}).groupby(np.asarray(month)).sum()
    given = float(panels.sum() * plan.STEP)
    return {
        "yield_kwh": round(given, 1),
        "cut_kwh": round(given - float(sold.sum()), 1),
        "sold": round(float((sold * price).sum()), 3),
        "mean_price": round(float(1000 * price.mean()), 1),
        "months": [{"month": int(m), "kwh": round(r.kwh, 1), "income": round(r.income, 3)} for m, r in by_month.iterrows()],
    }  # fmt: skip


def compute(rows: pd.DataFrame, whole: pd.Series, sky: pd.Series, last: dt.date, today: dt.date) -> dict[str, Any]:
    """Everything the page shows. ``rows``: the prices, as for the battery alone; ``whole`` and ``sky``: the radiation."""
    first = last - dt.timedelta(days=battery.DAYS - 1)
    earlier = first - dt.timedelta(days=battery.DAYS)
    quarters = pd.date_range(bounds(earlier)[0], bounds(last)[1], freq="15min", inclusive="left").tz_convert("UTC")
    panels = power(whole, sky, quarters)
    prices, no_price = battery.whole_days(rows, first, last)
    prices, light, no_sun = _days(prices, panels)
    rules = charge.rules_on(today)
    missing = sorted({*no_price, *no_sun})
    about: dict[str, Any] = {
        "first_day": first.isoformat(), "last_day": last.isoformat(), "days": battery.DAYS - len(missing),
        "missing": [d.isoformat() for d in missing], "whole_year": len(missing) <= battery.MISSING,
        "rules": rules, "rules_since": cast(dt.date, charge.VALID[rules][0]).isoformat(),
        "prices_of": min(today.year, max(charge.BILLED)), "first_year": today.year,
        "station": {"name": STATION.name, "lat": STATION.lat, "lon": STATION.lon},
        "assumed": {"tilt": TILT, "kept": KEPT, "smallest_power": battery.smallest(today), "smallest_kw": battery.SMALLEST_KW,
                    "round_trip": plan.ROUND_TRIP, "cycles_a_day": plan.CYCLES, "fee": battery.FEE},
    }  # fmt: skip
    if not about["whole_year"]:
        return about
    before, _ = battery.whole_days(rows, earlier, first - dt.timedelta(days=1))
    before, light_before, _ = _days(before, panels)
    if before.empty:
        before, light_before = prices, light
    times, number, price = pd.DatetimeIndex(prices.index), battery._number(prices), prices.to_numpy() / 1000

    after: dict[int, list[dict[str, Any]]] = {y: [] for y in battery.later(today)}

    def one(hours: int, grid: str, ratio: float, ahead: bool = False) -> dict[str, Any]:
        group, kw, size = battery.GRIDS[grid], plan.KWH / hours, ratio * plan.KWH
        net = None if group is None else battery.network(times, group, today)
        way_out = max(kw, size)  # the connection is as large as the larger of the two
        limits = None
        if group is not None:
            limits = battery.agreed(before, hours, group, today, plan.Sun(light_before * size, way_out))
        sun = plan.Sun(light * size, way_out)
        if ahead and limits is not None:
            for year, least in battery.later(today).items():
                then = plan.by_day(price, number, kw, battery.FEE / 1000, net, battery.raised(limits, least, kw), sun)
                after[year].append(case(prices, then, ratio, hours, grid, net))
        made = plan.by_day(price, number, kw, battery.FEE / 1000, net, limits, sun)
        return case(prices, made, ratio, hours, grid, net)

    cases = []
    for hours in battery.HOURS:
        for grid in battery.GRIDS:
            cases += [one(hours, grid, ratio, ahead=True) for ratio in RATIOS]
            log.info("%d hours, %s: %d cases", hours, grid, len(cases))
    hours, grid, ratio = PROOF
    direct, line = left(one(hours, grid, ratio)), between(cases, hours, grid, ratio)
    proof = {"hours": hours, "grid": grid, "solar": ratio, "direct": round(direct, 3), "between": round(line, 3)}
    return {**about, "panels": alone(prices, light), "cases": cases, "later": battery.steps(after, today), "proof": proof}


def refresh(conn: Any, access: Any, today: dt.date, force: bool = False) -> str:
    """Reckon again and store, when it is time. What was done, in words, for the log. The last good results stay until
    new ones are whole."""
    old = store.part(conn, "solar")
    key = compute_key(today)
    if old and not force and old["body"].get("key") == key:
        age = dt.datetime.combine(today, dt.time(23, 59), ZONE) - old["computed_at"]
        if age < REST:
            return f"solar: reckoned {age.days} days ago, again after {REST.days}"
    keys = [battery.PRICE, STATION.whole, STATION.sky]
    found = registry.series_of_keys(conn, access, keys)
    if gone := [k for k in keys if k not in found]:
        raise RuntimeError(f"not in the database: {', '.join(gone)}")
    end = bounds(today)[0]
    start = bounds(today - dt.timedelta(days=2 * battery.DAYS + 120))[0]
    number = {k: int(found[k]["series_id"]) for k in keys}
    rows = read.read_series(list(number.values()), start, end - dt.timedelta(seconds=1), access=access, conn=conn)
    of = {k: rows[rows["series_id"] == n][["ts", "value"]].dropna() for k, n in number.items()}
    if empty := [k for k, v in of.items() if v.empty]:
        raise RuntimeError(f"no value since {start:%Y-%m-%d}: {', '.join(empty)}")
    whole, sky = (of[k].drop_duplicates("ts").set_index("ts")["value"].astype(float) for k in keys[1:])
    last = _last_day(of[battery.PRICE], whole, sky, today)
    if old and not force and old["body"].get("key") == key and old["body"]["last_day"] == last.isoformat():
        return f"solar: nothing new since {last}"
    body = compute(of[battery.PRICE], whole, sky, last, today)
    named = f", without {', '.join(body['missing'])}" if body["missing"] else ""
    if not body["whole_year"]:
        raise RuntimeError(f"solar: too many days are missing for a year to {last}{named}; the last results stay")
    store.replace(conn, {"solar": {**body, "key": key}}, solar=True)
    return f"solar: {body['days']} days to {last}{named}, rules of {body['rules_since']}: {len(body['cases'])} cases"


def _last_day(prices: pd.DataFrame, whole: pd.Series, sky: pd.Series, today: dt.date) -> dt.date:
    """The newest day with all prices and all radiation; the days after it are still to come, not missing."""
    newest = min(prices["ts"].max(), whole.index.max(), sky.index.max())
    day = min(today - dt.timedelta(days=1), newest.tz_convert(ZONE).date())
    for back in range(battery.MISSING + 2):
        of = day - dt.timedelta(days=back)
        there, _ = battery.whole_days(prices, of, of)
        if len(there) and not _days(there, power(whole, sky, pd.DatetimeIndex(there.index).tz_convert("UTC")))[2]:
            return of
    raise RuntimeError(f"no whole day of prices and radiation in the days before {day}")


def compute_key(today: dt.date) -> str:
    """Changes with the year of the tariffs, the rules and the way of reckoning; not with the values."""
    text = (
        f"{today.year}|{charge.rules_on(today)}|{charge.LISTS}{charge.DIRECT}|{battery.FEE}"
        f"|{battery.smallest(today)}{battery.later(today)}"
    )
    text += f"|{STATION}|{TILT}|{KEPT}|{RATIOS}|{VERSION}"
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def answer(conn: Any, access: Any) -> tuple[dict[str, Any], set[int]] | None:
    """What the job has stored; None before it has run, and for who may not see the price or the radiation."""
    keys = [battery.PRICE, STATION.whole, STATION.sky]
    found = registry.series_of_keys(conn, access, keys)
    row = store.part(conn, "solar") if len(found) == len(keys) else None
    if row is None:
        return None
    body = {k: v for k, v in row["body"].items() if k != "key"}
    return {**body, "computed_at": row["computed_at"]}, {int(s["source_id"]) for s in found.values()}
