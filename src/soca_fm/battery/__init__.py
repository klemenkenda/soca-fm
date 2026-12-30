"""What a battery at the grid earns with the day-ahead price in Slovenia (D-200).

    python -m soca_fm.battery                    the last 365 days, made again when a price or a rule is new
    python -m soca_fm.battery --force            also when nothing is new
    python -m soca_fm.battery --solar            the same with solar panels behind the connection (``solar``, D-230)

A job makes the plans and stores what comes out, for each kWh of battery; the page only scales it. Only one series is
used, the public one of Energy-Charts. **The rules and prices of the network charge are those of today for all the days**,
also those before: the question is what a battery earns from now on. ``plan`` holds the linear program.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, cast

import numpy as np
import pandas as pd

from soca_fm import network_charge as charge
from soca_fm.power_grid import ZONE, bounds
from soca_fm.store import read
from soca_fm.store.queries import battery as store
from soca_fm.store.queries import registry

from . import plan

PRICE = "ec:si:price_day_ahead"  # CC BY 4.0. Never another: the page is public
DAYS = 365
MISSING = 5  # with more days without a price there is no figure for a year
HOURS = (1, 2, 4)  # in which the battery is empty at full power
GRIDS: dict[str, int | None] = {"lv_line": 0, "lv": 1, "mv": 2, "mv_free": None}  # the group of the network charge
FEE = 11.0  # EUR/MWh bought: what the plans reckon with
# of the connection, in block 1, above 43 kW: the act on the network charge, article 12, paragraph 4, and for 2027 article
# 56.č, both as amended by Uradni list 753/2026. By the year from which it holds, so that a change is one more figure here
SMALLEST_FROM = {2026: 0.15, 2027: 0.20, 2028: 0.25}
SMALLEST_KW = 8.6  # until the end of 2026; 20 % of more than 43 kW is always more

type Quarters = pd.Series  # EUR/MWh by quarter-hour, whole days only, index in local time


def smallest(today: dt.date) -> float:
    """The least agreed power in block 1 that holds in the year of ``today``, as a share of the connection."""
    return SMALLEST_FROM[max(y for y in SMALLEST_FROM if y <= max(today.year, min(SMALLEST_FROM)))]


def later(today: dt.date) -> dict[int, float]:
    """The least agreed power of the years after that of ``today``, by the year from which it holds."""
    return {y: share for y, share in sorted(SMALLEST_FROM.items()) if y > today.year}


def raised(limits: plan.Array, least: float, kw: float) -> plan.Array:
    """The agreed powers under a higher least one. They are not chosen again, which takes most of the time of the job:
    block 1 is at the least in every case, and the others are only lifted where they would fall below it."""
    return np.maximum(limits, least * kw)


def whole_days(rows: pd.DataFrame, first: dt.date, last: dt.date) -> tuple[Quarters, list[dt.date]]:
    """The days with a price for every quarter-hour, or for every hour as before October 2025, and the days without."""
    value = rows.drop_duplicates("ts").set_index("ts")["value"].astype(float).sort_index()
    good, missing = [], []
    for day in (d.date() for d in pd.date_range(first, last)):
        start, end = bounds(day)
        quarters = pd.date_range(start, end, freq="15min", inclusive="left")
        of = value.reindex(quarters)
        hourly = quarters.minute == 0
        if of[~hourly].isna().all():
            of = of.ffill(limit=3)
        if of.isna().any():
            missing.append(day)
        else:
            good.append(of)
    out = pd.concat(good) if good else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    return out.tz_convert(ZONE), missing


def network(times: pd.DatetimeIndex, group: int, today: dt.date) -> plan.Charge:
    """The network charge of these quarter-hours by the rules and prices of ``today``'s year."""
    rules = charge.RULES[charge.rules_on(today)]
    prices = {m: charge.direct(group, today.year, m) for m in range(1, 13)}
    kind = {d: charge.kind_of(d) for d in set(times.date)}
    block = np.array([int(rules[kind[d]][h]) - 1 for d, h in zip(times.date, times.hour, strict=True)], np.int64)
    energy = np.array([prices[m][b][1] for m, b in zip(times.month, block, strict=True)], float)
    power = np.zeros(5)
    for month in range(1, 13):  # the power is billed in each month for the blocks that the month has
        season = "winter" if month in charge.WINTER else "summer"
        for b in {int(x) - 1 for x in rules[f"{season}_work"] + rules[f"{season}_off"]}:
            power[b] += prices[month][b][0]
    return plan.Charge(block, energy, power)


