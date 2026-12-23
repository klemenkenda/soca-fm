"""Lake Cerknica: an intermittent lake that no register has, and its area by the day (D-143, docs/studies/cerknica.md).

- **The lake** is an entity of the type ``water_body`` like the others (``lakes``). Its shape is the largest extent
  that satellites saw, since it has no fixed one. The two gauges in it get the relation ``measures``.
- **The area is calculated, not measured**: from the level at Dolenje Jezero (ARSO 5680), by a curve fitted on clear
  Sentinel-2 scenes of October to April (``assets/cerknica.json``, made by ``scripts/build_cerknica.py``). Three series
  say it: the area, and the ends of the range that holds 9 of 10 errors on years not used for the fit, its upper end
  reaching at least to an independent map (ZRC SAZU, 2026), which has more water than our curve. They stand
  once by the day (``daily``, from ARSO's validated archive) and once at the times of the gauge (``live``).
- **The level by the day** (``soca:cerknica:level:daily``) is one series over ARSO's archive and, after it, the means of
  the live gauge. The forecast of the lake (D-146) is made for this series and not for the gauge's own, which the
  river forecasts have: two groups on one series would overwrite each other's scores.
- **What comes** (``outlook``): the stored forecast as level and area, each with its range, and apart from it what
  the lake did in earlier years from a similar level at this time of the year.
- **No value** where the gauge has none (ARSO publishes none of 2025-01-01 to 2026-11-16) and above ``top_cm``, where
  no scene was seen.

``run`` writes only what is new: from ``AGAIN`` days before the newest value on; ``again`` writes the whole history anew
(after a new curve, or when ARSO's archive has grown). Idempotent.
"""

from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import psycopg
import pyarrow as pa

from soca_fm.registry import sources
from soca_fm.store import loader

SCHEME, CODE = "soca_fm", "lake_cerknica"
SOURCE = "arso_hydro"  # whose level it is; a rule on silence watches the gauge itself, not this
DERIVED = "derived:cerknica"
LOCAL = ZoneInfo("Europe/Ljubljana")
NAME = "Cerkniško jezero"
GAUGES = ("arso_hydro:5680", "arso_hydro:5670")
LEVEL = "arso:hydro:surface:5680:water_level_cm:"
ASSETS = Path(__file__).with_name("assets")
AGAIN = dt.timedelta(days=3)
FRESH = dt.timedelta(hours=6)  # an older level says nothing about now
# what each series is made of, its step, and how its times are to be read
FROM = {"daily": (["daily"], "1 day", "local_day"), "live": (["hourly", "live"], None, "instant")}
NAMES = {
    "area": "Area of Lake Cerknica, calculated from the level",
    "area_low": "Area of Lake Cerknica, lower end of the range",
    "area_high": "Area of Lake Cerknica, upper end of the range",
}
DAILY = "soca:cerknica:level:daily"
GROUP, MODEL = "lake_cerknica", "lake_level"  # of the forecast (forecast/targets.yaml)
BEGIN = dt.datetime(1900, 1, 1, tzinfo=dt.UTC)
HOURS = 18  # of a day must be there for its mean
CURRENT = dt.timedelta(hours=36)  # an older forecast is not shown as one
RAIN = "ecmwf_opendata"  # the source of the rain ahead
RAIN_DAYS = 7  # days ahead for which the forecast of rain still says much (correlation 0.5; 0.3 on the eighth)
SEASON, LIKE = 15, 15  # an earlier year is like this one within so many days of the date and cm of the level
COURSE = 60  # days
Conn = psycopg.Connection[Any]

