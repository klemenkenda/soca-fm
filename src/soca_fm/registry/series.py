"""Series: one row per key, tied to its source, quantity and entity.

    records(raw, source)            the records of raw/<source>/series.jsonl
    sync(conn, source, normals)     upsert on ``key``; a row with meta.locked = true is left alone
    ensure(conn, source, keys)      register keys met in data that no metadata describes (plan 06)

Keys are never renamed and series are never deleted: a record that disappears from the metadata
keeps its row. What the loader keeps (first_ts, last_ts, n_obs) is never touched here.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import semantics
from soca_fm.store import db

from . import entities, normalise, sources
from .normalise import NormalRecord

log = logging.getLogger(__name__)

COLUMNS = (
    "key",
    "scheme",
    "code",
    "quantity",
    "variable",
    "unit",
    "statistic",
    "period",
    "time_label",
    "time_source",
    "kind",
    "official",
    "backend",
    "needs_review",
    "meta",
)
_STAGE = """
CREATE TEMP TABLE _series (
  key text PRIMARY KEY, scheme text, code text, quantity text, variable text, unit text, statistic text,
  period interval, time_label text, time_source text, kind text, official boolean, backend text,
  needs_review boolean, meta jsonb
) ON COMMIT DROP
"""
_FIELDS = (
    "source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, time_source, "
    "kind, official, access_class, backend, needs_review, meta"
)
# ELES names no place in its metadata. Where a power line is known to carry the flow (``infra.utilities``
# gives it the code ``eles_line:<slug>``), the series belongs to that line and not to the country.
# The same for the production of one plant that a national source publishes: it belongs to the plant
# (known by the code ``plants_live`` gave it), or the page of "Slovenia" shows it as the country's.
PLANT_OF = {"eles:si:production_nuclear_nek": "nek", "eles_slovenija:production_nuclear": "nek"}
# ENTSO-E's series of one unit belong to its plant, found by the unit's EIC code (``infra.eic``, D-175), and so do the
# emissions of ``tes_emissions`` (D-241). A code without a plant leaves the series with the country.
_SELECT = """
SELECT s.key, %(source_id)s, coalesce(line.entity_id, plant.entity_id, unit.entity_id, x.entity_id), q.quantity_id, s.variable, s.unit, s.statistic, s.period, s.time_label,
       s.time_source, s.kind, s.official, %(access)s, s.backend, s.needs_review, s.meta
  FROM _series s
  LEFT JOIN entity_xref x ON x.scheme = s.scheme AND x.code = s.code
  LEFT JOIN entity_xref line ON line.scheme = 'eles_line'
       AND line.code = CASE WHEN starts_with(s.key, 'eles:line_flow:') THEN substr(s.key, 16) END
  LEFT JOIN entity_xref plant ON plant.scheme = 'plants_live' AND plant.code = (%(plants)s::jsonb ->> s.key)
  LEFT JOIN entity_xref unit ON unit.scheme = 'eic'
       AND unit.code = substring(s.key FROM '^(?:entsoe:si:(?:gen_units|outage_generation)|tes_emissions):([^:]+)')
  LEFT JOIN quantity q ON q.code = s.quantity
"""
_UPSERT = (
    f"INSERT INTO series AS t (key, {_FIELDS}) {_SELECT} "
    "ON CONFLICT (key) DO UPDATE SET ("
    + _FIELDS
    + ") = ("
    + ", ".join(f"EXCLUDED.{c.strip()}" for c in _FIELDS.split(","))
    + ") WHERE NOT coalesce((t.meta->>'locked')::boolean, false) AND ("
    + ", ".join(f"t.{c.strip()}" for c in _FIELDS.split(","))
    + ") IS DISTINCT FROM ("
    + ", ".join(f"EXCLUDED.{c.strip()}" for c in _FIELDS.split(","))
    + ")"
)
_INSERT_ONLY = f"INSERT INTO series (key, {_FIELDS}) {_SELECT} ON CONFLICT (key) DO NOTHING"


def records(raw: Path, source: str) -> Iterator[dict[str, Any]]:
    """The records of one source's metadata file. A line that is not JSON (a file caught while it
    is being rewritten) is skipped: nothing is ever removed because a record is missing."""
    path = Path(raw) / source / "series.jsonl"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    bad = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            m = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(m, dict) and m.get("series_id"):
            yield m
    if bad:
        log.warning("[%s] %d lines of series.jsonl are not JSON and were skipped", source, bad)


def normalised(source: str, recs: Iterable[dict[str, Any]], table: Any = None) -> list[NormalRecord]:
    """Normalise a source's records; the last record of a key wins, as in the file."""
    table = table or semantics.rows()
    out: dict[str, NormalRecord] = {}
    for m in recs:
        out[str(m["series_id"])] = normalise.normalise(source, m, table)
    _same_as(out)
    return list(out.values())


def _same_as(by_key: dict[str, NormalRecord]) -> None:
    """Old and new name of one variable at one station: the old key points at the new one."""
    for key, n in by_key.items():
        new = n.meta.pop("same_as_variable", None)
        if new:
            twin = key.replace(f":{n.variable}:", f":{new}:")
            if twin != key and twin in by_key:
                n.meta["same_as"] = twin


def _rows(normals: Iterable[NormalRecord]) -> Iterator[tuple[Any, ...]]:
    for n in normals:
        yield (
            n.key,
            n.place.scheme if n.place else None,
            n.place.code if n.place else None,
            n.quantity_code,
            n.variable,
            n.unit,
            n.statistic,
            n.period,
            n.time_label,
            n.time_source,
            n.kind,
            n.official,
            n.backend,
            n.needs_review,
            json.dumps(n.meta, ensure_ascii=False, sort_keys=True).replace("\\u0000", ""),
        )


def _write(conn: psycopg.Connection[Any], source: str, normals: list[NormalRecord], statement: str) -> int:
    source_id = sources.ensure(conn, source)
    conn.execute(_STAGE)
    db.copy_rows(conn, "_series", COLUMNS, _rows(normals))
    n = conn.execute(
        statement, {"source_id": source_id, "access": sources.access_class(source), "plants": json.dumps(PLANT_OF)}
    ).rowcount
    conn.execute("DROP TABLE _series")
    return n


def sync(conn: psycopg.Connection[Any], source: str, normals: list[NormalRecord]) -> int:
    """Upsert the series of one source. Returns the number of rows written or changed.

    The entities of ``normals`` must exist already (``entities.apply``)."""
    return _write(conn, source, normals, _UPSERT)


def ensure(conn: psycopg.Connection[Any], source: str, keys: Iterable[str]) -> int:
    """Register keys that the loader met in data and no metadata describes.

    Each gets what its key tells (a per-source pattern table in ``normalise``), its entity when the
    key names one, and ``needs_review``. Keys that exist are left alone. Returns the number added."""
    keys = sorted(set(keys))
    if not keys:
        return 0
    known = {k for (k,) in conn.execute("SELECT key FROM series WHERE key = ANY(%s)", [keys])}
    table = semantics.rows()
    normals = [normalise.from_key(source, k, table) for k in keys if k not in known]
    if not normals:
        return 0
    entities.apply(conn, entities.clusters(n.place for n in normals if n.place))
    return _write(conn, source, normals, _INSERT_ONLY)
