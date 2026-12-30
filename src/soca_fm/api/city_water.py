"""What a portal's dashboard of the water under a city says about its wells: of rows of values, without the database.

The live level of a well is told from the surface down, its archive in metres above the sea. They meet through the height
of the surface as the groundwater forecast has it (D-121), known for some wells only: the others have no usual level."""

from __future__ import annotations

import datetime as dt
import functools
import math
from typing import Any

import numpy as np
import pandas as pd

from soca_fm.forecast import wells

FRESH = pd.Timedelta(days=4)  # many wells report once a day, a day late
SHOWN = 30  # days of the rivers and the rain
COURSE = 60  # days of the wells
REACH = 15  # days before and after that belong to a time of the year
YEARS = 10  # fewer years with values then: no usual level
SIDE = 5  # and there must be some at least so many days before it, and after it
FEWEST = 3  # values of a year around that day; the oldest years were read once or twice a week
STEP = 5  # days between two points of the usual course
SHARES = (10, 25, 50, 75, 90)


@functools.lru_cache(maxsize=2)
def _heights(path: str, changed: float) -> dict[str, float]:
    with np.load(path, allow_pickle=False) as z:
        return {str(c): float(g) for c, g in zip(z["codes"], z["ground"], strict=True) if math.isfinite(g)}


def heights() -> dict[str, float]:
    """The height of the surface at the wells in metres above the sea, by ARSO's code. Empty without the file."""
    path = wells.path()
    try:
        return _heights(str(path), path.stat().st_mtime)
    except (OSError, KeyError, ValueError):
        return {}


def daily(values: pd.DataFrame, ids: list[int]) -> pd.Series:
    """Means of days over the series of one place that hold the same: of a day in several, the one with the most values."""
    of = values[values["series_id"].isin(ids)].dropna(subset=["value"]).sort_values("n", ascending=False)
    of = of.drop_duplicates("ts").sort_values("ts")
    return pd.Series(of["value"].to_numpy(dtype=float), index=pd.to_datetime(of["ts"], utc=True).dt.date.to_numpy())


class Years:
    """The means of the years around any day of the year, from running sums over the days of an archive."""

    def __init__(self, archive: pd.Series) -> None:
        days = np.array([d.toordinal() for d in archive.index])
        self.years = range(archive.index.min().year, archive.index.max().year + 1)
        self.start = int(days.min()) - 400  # room for the windows at both ends
        size = int(days.max()) - self.start + 800
        value, count = np.zeros(size), np.zeros(size)
        value[days - self.start], count[days - self.start] = archive.to_numpy(), 1
        self.sums, self.counts = (np.concatenate([[0.0], np.cumsum(x)]) for x in (value, count))

    def around(self, day: int) -> dict[int, float]:
        """By year, the mean within ``REACH`` days of that day (1 to 365). A year must have values before and after it, so
        that the ends of an archive do not count as a year."""
        at = np.array([dt.date(y, 1, 1).toordinal() + day - 1 for y in self.years]) - self.start

        def n(a: int, b: int) -> Any:  # values from day a to day b, both within
            return self.counts[at + b + 1] - self.counts[at + a]

        number = n(-REACH, REACH)
        good = (number >= FEWEST) & (n(-REACH, -SIDE) > 0) & (n(SIDE, REACH) > 0)
        total = self.sums[at + REACH + 1] - self.sums[at - REACH]
        return {y: float(t / c) for y, t, c, ok in zip(self.years, total, number, good, strict=True) if ok}


def usual(archive: pd.Series, ground: float, now: float, today: Any) -> dict[str, Any] | None:
    """Where the level of now stands among the years at this time, and the usual course of a year. In cm from the
    surface, as the live level: negative below it. Every year counts the same, however often it was read."""
    archive = archive[archive > 0]  # the archive has zeros for "nothing"
    if archive.empty:
        return None
    cm = (archive - ground) * 100
    years = Years(cm)
    here = list(years.around(min(today.timetuple().tm_yday, 365)).values())
    if len(here) < YEARS:
        return None
    course = []
    for day in range(1, 366, STEP):
        of = list(years.around(day).values())
        if len(of) >= YEARS:
            course.append({"day": day, "levels": [round(float(v)) for v in np.percentile(of, SHARES)]})
    return {
        "years": len(here),
        "first": int(archive.index.min().year),
        "last": int(archive.index.max().year),
        "lower": sum(v < now for v in here),
        "levels": [round(float(v)) for v in np.percentile(here, SHARES)],
        "course": course,
    }