_LAKE = """
INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
VALUES ('water_body', %(name)s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s), 4326)), 'exact', 'public', %(attrs)s::jsonb)
RETURNING entity_id
"""
_SAME_LAKE = """
UPDATE entity SET name = %(name)s, geom = ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s), 4326)), attrs = attrs || %(attrs)s::jsonb
 WHERE entity_id = %(id)s AND (name <> %(name)s OR NOT attrs @> %(attrs)s::jsonb
       OR NOT ST_Equals(geom, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s), 4326))))
"""
_MEASURES = """
INSERT INTO relation (src_id, dst_id, type, attrs, source)
SELECT entity_id, %s, 'measures', '{"confidence": "derived"}', %s FROM entity
 WHERE type = 'monitoring_station' AND attrs->>'origin' = ANY(%s)
ON CONFLICT (src_id, dst_id, type) DO NOTHING
"""
_SERIES = """
INSERT INTO series AS s (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label,
                         time_source, kind, access_class, meta)
VALUES (%(key)s, (SELECT source_id FROM source WHERE name = %(source)s), %(entity)s,
        (SELECT quantity_id FROM quantity WHERE code = 'water_area'), %(variable)s, 'km2', %(statistic)s, %(period)s::interval,
        %(label)s, 'feed', 'derived', %(access)s, %(meta)s::jsonb)
ON CONFLICT (key) DO UPDATE SET (entity_id, quantity_id, access_class, meta) =
   (EXCLUDED.entity_id, EXCLUDED.quantity_id, EXCLUDED.access_class, EXCLUDED.meta)
 WHERE (s.entity_id, s.quantity_id, s.access_class, s.meta) IS DISTINCT FROM
   (EXCLUDED.entity_id, EXCLUDED.quantity_id, EXCLUDED.access_class, EXCLUDED.meta)
"""
_LEVELS = """
SELECT o.ts, avg(o.value) FROM obs o JOIN series s USING (series_id)
 WHERE s.key = ANY(%s) AND o.value IS NOT NULL AND o.ts >= %s
   AND NOT EXISTS (SELECT 1 FROM flag f WHERE f.flag_id = o.flag AND f.masks)
 GROUP BY o.ts ORDER BY o.ts
"""

_DAILY = """
INSERT INTO series AS s (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label,
                         time_source, kind, access_class, meta)
SELECT %(key)s, source_id, (SELECT entity_id FROM entity WHERE type = 'monitoring_station' AND attrs->>'origin' = %(gauge)s
                             ORDER BY entity_id LIMIT 1),
       (SELECT quantity_id FROM quantity WHERE code = 'water_level'), 'water_level_cm', 'cm', 'mean', '1 day',
       'local_day', 'feed', 'derived', %(access)s, %(meta)s::jsonb FROM source WHERE name = %(source)s
ON CONFLICT (key) DO UPDATE SET (entity_id, access_class, meta) = (EXCLUDED.entity_id, EXCLUDED.access_class, EXCLUDED.meta)
 WHERE (s.entity_id, s.access_class, s.meta) IS DISTINCT FROM (EXCLUDED.entity_id, EXCLUDED.access_class, EXCLUDED.meta)
"""
# days of the archive, and where it has none the mean of the hours of the live gauge
_DAYS = """
WITH seen AS (
  SELECT o.series_id, o.ts, o.value FROM obs o
   WHERE o.series_id = ANY(%(ids)s) AND o.value IS NOT NULL AND o.ts >= %(since)s
     AND NOT EXISTS (SELECT 1 FROM flag f WHERE f.flag_id = o.flag AND f.masks)),
archive AS (SELECT (ts AT TIME ZONE 'UTC')::date AS day, value FROM seen WHERE series_id = %(archive)s),
hours AS (SELECT date_trunc('hour', ts AT TIME ZONE 'Europe/Ljubljana') AS hour, avg(value) AS value
            FROM seen WHERE series_id <> %(archive)s GROUP BY 1),
live AS (SELECT hour::date AS day, avg(value) AS value FROM hours GROUP BY 1 HAVING count(*) >= %(hours)s)
SELECT day, value FROM archive UNION ALL
SELECT day, value FROM live WHERE day > %(since)s::date AND day < %(today)s AND NOT EXISTS (SELECT 1 FROM archive a WHERE a.day = live.day)
 ORDER BY 1
"""
_FORECAST = """
SELECT r.run_id, r.issue_time, r.inputs->'groups'->%(group)s->'covariates'->'runs_ahead' AS rain
  FROM forecast_run r JOIN model m USING (model_id)
 WHERE m.name = %(model)s AND r.scenario_run_id IS NULL AND r.status = 'done' AND r.inputs->'groups' ? %(group)s
   AND r.issue_time > %(since)s AND r.issue_time <= %(at)s ORDER BY r.issue_time DESC LIMIT 1
"""


