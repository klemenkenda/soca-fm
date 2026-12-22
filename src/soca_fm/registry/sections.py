"""The road sections of NAP's floating-car data: where each one runs and what it is called (D-107).

The feed of travel times has only numbers. NAP's table of locations has a line and a road for each; it
hardly ever changes, so it is fetched by hand (``python -m soca_fm.ingest nap sections``) and kept as
``raw/nap/files/sections_<version>.csv.gz``. Every sync places the sections that have no position yet,
as new ones appear in the feed every day, and all of them when there is a newer file.

``attrs.register`` keeps the road, its class (for the zoom of the map: 1 motorways and expressways, 2 main
roads, 3 regional roads and slip roads, 4 the rest) and the name. ``entities.apply`` gives the name
again at each sync, because the feed's own record has none.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from soca_fm.store import db

log = logging.getLogger(__name__)
SCHEME = "nap_fcd"


def newest(raw: Path) -> Path | None:
    files = sorted((Path(raw) / "nap" / "files").glob("sections_*.csv.gz"), key=lambda p: (len(p.name), p.name))
    return files[-1] if files else None


def road(code: str) -> tuple[str, int]:
    """(what people call the road, its class) from NAP's name of it: "AC-A2", "G2-106", "LC-102120".
    The number of a local road is on no sign, so it is not said."""
    kind, _, number = code.partition("-")
    if kind in ("AC", "HC"):
        return number or "Motorway", 1
    if kind == "PRK":
        return f"Slip road of {number}" if number else "Slip road", 3
    if re.fullmatch(r"G[\dC]", kind):
        return f"Main road {code}", 2
    if re.fullmatch(r"R\d|RT", kind):
        return f"Regional road {code}", 3
    return "Local road", 4


_WANTED = f"""
SELECT x.code FROM entity_xref x JOIN entity e USING (entity_id)
 WHERE x.scheme = '{SCHEME}' AND e.type = 'road_segment' AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.geom IS NULL OR e.attrs->'register'->>'file' IS DISTINCT FROM %s)
"""
_STAGE = """
CREATE TEMP TABLE _section (code text PRIMARY KEY, road text, label text, class int, line text,
                            entity_id bigint, geom geometry, middle geometry, name text) ON COMMIT DROP;
CREATE TEMP TABLE _town ON COMMIT DROP AS
SELECT entity_id, name, ST_Subdivide(geom, 64) AS geom FROM entity WHERE type = 'settlement' AND geom IS NOT NULL;
CREATE INDEX ON _town USING gist (geom); ANALYZE _town
"""
_PLACE = f"""
UPDATE _section s SET entity_id = x.entity_id, geom = ST_GeomFromText(s.line, 4326), name = s.label
  FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = s.code;
UPDATE _section SET middle = ST_LineInterpolatePoint(geom, 0.5);
UPDATE _section s SET name = s.label || ' near ' || t.name FROM _town t WHERE ST_Intersects(t.geom, s.middle);
CREATE INDEX ON _section (entity_id); ANALYZE _section;
UPDATE alert a SET title = s.name || substr(a.title, length(e.name) + 1)
  FROM _section s JOIN entity e USING (entity_id)
 WHERE a.entity_id = e.entity_id AND e.name <> s.name AND starts_with(a.title, e.name || ': ')
"""
_WRITE = """
UPDATE entity e SET geom = s.geom, geom_quality = 'exact', name = s.name,
       attrs = e.attrs || jsonb_build_object('register', jsonb_build_object(
               'source', 'nap', 'file', %s::text, 'road', s.road, 'class', s.class, 'name', s.name))
  FROM _section s WHERE e.entity_id = s.entity_id
"""


def place(conn: psycopg.Connection[Any], raw: Path) -> int:
    """Give the sections that need it their line and name. Returns how many were written."""
    path = newest(raw)
    if path is None:
        return 0
    wanted = {code for (code,) in conn.execute(_WANTED, [path.name])}
    if not wanted:
        return 0
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    table = table[table["code"].isin(wanted)]
    if table.empty:
        return 0
    conn.execute(_STAGE)
    rows = ((code, name, *road(name), line) for code, name, line in table.itertuples(index=False, name=None))
    db.copy_rows(conn, "_section", ("code", "road", "label", "class", "line"), rows)
    conn.execute(_PLACE)
    n = conn.execute(_WRITE, [path.name]).rowcount
    conn.execute("DROP TABLE _section, _town")
    if n < len(wanted):
        log.info("road sections: %d placed, %d are not in %s", n, len(wanted) - n, path.name)
    return n
