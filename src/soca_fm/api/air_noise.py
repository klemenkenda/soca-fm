"""What a portal's dashboard of air and noise says (D-237): of rows of values, without a look at the database.

A mean stands only on enough values: a day on 18 hours, an hour of the day on five days, a day of the week on four
weeks, the heating season on 60 days in it and 60 outside it. What there is too little of is None, and comes by itself
when there is enough."""

from __future__ import annotations

from typing import Any

import pandas as pd

from soca_fm.completeness import ZONE

from .roads import KINDS, kind

DAYS = 28  # whole days that the hours of the day and the causes are taken from
SHOWN = 14  # whole days shown one by one
HOURS = 18  # of a day, for its mean
FEWEST_DAYS = 5  # for the mean of an hour of the day
WEEKS = 4  # for the mean of a weekday
SEASON = 60  # days in the heating season, and outside it
SIDE = 24  # hours on each side of a comparison
CALM = 1.0  # m/s: below this the air hardly moves
YEARS = 5  # of the official station's archive
COLD = (10, 11, 12, 1, 2, 3, 4)  # months of heating
HIGHER = (100, 700)  # metres above the lowest thermometer: where the air is warmer in an inversion

# µg/m³ as a mean of a day. EU: Directive (EU) 2024/2881, Annex I, table 2 now and table 1 from 2030; WHO: guidelines of 2021
LIMITS = {
    "pm10": [{"who": "eu", "value": 50, "from_year": None}, {"who": "who", "value": 45, "from_year": None}],
    "pm2_5": [{"who": "eu", "value": 25, "from_year": 2030}, {"who": "who", "value": 15, "from_year": None}],
}

# µg/m³, over what time, and how often a year it may be exceeded. Ozone: the target value, and the information threshold,
# from which people are told
GASES: dict[str, list[dict[str, Any]]] = {
    "no2": [
        {"who": "who", "over": "day", "value": 25, "times": None, "from_year": None},
        {"who": "eu", "over": "hour", "value": 200, "times": 18, "from_year": None},
        {"who": "eu", "over": "year", "value": 40, "times": None, "from_year": None},
        {"who": "eu", "over": "day", "value": 50, "times": 18, "from_year": 2030},
        {"who": "eu", "over": "year", "value": 20, "times": None, "from_year": 2030},
    ],
    "o3": [
        {"who": "eu", "over": "eight_hours", "value": 120, "times": 25, "from_year": None},
        {"who": "eu", "over": "hour", "value": 180, "times": None, "from_year": None},
    ],
}
OZONE_MONTHS = range(4, 10)  # the sun makes ozone: outside these months there is nothing to tell
LATE = pd.Timedelta(hours=6)  # an hour older than this is not of now
YEAR_DAYS = 310  # of a year (85 %), for its mean


def hourly(values: pd.DataFrame, ends: set[int]) -> dict[int, pd.Series]:
    """{series: means of the hours, by the local start of each}. ``ends``: series stamped with the end of the hour."""
    out = {}
    for series_id, one in values.dropna(subset=["value"]).groupby("series_id"):
        at = pd.to_datetime(one["ts"], utc=True)
        if series_id in ends:
            at = at - pd.Timedelta("1s")
        mean = one["value"].astype(float).groupby(at.dt.floor("h").to_numpy()).mean()
        mean.index = pd.DatetimeIndex(mean.index, tz="UTC").tz_convert(ZONE)
        out[int(series_id)] = mean.sort_index()
    return out


def daily(hours: pd.Series) -> pd.Series:
    """Means of local days with at least ``HOURS`` values, by the date."""
    if hours.empty:
        return pd.Series(dtype=float)
    by = hours.groupby(hours.index.date).agg(["mean", "count"])
    return by.loc[by["count"] >= HOURS, "mean"]


def last_day(hours: pd.Series, now: pd.Timestamp) -> float | None:
    """The mean of the 24 hours up to now: what a value of a day is to be compared with."""
    recent = hours[hours.index > now - pd.Timedelta(hours=25)]
    return rounded(recent.tail(24).mean()) if len(recent) >= HOURS else None


def by_hour(hours: pd.Series, now: pd.Timestamp) -> dict[str, Any] | None:
    """The mean of each hour of the day over the last ``DAYS`` days, and over how many days it goes."""
    recent = hours[hours.index > now - pd.Timedelta(days=DAYS)]
    n = len(set(recent.index.date))
    if n < FEWEST_DAYS:
        return None
    by = recent.groupby(recent.index.hour).agg(["mean", "count"])
    means = by["mean"].where(by["count"] >= FEWEST_DAYS)
    return {"days": n, "means": [rounded(means.get(h)) for h in range(24)]}