@lru_cache(maxsize=1)
def calibration() -> dict[str, Any]:
    out: dict[str, Any] = json.loads((ASSETS / "cerknica.json").read_text(encoding="utf-8"))
    return out


@lru_cache(maxsize=1)
def outlines() -> dict[int | None, dict[str, Any]]:
    """The outline by level in cm; under None the largest extent."""
    features = json.loads((ASSETS / "cerknica_outlines.geojson").read_text(encoding="utf-8"))["features"]
    return {f["properties"]["level_cm"]: f["geometry"] for f in features}


def area(level: Any) -> Any:
    """(area, low, high) in km2 for levels in cm, one row each; NaN above the highest level seen from space."""
    curve = np.array(calibration()["curve"], float)
    x = np.asarray(level, float)
    out = np.stack([np.interp(x, curve[:, 0], c) / 100 for c in curve[:, 1:].T], axis=-1)
    out[~(x <= calibration()["top_cm"])] = np.nan
    return out


def now(level: float | None, ts: dt.datetime | None, at: dt.datetime) -> dict[str, Any]:
    """The area at the newest level in m2, or why there is none: ``no_level``, ``old`` or ``too_high``."""
    c = calibration()
    out: dict[str, Any] = {"level_cm": level, "ts": ts, "area_m2": None, "low_m2": None, "high_m2": None, "why_not": None, "outline": None}  # fmt: skip
    if level is None or ts is None:
        out["why_not"] = "no_level"
    elif at - ts > FRESH:
        out["why_not"] = "old"
    elif level > c["top_cm"]:
        out["why_not"] = "too_high"
    else:
        out.update(zip(("area_m2", "low_m2", "high_m2"), (area([level])[0] * 1e6).round().tolist(), strict=True))
        if level >= c["certain_from_cm"]:
            out["outline"] = outlines()[round(level / 10) * 10]
    return {**out, "top_cm": c["top_cm"], "outline_from_cm": c["certain_from_cm"], "largest_m2": c["extent_ha"] * 10_000,
            "images": {"n": c["dates"], "first": c["first"], "last": c["last"]}}  # fmt: skip


def history(days: dict[dt.date, float]) -> dict[str, Any]:
    """The level of every day from the first to the last, None where there is none, with the curve."""
    c, first = calibration(), min(days)
    every = (first + dt.timedelta(n) for n in range((max(days) - first).days + 1))
    return {"first": first, "levels": [None if (v := days.get(d)) is None else round(v) for d in every],
            "curve": c["curve"], "outline_from_cm": c["certain_from_cm"], "top_cm": c["top_cm"], "largest_m2": c["extent_ha"] * 10_000,
            "images": {"n": c["dates"], "first": c["first"], "last": c["last"]}}  # fmt: skip


def _lake(conn: Conn) -> int:
    attrs = {"origin": f"{SCHEME}:{CODE}", "register": {"kind": "intermittent"}, "water_today": True}  # fmt: skip
    row = {"name": NAME, "geom": json.dumps(outlines()[None]), "attrs": json.dumps(attrs)}
    found = conn.execute("SELECT entity_id FROM entity_xref WHERE scheme = %s AND code = %s", [SCHEME, CODE]).fetchone()
    if found:
        conn.execute(_SAME_LAKE, {**row, "id": found[0]})
        return int(found[0])
    made = conn.execute(_LAKE, row).fetchone()
    assert made is not None
    conn.execute("INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, %s, %s)", [made[0], SCHEME, CODE])
    return int(made[0])


