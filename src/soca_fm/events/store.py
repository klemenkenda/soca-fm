"""Events into the table ``event``: the types, and one upsert for every importer.

An importer hands over a frame with the columns of ``COLUMNS`` (only ``type``, ``ext_id`` and
``t_start`` are required). ``x``, ``y`` and ``srid`` are a point in the coordinate system the
provider uses; the geometry is built and transformed in SQL, never in Python. ``wkt`` is an outline in
WGS 84 instead of a point, for an event that covers an area (an official warning).

The upsert is on ``(source_id, ext_id)``. Reading the same file again changes nothing; a file read
later with the same events moves only ``last_seen``; an older file never overwrites what a newer
one said. ``access_class`` is the class of the source (``registry/sources.py``).
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import math
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from soca_fm.registry import sources as registry_sources
from soca_fm.store import db

from . import links

Conn = psycopg.Connection[Any]

TYPES = Path(__file__).with_name("event_types.csv")
COLUMNS = ("type", "ext_id", "t_start", "t_end", "x", "y", "srid", "geom_quality", "entity_id", "entity_key", "severity", "magnitude", "attrs", "wkt")  # fmt: skip
QUALITIES = ("exact", "approximate", "settlement", "unknown")

# D48/GK (EPSG:3912) with the national seven-parameter shift: what D-024 checked against the
# motorways. A database may know 3912 with a three-parameter shift instead (tens of metres off),
# so its own definition is used only where it agrees with this one to a metre (``_d48``); given
# in words the transformation is right everywhere but some 200 times slower. D96/TM (EPSG:3794)
# needs nothing of the kind.
D48 = (
    "+proj=tmerc +lat_0=0 +lon_0=15 +k=0.9999 +x_0=500000 +y_0=-5000000 +ellps=bessel "
    "+towgs84=409.545,72.164,486.872,3.085957,5.469110,-11.020289,17.919665 +units=m +no_defs"
)
SRIDS = (4326, 3794, 3912)


@dataclasses.dataclass
class Parsed:
    """What an importer read from one file (or from all files of a kind)."""

    rows: pd.DataFrame  # the columns of COLUMNS, as many of them as the importer knows
    gone: list[str] = dataclasses.field(default_factory=list)  # ext_ids the provider withdrew
    # (old, new) ext_ids of one event whose id changed: the old one goes, unless the two have different places
    renamed: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    touch: bool = False  # only say "seen again": a second feed that repeats events with less detail
    whole: bool = False  # the rows are everything the source has of these types: the rest is deleted
    rows_read: int = 0  # rows of the file, where that differs from the events (one row per person, per unit)


@dataclasses.dataclass
class Written:
    new: int = 0
    changed: int = 0  # anything but last_seen
    seen: int = 0  # only last_seen moved
    deleted: int = 0

    @property
    def rows(self) -> int:
        return self.new + self.changed + self.deleted


def sync_types(conn: Conn, path: Path | None = None) -> int:
    """event_types.csv -> event_type, parents first. Returns the rows written or changed."""
    with (path or TYPES).open(encoding="utf-8", newline="") as f:
        rows = [{k: (v or "").strip() or None for k, v in r.items()} for r in csv.DictReader(f)]
    codes = {r["code"] for r in rows}
    for r in rows:
        if r["parent"] and r["parent"] not in codes:
            raise ValueError(f"event_types.csv: parent {r['parent']!r} of {r['code']!r} is not a type")
    n = 0
    for r in sorted(rows, key=lambda r: r["parent"] is not None):  # the file has two levels
        n += conn.execute(
            """
            INSERT INTO event_type AS t (code, parent, name_en, name_sl, severity_scale)
            VALUES (%(code)s, %(parent)s, %(name_en)s, %(name_sl)s, %(severity_scale)s)
            ON CONFLICT (code) DO UPDATE
               SET parent = EXCLUDED.parent, name_en = EXCLUDED.name_en, name_sl = EXCLUDED.name_sl,
                   severity_scale = EXCLUDED.severity_scale
             WHERE (t.parent, t.name_en, t.name_sl, t.severity_scale)
                   IS DISTINCT FROM (EXCLUDED.parent, EXCLUDED.name_en, EXCLUDED.name_sl, EXCLUDED.severity_scale)
            """,
            r,
        ).rowcount
    return n


def type_codes(path: Path | None = None) -> set[str]:
    with (path or TYPES).open(encoding="utf-8", newline="") as f:
        return {r["code"] for r in csv.DictReader(f)}


_STAGE = """
CREATE TEMP TABLE IF NOT EXISTS _event (
  type text, ext_id text, t_start timestamptz, t_end timestamptz, x float8, y float8, srid int,
  geom_quality text, entity_id bigint, entity_key text, severity smallint, magnitude float8, attrs jsonb,
  wkt text, geom geometry
) ON COMMIT DELETE ROWS
"""
# ``entity_key`` is "<scheme>:<code>" of entity_xref: the importer names the thing as its provider
# does, and the entity is looked up here. A code the registry does not know leaves the event unlinked.
_ENTITY = """
UPDATE _event i SET entity_id = x.entity_id FROM entity_xref x
 WHERE i.entity_id IS NULL AND i.entity_key IS NOT NULL
   AND x.scheme = split_part(i.entity_key, ':', 1) AND x.code = substr(i.entity_key, strpos(i.entity_key, ':') + 1)