def agreed(before: Quarters, hours: int, group: int, today: dt.date, sun: plan.Sun | None = None) -> plan.Array:
    """The power to agree on for each block, by what was best in the year before: nobody knows the prices to come."""
    kw, least = plan.KWH / hours, smallest(today)
    found = plan.solve(
        before.to_numpy() / 1000, _number(before), kw, FEE / 1000,
        network(pd.DatetimeIndex(before.index), group, today), smallest=least, sun=sun,
    )  # fmt: skip
    share = np.clip(np.round(cast(plan.Array, found.limits) / kw, 2), least, 1)
    return np.maximum.accumulate(share) * kw


def _number(prices: Quarters) -> Any:
    return pd.factorize(pd.DatetimeIndex(prices.index).date)[0].astype(np.int64)


def case(
    prices: Quarters, made: plan.Plan, hours: int, grid: str, strategy: str, net: plan.Charge | None
) -> dict[str, Any]:
    """The sums of a year, for each kWh of battery."""
    each = plan.STEP / plan.KWH
    price = prices.to_numpy() / 1000
    month = pd.DatetimeIndex(prices.index).month
    income = pd.Series((made.given - made.taken) * price * each).groupby(np.asarray(month)).sum()
    return {
        "hours": hours, "grid": grid, "strategy": strategy,
        "bought": round(float((made.taken * price).sum() * each), 4),
        "sold": round(float((made.given * price).sum() * each), 4),
        "network_energy": round(float((made.taken * net.energy).sum() * each), 4) if net else 0.0,
        "network_power": round(float((made.limits * net.power).sum() / plan.KWH), 4) if net and made.limits is not None else 0.0,
        "charged_kwh": round(float(made.taken.sum() * each), 2),
        "cycles": round(float(made.given.sum() * each / plan.WAY), 1),
        "months": [{"month": int(m), "income": round(float(v), 4)} for m, v in income.items()],
        "limits": None if made.limits is None else [round(float(v) * hours / plan.KWH, 2) for v in made.limits],
    }  # fmt: skip


def days_of(prices: Quarters, made: plan.Plan, hours: int) -> list[dict[str, Any]]:
    """Each day by the hours of the clock: the price, and the power as a share of the battery's, + when it sells."""
    at = pd.DatetimeIndex(prices.index)
    net = made.given - made.taken
    rows = pd.DataFrame({
        "day": at.date, "hour": at.hour, "price": prices.to_numpy(), "power": net * hours / plan.KWH,
        "income": net * prices.to_numpy() / 1000 * plan.STEP / plan.KWH,
    })  # fmt: skip
    by_hour = rows.groupby(["day", "hour"])[["price", "power"]].mean()
    income = rows.groupby("day")["income"].sum()

    def hourly(day: dt.date, column: str, digits: int) -> list[float | None]:
        of = by_hour.loc[day][column].reindex(range(24))
        return [None if pd.isna(v) else round(float(v), digits) + 0.0 for v in of]

    return [
        {
            "day": day.isoformat(),
            "income": round(float(v), 4),
            "price": hourly(day, "price", 1),
            "power": hourly(day, "power", 2),
        }
        for day, v in income.items()
    ]


def compute(rows: pd.DataFrame, last: dt.date, today: dt.date) -> dict[str, Any]:
    """Everything the page shows: {name of the part: contents}. ``rows``: ts and value of two years up to ``last``."""
    first = last - dt.timedelta(days=DAYS - 1)
    prices, missing = whole_days(rows, first, last)
    rules = charge.rules_on(today)
    about = {
        "first_day": first.isoformat(), "last_day": last.isoformat(), "days": DAYS - len(missing),
        "missing": [d.isoformat() for d in missing], "whole_year": len(missing) <= MISSING,
        "rules": rules, "rules_since": cast(dt.date, charge.VALID[rules][0]).isoformat(), "prices_of": min(today.year, max(charge.BILLED)),
        "first_year": today.year,
        "battery": {
            "round_trip": plan.ROUND_TRIP, "cycles_a_day": plan.CYCLES, "smallest_power": smallest(today),
            "smallest_kw": SMALLEST_KW, "fee": FEE,
        },
    }  # fmt: skip
    if not about["whole_year"]:
        return {"about": {**about, "cases": []}}
    before, _ = whole_days(rows, first - dt.timedelta(days=DAYS), first - dt.timedelta(days=1))
    times, number, price = pd.DatetimeIndex(prices.index), _number(prices), prices.to_numpy() / 1000
    cases, parts = [], {}
    after: dict[int, list[dict[str, Any]]] = {y: [] for y in later(today)}
    for hours in HOURS:
        kw = plan.KWH / hours
        for grid, group in GRIDS.items():
            net = None if group is None else network(times, group, today)
            limits = None if group is None else agreed(before if len(before) else prices, hours, group, today)
            made = plan.by_day(price, number, kw, FEE / 1000, net, limits)
            cases.append(case(prices, made, hours, grid, "published", net))
            parts[f"days:{grid}:{hours}"] = days_of(prices, made, hours)
            if limits is not None:
                for year, least in later(today).items():
                    then = plan.by_day(price, number, kw, FEE / 1000, net, raised(limits, least, kw))
                    after[year].append(case(prices, then, hours, grid, "published", net))
            most = plan.solve(price, number, kw, FEE / 1000, net, smallest=smallest(today), overnight=True)
            cases.append(case(prices, most, hours, grid, "max", net))
    return {"about": {**about, "cases": cases, "later": steps(after, today)}, **parts}