def _values(conn: Conn, lake: int, step: str, again: bool) -> dict[str, int]:
    parts, period, label = FROM[step]
    keys = [f"soca:cerknica:{v}:{step}" for v in NAMES]
    for key, variable in zip(keys, NAMES, strict=True):
        meta = {
            "name": NAMES[variable],
            "calculated": True,
            "from": LEVEL + parts[-1],
            "fitted_on": "Sentinel-2, October to April",
        }
        conn.execute(_SERIES, {
            "key": key, "source": SOURCE, "entity": lake, "variable": variable, "period": period, "label": label,
            "statistic": "mean" if period else "instant", "access": sources.access_class(SOURCE), "meta": json.dumps(meta),
        })  # fmt: skip
    ids = dict(conn.execute("SELECT key, series_id FROM series WHERE key = ANY(%s)", [keys]).fetchall())
    newest = conn.execute("SELECT max(ts) FROM obs WHERE series_id = %s", [ids[keys[0]]]).fetchone()
    since = dt.datetime(1900, 1, 1, tzinfo=dt.UTC)
    if newest and newest[0] and not again:
        since = newest[0] - AGAIN
    rows = conn.execute(_LEVELS, [[LEVEL + p for p in parts], since]).fetchall()
    if not rows:
        return {"levels": 0, "too_high": 0}
    found = area([v for _, v in rows])
    known = np.isfinite(found[:, 0])
    ts = np.array([t.astimezone(dt.UTC).replace(tzinfo=None) for t, _ in rows], "datetime64[us]")[known]
    if len(ts):
        for i, key in enumerate(keys):
            table = pa.table({
                "series_id": np.full(len(ts), ids[key], np.int32), "ts": pa.array(ts, pa.timestamp("us", tz="UTC")),
                "value": found[known, i], "flag": np.zeros(len(ts), np.int16),
            })  # fmt: skip
            loader._store_obs(conn, table, overwrite=True)
    return {"levels": len(rows), "too_high": int((~known).sum())}


def _ids(conn: Conn, *keys: str) -> dict[str, int]:
    """The numbers of these series. A table in many parts is read by a number known beforehand: with a join on the key
    each part is searched (6 s in place of 0.1 s for the days since 1954)."""
    rows = conn.execute("SELECT key, series_id FROM series WHERE key = ANY(%s)", [list(keys)])
    return {str(k): int(i) for k, i in rows}


def _level(conn: Conn, again: bool, at: dt.datetime) -> int:
    """The daily means of the level up to yesterday."""
    meta = {
        "name": "Level of Lake Cerknica at Dolenje Jezero, mean of the day",
        "calculated": True,
        "from": LEVEL + "live",
    }
    conn.execute(_DAILY, {"key": DAILY, "source": SOURCE, "gauge": GAUGES[0], "access": sources.access_class(SOURCE),
                          "meta": json.dumps(meta)})  # fmt: skip
    ids = _ids(conn, DAILY, *(LEVEL + s for s in ("daily", "hourly", "live")))
    newest = conn.execute("SELECT max(ts) FROM obs WHERE series_id = %s", [ids[DAILY]]).fetchone()
    since = newest[0] - AGAIN if newest and newest[0] and not again else BEGIN
    rows = conn.execute(_DAYS, {"ids": [i for k, i in ids.items() if k != DAILY], "archive": ids.get(LEVEL + "daily", -1),
                                "since": since, "hours": HOURS, "today": at.astimezone(LOCAL).date()}).fetchall()  # fmt: skip
    if rows:
        ts = np.array([d for d, _ in rows], "datetime64[us]")
        table = pa.table({
            "series_id": np.full(len(rows), ids[DAILY], np.int32), "ts": pa.array(ts, pa.timestamp("us", tz="UTC")),
            "value": np.array([v for _, v in rows], float), "flag": np.zeros(len(rows), np.int16),
        })  # fmt: skip
        loader._store_obs(conn, table, overwrite=True)
    return len(rows)


def _m2(low: float, middle: float, high: float) -> list[float | None]:
    """The area of a forecast level: the error of the level and that of the curve together, as independent ones."""
    at = area([low, middle, high]) * 1e6
    if not np.isfinite(at[1]).all():
        return [None] * 3
    mid, least, most = at[1]
    # a level above the highest scene has no area: the end of the curve stands for it, its range is the widest
    down, up = (
        mid - at[0][0],
        (at[2][0] if np.isfinite(at[2][0]) else area([calibration()["top_cm"]])[0][0] * 1e6) - mid,
    )
    return [
        round(max(mid - float(np.hypot(down, mid - least)), 0)),
        round(mid),
        round(mid + float(np.hypot(up, most - mid))),
    ]