"""
# The geometry is made once per staged row: both statements below need it.
_GEOM = """
UPDATE _event i SET geom =
  CASE WHEN i.wkt IS NOT NULL THEN ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromText(i.wkt, 4326)), 3))
       WHEN i.srid = 3912 THEN {d48}
       WHEN i.srid = 3794 THEN ST_Transform(ST_SetSRID(ST_MakePoint(i.x, i.y), 3794), 4326)
       ELSE ST_SetSRID(ST_MakePoint(i.x, i.y), 4326) END
 WHERE i.wkt IS NOT NULL OR (i.x IS NOT NULL AND i.y IS NOT NULL)
"""
_SAME = """
((e.type, e.t_start, e.t_end, e.geom_quality, e.severity, e.magnitude, e.access_class)
  IS NOT DISTINCT FROM (EXCLUDED.type, EXCLUDED.t_start, EXCLUDED.t_end, EXCLUDED.geom_quality, EXCLUDED.severity,
                        EXCLUDED.magnitude, EXCLUDED.access_class)
 AND e.attrs @> EXCLUDED.attrs AND e.geom IS NOT DISTINCT FROM EXCLUDED.geom
 AND coalesce(EXCLUDED.entity_id, e.entity_id) IS NOT DISTINCT FROM e.entity_id)
"""
# In the order of ext_id, so that two writers never wait for each other in a ring. Attributes are
# merged: what another step wrote beside the importer's own keys (``same_as``) stays.
_UPSERT = f"""
INSERT INTO event AS e (type, source_id, ext_id, t_start, t_end, geom, geom_quality, entity_id, severity,
                        magnitude, access_class, attrs, first_seen, last_seen)
SELECT i.type, %(source_id)s, i.ext_id, i.t_start, i.t_end, i.geom, i.geom_quality, i.entity_id, i.severity,
       i.magnitude, %(access_class)s, i.attrs, %(seen)s, %(seen)s
  FROM _event i ORDER BY i.ext_id
ON CONFLICT (source_id, ext_id) DO UPDATE
   SET type = EXCLUDED.type, t_start = EXCLUDED.t_start, t_end = EXCLUDED.t_end, geom = EXCLUDED.geom,
       geom_quality = EXCLUDED.geom_quality, entity_id = coalesce(EXCLUDED.entity_id, e.entity_id),
       severity = EXCLUDED.severity, magnitude = EXCLUDED.magnitude, access_class = EXCLUDED.access_class,
       attrs = e.attrs || EXCLUDED.attrs, last_seen = EXCLUDED.last_seen
 WHERE EXCLUDED.last_seen {{newer}} e.last_seen
   AND (EXCLUDED.last_seen > e.last_seen OR NOT {_SAME})
RETURNING (xmax = 0) AS new
"""
# RETURNING cannot tell a row that only moved its last_seen from one that changed, so that is
# counted before writing; the staged row stands in for EXCLUDED.
_CHANGED = f"""
SELECT count(*) FROM _event i JOIN event e ON e.source_id = %(source_id)s AND e.ext_id = i.ext_id
  CROSS JOIN LATERAL (SELECT i.type, i.t_start, i.t_end, i.geom, i.geom_quality, i.entity_id, i.severity,
                             i.magnitude, %(access_class)s::text AS access_class, i.attrs,
                             %(seen)s::timestamptz AS last_seen) AS excluded
 WHERE excluded.last_seen {{newer}} e.last_seen AND NOT {_SAME}
