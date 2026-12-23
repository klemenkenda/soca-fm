"""Planned power cuts of Elektro Celje from the stored lists (connector ``celje_cuts``), for admins only (D-202).

One event per notice and beginning, read as those of the other distributors (``power_cuts``). The class of the events
is that of their source, ``internal``. The position is a point in the settlement that the area begins with ("Podčetrtek z
okolico"), at most 60 km from the town of the unit, since many names repeat; without one the cut has no position. The event is
linked to its municipality; no place is made for it.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from . import power_cuts
from .store import Parsed

SOURCE = "celje_cuts"
poll_time = power_cuts.poll_time


def parse(path: Path) -> Parsed:
    """One stored list, ``raw/celje_cuts/files/<day>/celje_<stamp>.json.gz``."""
    who, _ = power_cuts._parts(path)
    cuts = json.loads(gzip.decompress(path.read_bytes()))
    rows = power_cuts.rows(who, cuts)
    return Parsed(pd.DataFrame(rows, columns=power_cuts.COLUMNS), rows_read=len(cuts))


# "Celja z okolico" is Celje in the genitive; other declined names find no settlement
_PLACE = """
WITH s AS MATERIALIZED (
  SELECT geom, lower(split_part(name, '/', 1)) AS name FROM entity WHERE type = 'settlement' AND geom IS NOT NULL
), e AS (
  SELECT event_id, lower(attrs->>'unit') AS unit,
         regexp_replace(lower(split_part(attrs->>'area', ',', 1)), '^celja( |$)', 'celje\\1') AS area
    FROM event
   WHERE source_id = (SELECT source_id FROM source WHERE name = %(source)s) AND geom IS NULL
), pt AS (
  SELECT e.event_id, ST_PointOnSurface(f.geom) AS geom
    FROM e JOIN s u ON u.name = e.unit
    JOIN LATERAL (SELECT a.geom FROM s a
                   WHERE (e.area = a.name OR starts_with(e.area, a.name || ' '))
                     AND ST_DWithin(a.geom::geography, u.geom::geography, 60000)
                   ORDER BY length(a.name) DESC, ST_Distance(a.geom, u.geom) LIMIT 1) f ON true
)
UPDATE event v SET geom = pt.geom, geom_quality = 'settlement',
       entity_id = coalesce(v.entity_id, (SELECT m.entity_id FROM entity m WHERE m.type = 'municipality'
                                           AND ST_Intersects(m.geom, pt.geom) ORDER BY m.entity_id LIMIT 1))
  FROM pt WHERE pt.event_id = v.event_id
"""


def after(conn: psycopg.Connection[Any], path: Path) -> int:
    return power_cuts.close(conn, path, SOURCE) + int(conn.execute(_PLACE, {"source": SOURCE}).rowcount)