def joined(parts: list[pd.Series]) -> pd.Series:
    """The hours of one quantity at one station from several of its series, such as the values of now and their archive:
    those of the series that goes on longest, and where it has none those of the others."""
    parts = sorted((p for p in parts if len(p)), key=lambda p: p.index[-1], reverse=True)
    if not parts:
        return pd.Series(dtype=float)
    out = parts[0]
    for p in parts[1:]:
        out = out.combine_first(p)
    return out.sort_index()


def gas(hours: pd.Series, now: pd.Timestamp) -> dict[str, Any]:
    """A gas at a station: its newest hour, the last 24 hours, and the usual course of a workday and of a day off."""
    kinds = {d: kind(d) for d in set(hours.index.date)}
    of = pd.Series([kinds[d] for d in hours.index.date], index=hours.index, dtype=object)
    return {
        "ts": hours.index[-1],
        "value": rounded(hours.iloc[-1]) if now - hours.index[-1] < LATE else None,
        "last_24h": last_day(hours, now),
        "highest_8h": eight_hours(hours, now),
        "by_hour": {k: by_hour(hours[of == k], now) for k in KINDS},
    }


def eight_hours(hours: pd.Series, now: pd.Timestamp) -> float | None:
    """The highest mean of eight hours in a row, at least six of them there, of those that ended in the last 24 hours."""
    recent = hours[hours.index > now - pd.Timedelta(hours=33)]
    if recent.empty:
        return None
    means = recent.asfreq("h").rolling(8, min_periods=6).mean()
    return rounded(means[means.index > now - pd.Timedelta(hours=25)].max())


def year_mean(days: pd.Series, year: int) -> float | None:
    """The mean of a year from the means of its days, when there are enough of them."""
    of = days[[d.year == year for d in days.index]]
    return rounded(of.mean()) if len(of) >= YEAR_DAYS else None


def compared(dust: pd.Series, on: pd.Series) -> dict[str, Any] | None:
    """The dust in the hours in which ``on`` is true, and in the others."""
    both = pd.concat([dust, on], axis=1, join="inner").dropna()
    if both.empty:
        return None
    yes = both.iloc[:, 1].astype(bool)
    there, else_ = both[yes].iloc[:, 0], both[~yes].iloc[:, 0]
    if min(len(there), len(else_)) < SIDE:
        return None
    return {
        "hours": len(there),
        "hours_else": len(else_),
        "mean": rounded(there.mean()),
        "mean_else": rounded(else_.mean()),
    }


def inversion(temperatures: list[tuple[float, pd.Series]]) -> pd.Series:
    """Of every hour whether the air 100 to 700 m above the lowest thermometer was warmer than at it. ``temperatures``:
    (height, hourly means), the lowest first. The middle one of those above decides, so that one odd station does not."""
    if not temperatures:
        return pd.Series(dtype=bool)
    height, low = temperatures[0]
    above = [t for h, t in temperatures[1:] if HIGHER[0] <= h - height <= HIGHER[1]]
    if not above:
        return pd.Series(dtype=bool)
    both = pd.concat([low, pd.concat(above, axis=1).median(axis=1)], axis=1, join="inner").dropna()
    return both.iloc[:, 1] > both.iloc[:, 0]


def telling(heights: list[float]) -> list[int]:
    """The heights, in metres, of the thermometers that ``inversion`` goes by: the lowest, and those above it that count."""
    low = heights[0]
    return [round(h) for h in heights if h == low or HIGHER[0] <= h - low <= HIGHER[1]]


def patterns(days: pd.Series) -> dict[str, Any]:
    """Of the means of days: by the day of the week (Monday first), and in the heating season against the rest."""
    if days.empty:
        return {"first": None, "last": None, "weekdays": None, "seasons": None}
    dates = pd.DatetimeIndex(pd.to_datetime(days.index))
    week = days.groupby(dates.dayofweek).agg(["mean", "count"])
    cold = dates.month.isin(COLD)
    sides = [days[cold], days[~cold]]
    return {
        "first": dates.min().date(),
        "last": dates.max().date(),
        "weekdays": [rounded(v) for v in week["mean"]] if len(week) == 7 and week["count"].min() >= WEEKS else None,
        "seasons": [{"days": len(s), "mean": rounded(s.mean())} for s in sides]
        if min(len(s) for s in sides) >= SEASON
        else None,
    }


def rounded(v: Any) -> float | None:
    return None if v is None or pd.isna(v) else round(float(v), 1)