def steps(after: dict[int, list[dict[str, Any]]], today: dt.date) -> list[dict[str, Any]]:
    """The later steps of the least agreed power, each with its cases, as the answer has them."""
    return [{"year": y, "smallest_power": share, "cases": after[y]} for y, share in later(today).items()]


def refresh(conn: Any, access: Any, today: dt.date, force: bool = False) -> str:
    """Make the plans again and store them. What was done, in words, for the log."""
    found = registry.series_of_keys(conn, access, [PRICE]).get(PRICE)
    if found is None:
        raise RuntimeError(f"the series {PRICE} is not in the database")
    end = bounds(today)[0]  # the days that are over
    start = bounds(today - dt.timedelta(days=2 * DAYS + 60))[0]
    rows = read.read_series([int(found["series_id"])], start, end - dt.timedelta(seconds=1), access=access, conn=conn)
    if rows.empty:
        raise RuntimeError(f"the series {PRICE} has no value since {start:%Y-%m-%d}")
    last = _last_whole(rows, today)
    old = store.part(conn, "about")
    new = compute_key(rows, last, today)
    if old and old["body"].get("key") == new and not force:
        return f"nothing new since {last}"
    parts = compute(rows, last, today)
    parts["about"]["key"] = new
    store.replace(conn, parts)
    about = parts["about"]
    named = f", without {', '.join(about['missing'])}" if about["missing"] else ""
    return f"{about['days']} days to {last}{named}, rules of {about['rules_since']}: {len(about['cases'])} cases"


def _last_whole(rows: pd.DataFrame, today: dt.date) -> dt.date:
    """The newest day with all its prices: the days after it are not missing but still to come."""
    day = min(today - dt.timedelta(days=1), rows["ts"].max().tz_convert(ZONE).date())
    for _ in range(MISSING + 1):
        if not whole_days(rows, day, day)[1]:
            return day
        day -= dt.timedelta(days=1)
    raise RuntimeError(
        f"no whole day of prices in the {MISSING + 1} days before {day + dt.timedelta(days=MISSING + 1)}"
    )


def compute_key(rows: pd.DataFrame, last: dt.date, today: dt.date) -> str:
    """Changes with every price, with the day, the year of the tariffs and the way of reckoning."""
    import hashlib

    used = rows[["ts", "value"]].sort_values("ts")
    text = (
        used.to_csv(index=False)
        + f"|{last}|{today.year}|{charge.rules_on(today)}|{charge.LISTS}{charge.DIRECT}|{FEE}|{smallest(today)}{later(today)}|3"
    )
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def answer(conn: Any, access: Any) -> tuple[dict[str, Any], set[int]] | None:
    """The sums and the defaults; None before the job has run, and for who may not see the price."""
    return _seen(conn, access, "about")


def day_plans(conn: Any, access: Any, hours: int, grid: str) -> tuple[dict[str, Any], set[int]] | None:
    return _seen(conn, access, f"days:{grid}:{hours}")


def _seen(conn: Any, access: Any, name: str) -> tuple[dict[str, Any], set[int]] | None:
    found = registry.series_of_keys(conn, access, [PRICE]).get(PRICE)
    row = store.part(conn, name) if found else None
    if found is None or row is None:
        return None
    body = {k: v for k, v in row["body"].items() if k != "key"} if name == "about" else {"days": row["body"]}
    return {**body, "computed_at": row["computed_at"]}, {int(found["source_id"])}
