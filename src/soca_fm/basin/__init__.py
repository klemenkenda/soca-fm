"""The Ljubljana basin under a temperature inversion (dashboard "basin", D-189).

A day has an inversion when its mean temperature on Krvavec is above that in Bežigrad: our own rule, which the answer
carries. The two stations are 1,440 m apart in height, so weaker and shorter inversions are not counted.

- ``winters``: every day from November to February: temperatures, wind, rain and dust, by the day in Slovenia.
- ``winter``: one of these winters by the hour, up to now.

ARSO's archive comes first; its live observations of the same station stand in where the archive has nothing yet.
Dust has daily values up to 2025 and hourly ones from 2026. All of it is public (ARSO, EEA, CC BY 4.0).
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from soca_fm.store import read
from soca_fm.store.queries import registry

ZONE = ZoneInfo("Europe/Ljubljana")
# the archive, and the live observations of the same station
SERIES: dict[str, tuple[str, str]] = {
    "city": ("arso:meteo:halfhourly:1828:t2m", "arso:obs:LJUBL-ANA_BEZIGRAD:t"),
    "hill": ("arso:meteo:halfhourly:2842:t2m", "arso:obs:TOPOL:t"),
    "mountain": ("arso:meteo:halfhourly:2210:t2m", "arso:obs:KRVAVEC:t"),
    "wind": ("arso:meteo:halfhourly:1828:veter_hitrost", "arso:obs:LJUBL-ANA_BEZIGRAD:ffavg_val"),
    "rain": ("arso:meteo:halfhourly:1828:padavine", "arso:obs:LJUBL-ANA_BEZIGRAD:tp_12h_acc"),
    "pm10": ("eea:aq:SPO-SI0003A_00005_101:PM10:hour", "arso:aq:E403:pm10:1h"),
}
RUNNING = SERIES["rain"][1]  # a total that runs for 12 hours, not amounts
PM10_DAY = "eea:aq:SPO-SI0003A_00005_100:PM10:day"
FIRST = dt.date(2023, 1, 1)  # Bežigrad has temperatures from here on
MONTHS = (11, 12, 1, 2)
FEWEST = 18  # hours: a day with fewer has no mean; the EU asks the same of dust, 75 %
HOUR = dt.timedelta(hours=1)

Answer = tuple[dict[str, Any], set[int]]


def keys() -> list[str]:
    return [PM10_DAY, *(k for pair in SERIES.values() for k in pair)]


def _midnight(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), ZONE).astimezone(dt.UTC)


def span(year: int) -> tuple[dt.date, dt.date]:
    """The first day of the winter that begins in November of ``year``, and the day after its last."""
    return max(FIRST, dt.date(year, 11, 1)), dt.date(year + 1, 3, 1)


def winter_of(day: dt.date) -> int:
    """The newest winter that has begun by this day."""
    return day.year if day.month >= MONTHS[0] else day.year - 1


def amounts(total: pd.Series) -> pd.Series:
    """The rain of each hour, from readings of ARSO's running total: it begins anew after 06 and after 18 UTC.

    ``rr_val`` will not do: it is the rain of 10 minutes, read every 30. What fell in a gap within the same 12 hours
    is counted at the reading after it; after a longer gap nothing is known."""
    total = total.dropna().sort_index()
    at = pd.DatetimeIndex(total.index)
    began = (at - pd.Timedelta(hours=6, microseconds=1)).floor("12h")  # the reading at 06 or 18 closes the 12 hours
    same = pd.Series(began, total.index) == pd.Series(began, total.index).shift()
    near = pd.Series(at, total.index).diff() <= pd.Timedelta(minutes=90)
    fell = total.diff().clip(lower=0).where(same, total.where(near))
    return fell.groupby(at.floor("h")).sum(min_count=1)


def _hours(conn: Any, access: Any, found: dict[str, Any], first: dt.date, end: dt.date) -> pd.DataFrame:
    """A row for every hour, a column for each of ``SERIES``: means, and of the rain the sum."""
    index = pd.date_range(_midnight(first), _midnight(end), freq=HOUR, inclusive="left")
    ids = [int(found[k]["series_id"]) for pair in SERIES.values() for k in pair if k in found]
    frame = (
        read.read_series(ids, index[0], index[-1] + HOUR, resolution="1h", access=access, conn=conn) if ids else None
    )
    out = pd.DataFrame(index=index)
    for name, pair in SERIES.items():
        column = pd.Series(float("nan"), index=index)
        for key in pair:
            if frame is None or key not in found:
                continue
            number = int(found[key]["series_id"])
            if key == RUNNING:
                raw = read.read_series([number], index[0], index[-1] + HOUR, access=access, conn=conn)
                column = column.fillna(amounts(raw.set_index("ts")["value"]).reindex(index))
                continue
            one = frame[frame["series_id"] == number].set_index("ts")
            column = column.fillna((one["value"] * one["n"] if name == "rain" else one["value"]).reindex(index))
        out[name] = column
    return out


def by_day(hours: pd.DataFrame) -> pd.DataFrame:
    """Means of each day in Slovenia, of the rain the sum; nothing where too few hours are known."""
    day = pd.DatetimeIndex(hours.index).tz_convert(ZONE).date
    groups = hours.groupby(day)
    means = groups.mean()
    means["rain"] = groups["rain"].sum()
    return means.where(groups.count() >= FEWEST)


def _list(values: Any) -> list[float | None]:
    return [None if pd.isna(v) else round(float(v), 1) for v in values]


def winters(conn: Any, access: Any, today: dt.date) -> Answer:
    found = registry.series_of_keys(conn, access, keys())
    dust = pd.Series(dtype="float64")
    if PM10_DAY in found:
        one = read.read_series([int(found[PM10_DAY]["series_id"])], None, None, access=access, conn=conn)
        dust = pd.Series(one["value"].to_numpy("float64"), index=pd.DatetimeIndex(one["ts"]).date).dropna()
        dust = dust[~dust.index.duplicated()]
    of_winter = dust[[d.month in MONTHS for d in dust.index]]
    usual = None
    if len(of_winter):
        low, middle, high = (round(float(of_winter.quantile(q)), 1) for q in (0.1, 0.5, 0.9))
        years = sorted({winter_of(d) for d in of_winter.index})
        usual = {"low": low, "middle": middle, "high": high, "first": years[0], "last": years[-1] + 1}
    out = []
    for year in range(winter_of(FIRST), winter_of(today) + 1):
        first, end = span(year)
        end = min(end, today)  # today is not over
        if first >= end:
            continue
        days = by_day(_hours(conn, access, found, first, end))
        days["pm10"] = dust.reindex(days.index).fillna(days["pm10"])
        out.append({"year": year, "first": first, **{name: _list(days[name]) for name in SERIES}})
    return {"usual": usual, "winters": out}, {int(s["source_id"]) for s in found.values()}


def winter(conn: Any, access: Any, year: int, now: dt.datetime) -> Answer | None:
    """One winter by the hour, up to the last full hour; None if it is not one of ours."""
    today = now.astimezone(ZONE).date()
    if not winter_of(FIRST) <= year <= winter_of(today):
        return None
    first, end = span(year)
    found = registry.series_of_keys(conn, access, keys())
    hours = _hours(conn, access, found, first, min(end, today + dt.timedelta(days=1)))
    hours = hours[hours.index + HOUR <= now]
    live = found.get(SERIES["pm10"][1])
    return {
        "year": year,
        "first": _midnight(first),
        **{name: _list(hours[name]) for name in SERIES},
        "forecast_of": int(live["series_id"]) if live and today < end else None,
    }, {int(s["source_id"]) for s in found.values()}
