"""The rain of a catchment as ARSO's stations measured it, in the steps of the runoff model (plan 21; D-173).

``runoff.py`` drives the catchments with the first day of every run of ECMWF, since ERA5-Land comes days late.
On the days that make floods both have about half of the rain that the stations measure. Here the steps that lie
behind the issue time get the rain of the stations; those ahead stay ECMWF's.

**The stations** are those that report live (``arso:obs:…:tp_12h_acc``, the total since 06 or 18 UTC, polled every
10 minutes, until 2 January 2027 every half hour) and, before their feed began or where it has a hole, the same places in ARSO's archive of half hours.
A place counts once. A step is whole with ``WHOLE`` half hours of twelve, or with readings of the
total in ``WHOLE_RUNNING`` of them.

**Over a catchment**: at every grid point of ``runoff.json`` the mean of the ``NEAREST`` stations that have the
step, by the inverse square of their distance; the points then count as they do for ECMWF. A step with fewer than
``LEAST`` stations is left out (NaN): it stays ECMWF's.

**Two scales.** The catchments were fitted on ERA5-Land, which has another total than the stations. ``ratio``
(``station_rain.json``, per gauge, over 2015 to 2024) is the one over the other: the runoff model is given the
stations' rain divided by it, the net (``river_net_stations.npz``) all rain multiplied by it.
"""

from __future__ import annotations

import dataclasses
import functools
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm.models.base import Array
from soca_fm.store import db

from . import _hbv
from .wells import _PLACES

FILE = Path(__file__).with_name("station_rain.json")
STEP = pd.Timedelta(hours=_hbv.STEP_H)
NEAREST = 4
LEAST = 25  # stations with a step: about half of those the net was fitted with
WHOLE = 10  # readings of the twelve half hours of a step
WHOLE_RUNNING = (
    7  # half hours with a running total: a reading that was missed loses nothing, the next one holds its rain
)
KM_LAT, KM_LON = 111.3, 111.3 * float(np.cos(np.radians(46.1)))
SAME_KM = 1.0  # a live station and one of the archive nearer than this are one place

_BIN = "date_bin('6 hours', ts - interval '1 second', timestamptz '2000-01-01 00:00+00') + interval '6 hours'"
_HALF_HOURS = f"""
SELECT series_id, {_BIN} AS step_end, sum(value) AS mm FROM obs
 WHERE series_id = ANY(%(ids)s) AND ts > %(lo)s AND ts <= %(hi)s AND flag <> 4
 GROUP BY 1, 2 HAVING count(*) >= %(whole)s
"""
# A reading less the one before it, where both are of the same twelve hours; else the reading itself
_RUNNING = f"""
WITH x AS (
  SELECT series_id, ts, value, date_bin('12 hours', ts - interval '1 second', timestamptz '2000-01-01 06:00+00') AS run,
         lag(value) OVER o AS before, lag(ts) OVER o AS before_ts
    FROM obs WHERE series_id = ANY(%(ids)s) AND ts > %(lo)s AND ts <= %(hi)s AND flag <> 4
  WINDOW o AS (PARTITION BY series_id ORDER BY ts))
SELECT series_id, {_BIN} AS step_end, sum(CASE WHEN before_ts > run AND value >= before THEN value - before ELSE value END) AS mm
  FROM x WHERE before_ts IS NOT NULL GROUP BY 1, 2
 HAVING count(DISTINCT date_bin('30 minutes', ts - interval '1 second', timestamptz '2000-01-01 00:00+00')) >= %(whole)s
"""


@functools.cache
def ratios(path: Path = FILE) -> dict[str, float]:
    """The stations' total over ERA5-Land's, by ARSO's code of the gauge."""
    return {str(k): float(v) for k, v in json.loads(path.read_text(encoding="utf-8"))["ratio"].items()}


@dataclasses.dataclass
class StationRain:
    ends: pd.DatetimeIndex  # ends of steps
    points: Array  # [point, step], mm; NaN where too few stations have the step
    stations: Any  # [step], how many had it

    def over(self, weights: Array, ends: pd.DatetimeIndex, until: pd.Timestamp) -> Array:
        """[gauge, step], mm as the stations measure it, for the steps ``ends``; NaN after ``until`` or not known."""
        at = self.ends.get_indexer(ends)
        table = np.where((at >= 0) & np.asarray(ends <= until), self.points[:, np.maximum(at, 0)], np.nan)
        known = np.isfinite(table).all(axis=0)
        return np.asarray(
            np.where(known, (weights / weights.sum(axis=1, keepdims=True)) @ np.nan_to_num(table), np.nan)
        )


def at_points(where: list[tuple[float, float]], places: pd.DataFrame, rows: pd.DataFrame) -> StationRain:
    """``places``: series_id, lat, lon, live; ``rows``: series_id, step_end, mm."""
    places = places.dropna(subset=["lat", "lon"]).set_index("series_id")
    live = places[places["live"]]
    old = places[~places["live"]]
    far = np.hypot((live["lat"].to_numpy()[:, None] - old["lat"].to_numpy()) * KM_LAT,
                   (live["lon"].to_numpy()[:, None] - old["lon"].to_numpy()) * KM_LON)  # fmt: skip
    ends = pd.DatetimeIndex(np.sort(rows["step_end"].unique()))
    table = rows.pivot(index="step_end", columns="series_id", values="mm").reindex(ends)
    mm = table.reindex(columns=live.index).to_numpy(dtype="float64", copy=True)
    for i in range(len(live)):  # the archive is checked by ARSO and has every half hour: it goes first
        for j in np.argsort(-far[i], kind="stable"):  # the nearest last
            if far[i, j] < SAME_KM and old.index[j] in table.columns:
                was = table[old.index[j]].to_numpy(dtype="float64")
                mm[:, i] = np.where(np.isfinite(was), was, mm[:, i])
    have = np.isfinite(mm)
    count = have.sum(axis=1)
    out = np.full((len(where), len(ends)), np.nan)
    for p, (lat, lon) in enumerate(where):
        d = np.hypot((live["lat"].to_numpy() - lat) * KM_LAT, (live["lon"].to_numpy() - lon) * KM_LON)
        order = np.argsort(d, kind="stable")
        g = have[:, order]
        w = np.where(g & (np.cumsum(g, axis=1) <= NEAREST), 1 / (d[order] + 1) ** 2, 0.0)
        ok = count >= LEAST
        out[p, ok] = (w[ok] * np.nan_to_num(mm[:, order][ok])).sum(axis=1) / w[ok].sum(axis=1)
    return StationRain(ends, out, count)


def loaded(where: list[tuple[float, float]], conn: psycopg.Connection[Any] | None, first: pd.Timestamp, last: pd.Timestamp) -> StationRain:  # fmt: skip
    """The steps that end after ``first`` and by ``last``."""
    places = db.fetch_df(_PLACES, conn=conn)
    places["live"] = places["key"].str.startswith("arso:obs:")
    lo, hi = first.floor(STEP), last.floor(STEP)
    parts = [
        db.fetch_df(sql, {"ids": places.loc[places["live"] == live, "series_id"].tolist(), "whole": whole,
                          "lo": lo.to_pydatetime(), "hi": hi.to_pydatetime()}, conn=conn)
        for sql, live, whole in ((_HALF_HOURS, False, WHOLE), (_RUNNING, True, WHOLE_RUNNING))
    ]  # fmt: skip
    rows = pd.concat([p for p in parts if len(p)] or parts[:1], ignore_index=True)
    rows["step_end"] = pd.to_datetime(rows["step_end"], utc=True)
    return at_points(where, places, rows)