"""
_TOUCH = """
WITH new AS (
  INSERT INTO event AS e (type, source_id, ext_id, t_start, t_end, geom, geom_quality, entity_id, severity,
                          magnitude, access_class, attrs, first_seen, last_seen)
  SELECT i.type, %(source_id)s, i.ext_id, i.t_start, i.t_end, i.geom, i.geom_quality, i.entity_id, i.severity,
         i.magnitude, %(access_class)s, i.attrs, %(seen)s, %(seen)s
    FROM _event i ORDER BY i.ext_id
  ON CONFLICT (source_id, ext_id) DO UPDATE SET last_seen = EXCLUDED.last_seen
   WHERE EXCLUDED.last_seen > e.last_seen
  RETURNING (xmax = 0) AS new)
SELECT count(*) FILTER (WHERE new), count(*) FILTER (WHERE NOT new) FROM new
"""
_RENAMED = """
DELETE FROM event e USING event n, unnest(%(old)s::text[], %(new)s::text[]) AS r (old, new)
 WHERE e.source_id = %(source_id)s AND e.ext_id = r.old AND n.source_id = %(source_id)s AND n.ext_id = r.new
   AND (e.geom IS NULL OR n.geom IS NULL OR ST_Equals(e.geom, n.geom))
"""
_FIRST_SEEN = """
UPDATE event e SET first_seen = %(seen)s FROM _event i
 WHERE e.source_id = %(source_id)s AND e.ext_id = i.ext_id AND e.first_seen > %(seen)s
"""


_D48_WORDS = "ST_SetSRID(ST_Transform(ST_MakePoint(i.x, i.y), %(d48)s, 4326), 4326)"
_D48_SRID = "ST_Transform(ST_SetSRID(ST_MakePoint(i.x, i.y), 3912), 4326)"
_D48_CHECK = f"""
SELECT max(ST_Distance(({_D48_WORDS})::geography, ({_D48_SRID})::geography))
  FROM (VALUES (437494, 60644), (462000, 101000), (550000, 155000), (590000, 160000)) AS i (x, y)
"""


def _d48(conn: Conn) -> str:
    """The SQL that brings a D48/GK point of the staged row ``i`` to WGS 84: the database's own
    definition of EPSG:3912 where it agrees with the national one to a metre, else the words."""
    row = conn.execute(_D48_CHECK, {"d48": D48}).fetchone()
    return _D48_SRID if row is not None and row[0] is not None and row[0] < 1.0 else _D48_WORDS


def _none(v: Any) -> Any:
    """Missing values of pandas and numpy as None; numbers of numpy as Python's."""
    if v is None or v is pd.NaT or v is pd.NA:
        return None
    if isinstance(v, float):
        return None if math.isnan(v) else v
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if hasattr(v, "item") and not isinstance(v, str | bytes):
        return _none(v.item())
    return v


def _whole(v: Any) -> int | None:
    """A whole number, also where a column with gaps made floats of them."""
    v = _none(v)
    return None if v is None else int(v)


def clean(attrs: dict[str, Any] | None) -> dict[str, Any]:
    """Attributes without the keys that say nothing."""
    out = {}
    for k, v in (attrs or {}).items():
        v = _none(v)
        if v is None or v == "":
            continue
        out[k] = v.isoformat() if isinstance(v, dt.datetime | dt.date) else v
    return out


