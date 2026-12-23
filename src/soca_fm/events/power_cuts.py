"""Power cuts from the stored lists of the electricity distributors (connector ``power_cuts``).

One event per distributor, place and beginning. The place is the transformer station (Maribor, Gorenjska) or the
street or settlement (Primorska). Several branches of one station that are cut at once are one event.
``t_end`` is the end the distributor expects; none for an unplanned cut that gives none, as long as it lasts.
There is no severity: nobody says how many customers are cut off.

A cut called off is not an event. A cut that the distributor's newest list no longer has, though its time is not over,
ends at that list; one that had not begun is deleted, because it never happened (``close``). Each distributor has files
of its own, so one that does not answer ends nothing.

The position is that of the station where it is given (Maribor, on the day of the cut); otherwise a point in
the settlement, found by name (``place``), with quality ``settlement``.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from soca_fm.ingest import timeutil

from .store import Parsed

SOURCE = "power_cuts"
FILE = re.compile(r"(?P<who>maribor|gorenjska|primorska|celje)_(?P<stamp>\d{8}T\d{6})\.json\.gz$")
NAMES = {"maribor": "Elektro Maribor", "gorenjska": "Elektro Gorenjska", "primorska": "Elektro Primorska"}
NAMES["celje"] = "Elektro Celje"  # of a source of its own, for admins only (``celje_cuts``)
COLUMNS = ["type", "ext_id", "t_start", "t_end", "x", "y", "srid", "geom_quality", "attrs"]


def _parts(path: Path) -> tuple[str, dt.datetime]:
    m = FILE.search(path.name)
    if not m:
        raise ValueError(f"{path.name}: not a stored list of power cuts")
    return m["who"], dt.datetime.strptime(m["stamp"], "%Y%m%dT%H%M%S").replace(tzinfo=dt.UTC)


def poll_time(path: Path) -> dt.datetime:
    return _parts(path)[1]


def _utc(local: str | None) -> pd.Timestamp | None:
    if not local:
        return None
    return timeutil.local_to_utc(pd.Timestamp(local), ambiguous="first", nonexistent="shift_forward")


def rows(who: str, cuts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for c in cuts:
        if c["state"] == "cancelled":
            continue
        begins, ends = _utc(c["start"]), _utc(c["end"])
        assert begins is not None
        if ends is not None and ends <= begins:
            continue
        places = c.get("places") or []
        where = c.get("code") or c.get("station") or f"{c.get('town')}/{'+'.join(places)}"
        ext_id = f"{who}:{c['kind']}:{where}:{begins:%Y%m%dT%H%M}"
        known = c.get("lat") is not None and c.get("lon") is not None
        before = out.get(ext_id)
        if before:  # another branch of the same station
            if ends is not None and before["t_end"] is not None:
                before["t_end"] = max(before["t_end"], ends)
            continue
        out[ext_id] = {
            "type": f"power_cut_{c['kind']}",
            "ext_id": ext_id,
            "t_start": begins,
            "t_end": ends,
            "x": c["lon"] if known else None,
            "y": c["lat"] if known else None,
            "srid": 4326 if known else None,
            "geom_quality": "exact" if known else "unknown",
            "attrs": {
                "distributor": NAMES[who],
                "station": c.get("station"),
                "area": c.get("area"),
                "town": c.get("town"),
                **{k: c[k] for k in ("unit", "office") if c.get(k)},  # Elektro Celje
                "places": places or None,
                "reason": c.get("reason"),
                "ended_early": False,
            },
        }
    return list(out.values())


def parse(path: Path) -> Parsed:
    """One stored list, ``raw/power_cuts/files/<day>/<distributor>_<stamp>.json.gz``."""
    who, _ = _parts(path)
    cuts = json.loads(gzip.decompress(path.read_bytes()))
    return Parsed(pd.DataFrame(rows(who, cuts), columns=COLUMNS), rows_read=len(cuts))


# Settlements by name. Primorska: the settlement called like the street or hamlet that lies nearest to the post
# town (at most 25 km: many names repeat), else the post town itself. Gorenjska: the text begins with the settlement
# ("KRANJ SAVSKA LOKA"): the longest settlement name it begins with, nearest to the area's own town.
# A town may be bilingual on one side only ("Izola/Isola").
_PLACE = """
WITH s AS MATERIALIZED (
  SELECT entity_id, geom, lower(split_part(name, '/', 1)) AS name FROM entity WHERE type = 'settlement' AND geom IS NOT NULL
), e AS (
  SELECT event_id, lower(split_part(attrs->>'town', '/', 1)) AS town, lower(attrs->'places'->>0) AS place,
         regexp_split_to_array(lower(coalesce(attrs->>'area', '')), '[, ]+') AS area
    FROM event
   WHERE source_id = (SELECT source_id FROM source WHERE name = %(source)s) AND geom IS NULL AND attrs ? 'places'
     AND jsonb_typeof(attrs->'places') = 'array'
), found AS (
  SELECT e.event_id, coalesce(
    CASE WHEN e.town IS NOT NULL THEN
      (SELECT a.geom FROM s a JOIN s t ON t.name = e.town
        WHERE a.name = e.place AND ST_DWithin(a.geom::geography, t.geom::geography, 25000)
        ORDER BY ST_Distance(a.geom, t.geom) LIMIT 1)
    ELSE
      (SELECT a.geom FROM s a LEFT JOIN s t ON t.name = ANY(e.area)
        WHERE e.place = a.name OR starts_with(e.place, a.name || ' ')
        ORDER BY length(a.name) DESC, ST_Distance(a.geom, t.geom) NULLS LAST LIMIT 1)
    END,
    (SELECT t.geom FROM s t WHERE t.name = e.town ORDER BY ST_Area(t.geom) DESC LIMIT 1)) AS geom
  FROM e
), pt AS (
  SELECT event_id, ST_PointOnSurface(geom) AS geom FROM found WHERE geom IS NOT NULL
)
UPDATE event v SET geom = pt.geom, geom_quality = 'settlement',
       entity_id = coalesce(v.entity_id, (SELECT m.entity_id FROM entity m WHERE m.type = 'municipality'
                                           AND ST_Intersects(m.geom, pt.geom) ORDER BY m.entity_id LIMIT 1))
  FROM pt WHERE pt.event_id = v.event_id
"""


def place(conn: psycopg.Connection[Any]) -> int:
    """Give the cuts without a position a point in their settlement."""
    return int(conn.execute(_PLACE, {"source": SOURCE}).rowcount)


_MISSING = """s.source_id = e.source_id AND s.name = %(source)s AND starts_with(e.ext_id, %(who)s || ':')
  AND e.last_seen < %(at)s AND (e.t_end IS NULL OR e.t_end > %(at)s)"""


def close(conn: psycopg.Connection[Any], path: Path, source: str = SOURCE) -> int:
    """End what the distributor's list no longer has though its time is not over."""
    who, at = _parts(path)
    params = {"source": source, "who": who, "at": at}
    never = conn.execute(
        f"DELETE FROM event e USING source s WHERE {_MISSING} AND e.t_start >= %(at)s", params
    ).rowcount
    ended = conn.execute(
        f"""UPDATE event e SET t_end = %(at)s, attrs = e.attrs || '{{"ended_early": true}}' FROM source s WHERE {_MISSING}""",
        params,
    ).rowcount
    return int(never + ended)


def after(conn: psycopg.Connection[Any], path: Path) -> int:
    return close(conn, path) + place(conn)
