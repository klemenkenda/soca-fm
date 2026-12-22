"""Lake Cerknica: an intermittent lake that no register has, and its area by the day (D-143, docs/studies/cerknica.md).

- **The lake** is an entity of the type ``water_body`` like the others (``lakes``). Its shape is the largest extent
  that satellites saw, since it has no fixed one. The two gauges in it get the relation ``measures``.
- **The area is calculated, not measured**: from the level at Dolenje Jezero (ARSO 5680), by a curve fitted on clear
  Sentinel-2 scenes of October to April (``assets/cerknica.json``, made by ``scripts/build_cerknica.py``). Three series
  say it: the area, and the ends of the range that holds 9 of 10 errors on years not used for the fit, its upper end
  reaching at least to an independent map (ZRC SAZU, 2026), which has more water than our curve. They stand
  once by the day (``daily``, from ARSO's validated archive) and once at the times of the gauge (``live``).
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

import numpy as np
import psycopg
import pyarrow as pa

from soca_fm.registry import sources
from soca_fm.store import loader

SCHEME, CODE = "soca_fm", "lake_cerknica"
SOURCE = "arso_hydro"  # whose level it is; a rule on silence watches the gauge itself, not this
DERIVED = "derived:cerknica"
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
Conn = psycopg.Connection[Any]

_LAKE = """
INSERT INTO entity (type, name, geom, geom_quality, attrs)
VALUES ('water_body', %(name)s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s), 4326)), 'exact', %(attrs)s::jsonb)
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


def run(conn: Conn, again: bool = False) -> dict[str, Any]:
    """The lake, its gauges and its area up to the newest level."""
    with conn.transaction():
        lake = _lake(conn)
        conn.execute(_MEASURES, [lake, DERIVED, list(GAUGES)])
        return {"entity_id": lake, **{step: _values(conn, lake, step, again) for step in FROM}}