def _stage(conn: Conn, rows: pd.DataFrame, known: set[str], source: str = "") -> int:
    for col in ("type", "ext_id", "t_start"):
        if col not in rows:
            raise ValueError(f"events without the column {col!r}")
    t = rows.drop_duplicates("ext_id", keep="last")
    unknown = set(t["type"].unique()) - known
    if unknown:
        raise ValueError(f"event types not in event_types.csv: {sorted(unknown)}")
    if t["ext_id"].isna().any() or t["t_start"].isna().any():
        raise ValueError("events without an id or a start")
    cols = {c: (t[c].tolist() if c in t else [None] * len(t)) for c in COLUMNS}
    conn.execute(_STAGE)
    conn.execute("DELETE FROM _event")  # several files may share one transaction

    def records() -> Any:
        for i in range(len(t)):
            x, y = _none(cols["x"][i]), _none(cols["y"][i])
            srid = _none(cols["srid"][i]) or 4326
            if srid not in SRIDS:
                raise ValueError(f"no rule for coordinates in EPSG:{srid}")
            quality = _none(cols["geom_quality"][i]) or (
                "unknown" if (x is None or y is None) and _none(cols["wkt"][i]) is None else "exact"
            )
            if quality not in QUALITIES:
                raise ValueError(f"geom_quality {quality!r}")
            yield (
                cols["type"][i],
                str(cols["ext_id"][i]),
                _none(cols["t_start"][i]),
                _none(cols["t_end"][i]),
                x,
                y,
                int(srid),
                quality,
                _whole(cols["entity_id"][i]),
                _none(cols["entity_key"][i]),
                _whole(cols["severity"][i]),
                _none(cols["magnitude"][i]),
                Jsonb(clean(_none(cols["attrs"][i]))),
                _none(cols["wkt"][i]),
            )

    n = db.copy_rows(conn, "_event", COLUMNS, records())
    if 3912 in set(cols["srid"]):
        conn.execute(_GEOM.format(d48=_d48(conn)), {"d48": D48})
    else:
        conn.execute(_GEOM.format(d48="NULL"))
    if any(k is not None for k in cols["entity_key"]):
        conn.execute(_ENTITY)
    links.stage(conn, source)  # the municipality, the road (D-073)
    conn.execute("ANALYZE _event")
    return n


def upsert(conn: Conn, source: str, parsed: Parsed, seen: dt.datetime, again: bool = False) -> Written:
    """Write the events of one reading. ``seen``: when the provider said so (the time of the poll,
    or of the file). An event already seen at that time or later is left alone, so reading a file
    twice changes nothing, and neither does an old file read late. ``again``: also rewrite events
    last seen at exactly that time (after a change of the importer; polled feeds must then be read
    again in their order). The caller's transaction decides when it is final."""
    out = Written()
    newer = ">=" if again else ">"
    source_id = registry_sources.ensure(conn, source)
    row = conn.execute("SELECT access_class FROM source WHERE source_id = %s", [source_id]).fetchone()
    assert row is not None
    params = {"source_id": source_id, "access_class": row[0], "seen": seen}
    known = {code for (code,) in conn.execute("SELECT code FROM event_type")}
    if not known >= type_codes():
        sync_types(conn)
        known = type_codes()
    with conn.transaction():
        if len(parsed.rows):
            _stage(conn, parsed.rows, known, source)
            if parsed.touch:
                got = conn.execute(_TOUCH, params).fetchone()
                assert got is not None
                out.new, out.seen = int(got[0]), int(got[1])
            else:
                differ = conn.execute(_CHANGED.format(newer=newer), params).fetchone()
                assert differ is not None
                written = conn.execute(_UPSERT.format(newer=newer), params).fetchall()
                out.new = sum(1 for (new,) in written if new)
                out.changed = int(differ[0])
                out.seen = len(written) - out.new - out.changed
                conn.execute(_FIRST_SEEN, params)
            if parsed.whole:
                out.deleted += conn.execute(
                    "DELETE FROM event e WHERE e.source_id = %s AND e.type = ANY(%s) "
                    "AND NOT EXISTS (SELECT FROM _event i WHERE i.ext_id = e.ext_id)",
                    [source_id, sorted(set(parsed.rows["type"]))],
                ).rowcount
        if parsed.renamed:
            old, new = zip(*parsed.renamed, strict=True)
            out.deleted += conn.execute(_RENAMED, {"source_id": source_id, "old": list(old), "new": list(new)}).rowcount
        if parsed.gone:
            out.deleted += conn.execute(
                "DELETE FROM event WHERE source_id = %s AND ext_id = ANY(%s)", [source_id, parsed.gone]
            ).rowcount
    return out


def band(value: Any, edges: tuple[float, ...]) -> int | None:
    """0 below the first edge, 1 from it, ...; None for no value."""
    v = _none(value)
    if v is None:
        return None
    return sum(1 for e in edges if float(v) >= e)


__all__ = ["COLUMNS", "D48", "Parsed", "Written", "band", "clean", "sync_types", "type_codes", "upsert"]