def courses(days: dict[dt.date, float], today: dt.date, level: float, first: dt.date) -> list[dict[str, Any]]:
    """What the lake did in earlier years from a similar level at this time of the year: one course a year. The day most
    like ``today`` in level stands for today; the course is given from ``first`` on. Not a forecast."""
    ahead = (first - today).days
    out = []
    for year in range(min(days, default=today).year, today.year):
        middle = dt.date(year, today.month, min(today.day, 28))
        near = [middle + dt.timedelta(days=i) for i in range(-SEASON, SEASON + 1)]
        like = [
            (abs(days[d] - level), abs((d - middle).days), d)
            for d in near
            if d in days and abs(days[d] - level) <= LIKE
        ]
        if not like:
            continue
        start = min(like)[2]
        course = [days.get(start + dt.timedelta(days=i)) for i in range(ahead, ahead + COURSE)]
        if sum(v is not None for v in course) >= COURSE // 2:
            out.append({"year": year, "level_cm": course})
    return out


def outlook(conn: Conn, at: dt.datetime) -> dict[str, Any]:
    """The coming days: ``days`` from tomorrow on, each ``level_cm`` and ``area_m2`` as [low, middle, high] (5, 50 and 95 %;
    the area with the error of the curve in it, None above ``top_cm``), and ``past``, the courses of earlier years from the
    same day on, from a level like the newest reading (a mean of the last day lies far off when the lake rises). ``issued_at`` is None and ``days`` empty when there is no forecast of the last 36 hours."""
    out: dict[str, Any] = {"issued_at": None, "rain_from": None, "rain_days": RAIN_DAYS, "days": [], "past": []}
    series = _ids(conn, DAILY).get(DAILY)
    if series is None:
        return out
    rows = conn.execute("SELECT ts, value FROM obs WHERE series_id = %s AND ts >= %s ORDER BY ts", [series, BEGIN])
    level = {ts.astimezone(dt.UTC).date(): float(v) for ts, v in rows if v is not None}
    made = at.astimezone(LOCAL).date()
    run = conn.execute(_FORECAST, {"group": GROUP, "model": MODEL, "since": at - CURRENT, "at": at}).fetchone()
    if run:
        made = run[1].astimezone(LOCAL).date()
        found: dict[dt.date, dict[int, float]] = {}
        for ts, q, v in conn.execute(
            """SELECT valid_ts, q, value FROM forecast_value
                WHERE run_id = %s AND series_id = %s AND q IN (50, 500, 950)
                  AND valid_ts BETWEEN %s AND %s ORDER BY valid_ts""",
            [run[0], series, run[1] - dt.timedelta(days=2), run[1] + dt.timedelta(days=12)],
        ):  # fmt: skip
            found.setdefault(ts.astimezone(dt.UTC).date(), {})[q] = float(v)
        out["days"] = [
            {"day": d, "level_cm": [round(q[k], 1) for k in (50, 500, 950)], "area_m2": _m2(q[50], q[500], q[950])}
            for d, q in found.items()
            if d > made and len(q) == 3
        ]
        if out["days"]:
            out["issued_at"], out["rain_from"] = run[1], max(run[2] or [None])
    now = conn.execute(
        """SELECT l.ts, l.value FROM series_latest l JOIN series s USING (series_id) LEFT JOIN flag f ON f.flag_id = l.flag
            WHERE s.key = %s AND l.value IS NOT NULL AND NOT coalesce(f.masks, false)""",
        [LEVEL + "live"],
    ).fetchone()
    if now and at - now[0] <= CURRENT:
        out["past"] = courses(level, now[0].astimezone(LOCAL).date(), float(now[1]), made + dt.timedelta(days=1))
    return out


def run(conn: Conn, again: bool = False) -> dict[str, Any]:
    """The lake, its gauges and its area up to the newest level."""
    with conn.transaction():
        lake = _lake(conn)
        conn.execute(_MEASURES, [lake, DERIVED, list(GAUGES)])
        done = {step: _values(conn, lake, step, again) for step in FROM}
        return {"entity_id": lake, **done, "days": _level(conn, again, dt.datetime.now(dt.UTC))}
