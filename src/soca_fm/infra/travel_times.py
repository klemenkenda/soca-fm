"""How long high water takes from one gauge of the Sora rivers to the next (D-235).

    python -m soca_fm.infra travel-times      count again (job, once a week)

For every flood wave at the lower gauge the flow at the upper one is shifted by half an hour at a time until the two courses
fit best; that shift is the travel time of the wave. Only values of an hour or finer can tell it: ARSO's live feed, its
hourly pages, and the copy of those pages from the summer of 2020. The long archive has daily means.

What comes out is a count and hours, never a measured value. It is no promise of warning time: where the rain falls at the
lower gauge first, that one rises first.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

STEP = pd.Timedelta("30min")
# upper and lower gauge by ARSO's code, along the river
PAIRS = (("4222", "4230"), ("4230", "4200"), ("4270", "4298"), ("4298", "4200"), ("4200", "4209"))
SOURCES = ("arso_live", "arso_hydro", "atena")
LEAST_WAVES = 8  # with fewer nothing is told
TOLD_FROM = 1.0  # hours: two steps; below that the spacing of the values says more than the river
SHIFTS = range(-4, 21)  # steps
RISE = 1.8  # a wave stands so many times above the lowest flow of the two days before
RISE_ABOVE = 1.5  # and at the upper gauge
FIT = 0.8  # correlation of the two courses; below it they are not the same wave
SPANS_APART = pd.Timedelta("30D")

_VALUES = """
SELECT e.attrs->>'origin' AS gauge, o.ts, o.value
  FROM entity e JOIN series s USING (entity_id) JOIN source c USING (source_id) JOIN quantity q USING (quantity_id)
  JOIN obs o USING (series_id)
 WHERE e.type = 'monitoring_station' AND e.attrs->>'origin' = ANY(%s) AND c.name = ANY(%s) AND q.code = 'discharge'
   AND s.kind = 'measured' AND (s.period IS NULL OR s.period <= interval '1 hour') AND o.ts >= '2020-01-01'
"""


def flow(rows: list[tuple[str, dt.datetime, float]]) -> pd.DataFrame:
    """A column for each gauge on steps of half an hour. An hourly record gets the step between two of its values."""
    frame = pd.DataFrame(rows, columns=["gauge", "ts", "value"])
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True).dt.round(STEP)
    wide = frame.pivot_table(index="ts", columns="gauge", values="value", aggfunc="mean")
    return wide.asfreq(STEP).interpolate(limit=1, limit_area="inside") if len(wide) else wide


def shifts(up: pd.Series, down: pd.Series) -> list[float]:
    """Hours from the upper to the lower gauge, one for each wave; below zero: the lower one rose first."""
    top = down.rolling(49, center=True, min_periods=20).max()
    peaks = down[(down == top) & (down > RISE * down.rolling(96, min_periods=12).min())]
    out: list[float] = []
    last = None
    for at in peaks.index:
        if last is not None and at - last < pd.Timedelta("8h"):
            continue
        last = at
        near = up.loc[at - pd.Timedelta("10h") : at + pd.Timedelta("2h")].dropna()
        if len(near) < 15:
            continue
        crest = near.idxmax()
        before = up.loc[crest - pd.Timedelta("2D") : crest].min()
        if crest in (near.index[0], near.index[-1]) or near[crest] < RISE_ABOVE * before:
            continue
        course = down.loc[at - pd.Timedelta("12h") : at + pd.Timedelta("12h")]
        fits = [(course.corr(up.shift(k).reindex(course.index)), k) for k in SHIFTS]
        best, k = max((f if np.isfinite(f[0]) else (-1.0, f[1])) for f in fits)
        if best >= FIT:
            out.append(k * STEP / pd.Timedelta("1h"))
    return out


def summary(hours: list[float]) -> dict[str, Any]:
    """What can be told of so many waves: the median and the middle half, or only that it is less than an hour."""
    found: dict[str, Any] = {"waves": len(hours), "lower_first": None, "median_h": None,
                             "low_h": None, "high_h": None, "below_h": None}  # fmt: skip
    if len(hours) < LEAST_WAVES:
        return found
    low, median, high = (round(float(v), 1) for v in np.quantile(hours, [0.25, 0.5, 0.75]))
    if median < TOLD_FROM:
        return {**found, "below_h": TOLD_FROM}
    # on a reach this long the lower gauge should rise later; where it did not, the rain came down there first
    return {**found, "lower_first": sum(h <= 0 for h in hours), "median_h": median, "low_h": low, "high_h": high}


def spans(days: pd.DatetimeIndex) -> list[list[str]]:
    """The stretches of days with values, [first, last]; a month without any parts two of them."""
    out: list[list[pd.Timestamp]] = []
    for d in days:
        if out and d - out[-1][1] < SPANS_APART:
            out[-1][1] = d
        else:
            out.append([d, d])
    return [[a.date().isoformat(), b.date().isoformat()] for a, b in out]


def run(conn: psycopg.Connection[Any], now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or dt.datetime.now(dt.UTC)
    codes = sorted({f"arso_hydro:{c}" for p in PAIRS for c in p})
    ids = dict(
        conn.execute(
            "SELECT attrs->>'origin', entity_id FROM entity WHERE type = 'monitoring_station' AND attrs->>'origin' = ANY(%s)",
            [codes],
        ).fetchall()
    )
    wide = flow(conn.execute(_VALUES, [codes, list(SOURCES)]).fetchall())
    rows = []
    for i, (a, b) in enumerate(PAIRS):
        up, down = f"arso_hydro:{a}", f"arso_hydro:{b}"
        if up not in ids or down not in ids:
            continue
        both = wide[[up, down]].dropna() if {up, down} <= set(wide.columns) else pd.DataFrame(index=wide.index[:0])
        found = summary(shifts(wide[up], wide[down]) if len(both) else [])
        used = spans(pd.DatetimeIndex(both.index).normalize().unique())
        rows.append([i, ids[up], ids[down], *found.values(), Jsonb(used), now])
    with conn.transaction():
        conn.execute("DELETE FROM river_travel")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO river_travel (place, from_id, to_id, waves, lower_first, median_h, low_h, high_h, below_h, spans, "
                "reckoned_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                rows,
            )
    return {"pairs": len(rows), "waves": sum(r[3] for r in rows), "told": sum(r[5] is not None for r in rows)}
