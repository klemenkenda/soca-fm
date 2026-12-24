"""Places that a register no longer has: kept with an end date, not shown as existing (D-194).

An entity is never deleted because a later file of its register lacks it: events, alerts, scenario results and
links may point to it. It gets ``valid_to``, the date of the first file without it, and ``valid_to IS NULL`` is what
"exists" means. That condition is written here and nowhere else:

    "SELECT ... FROM entity e WHERE " + existing("e") + " AND " + access.clause("e.access_class")

Every query that lists, counts, draws or searches places takes it. One that asks for a place by its id does not:
its page stays, with the end date. ``tests/test_existing.py`` reads the queries of the whole package for one that
forgot it.

The importers call ``settle`` with what their file has and lacks; fuel stations have a rule of their own (``registry.fuel``).
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections import Counter
from collections.abc import Collection, Iterable
from typing import Any

import psycopg

Conn = psycopg.Connection[Any]

# the types whose importers end entities; all others exist for good
ENDING = frozenset(
    {
        "airfield",
        "care_home",
        "fire_station",
        "fuel_station",
        "health_centre",
        "hospital",
        "pharmacy",
        "police_station",
        "power_plant",
        "small_power_plant",
    }
)
LIVE = dt.timedelta(days=60)  # a place with a measured value younger than this exists, whatever the register says
LOST = 0.1  # a file that lacks more than this share of the places held, of all or of one kind, is not believed
FEW = 5  # but so many may always go
_ALIAS = re.compile(r"[a-z_][a-z0-9_]*")


def existing(alias: str = "e") -> str:
    """The SQL condition that the entity ``alias`` still exists, to be joined with AND into a WHERE or ON."""
    if not _ALIAS.fullmatch(alias):
        raise ValueError(f"not an alias: {alias!r}")
    return f"{alias}.valid_to IS NULL"


def day_of(file: str) -> dt.date:
    """The date in the name of a register's file, ``<layer>_<yyyymmdd>.<ending>``."""
    m = re.search(r"_(\d{8})\.", file)
    if not m:
        raise ValueError(f"no date in the name of the file: {file}")
    return dt.datetime.strptime(m[1], "%Y%m%d").date()


def refuse_partial(file: str, places: Iterable[tuple[str, bool]]) -> None:
    """Refuse a file that lacks too much, before anything is written. ``places``: (type, is it missing) of each
    that exists now. By kind too: a tenth of the health register is more than all its hospitals."""
    held: Counter[str] = Counter()
    lost: Counter[str] = Counter()
    for etype, missing in places:
        held.update(("", etype))
        lost.update(("", etype) if missing else ())
    for etype in sorted(lost):  # "" is all of them together
        if lost[etype] > max(FEW, LOST * held[etype]):
            of = f"places held of the type {etype}" if etype else "places held"
            raise ValueError(f"{file} lacks {lost[etype]} of the {held[etype]} {of}: not imported")


_LIVE = """
SELECT DISTINCT s.entity_id FROM series s LEFT JOIN series_latest l USING (series_id)
 WHERE s.entity_id = ANY(%s) AND greatest(s.last_ts, l.ts) > now() - %s
"""
_BACK = """
UPDATE entity SET valid_to = NULL, attrs = attrs - 'missing_since'
 WHERE entity_id = ANY(%s) AND (valid_to IS NOT NULL OR attrs ? 'missing_since')
RETURNING name, type, entity_id
"""
# the first file without it is remembered; a second, later one ends it, from the date of the first
_MISSED = """
UPDATE entity SET attrs = attrs || jsonb_build_object('missing_since', %s::text)
 WHERE entity_id = ANY(%s) AND valid_to IS NULL AND NOT attrs ? 'missing_since'
RETURNING name, type, entity_id
"""
_END = """
UPDATE entity SET valid_to = coalesce((attrs->>'missing_since')::date, %(day)s), attrs = attrs - 'missing_since'
 WHERE entity_id = ANY(%(ids)s) AND valid_to IS NULL
   AND (NOT %(twice)s OR (attrs->>'missing_since')::date < %(day)s)
RETURNING name, type, entity_id
"""


def _log(log: logging.Logger, what: str, rows: list[tuple[Any, ...]]) -> int:
    for name, etype, number in sorted(rows, key=lambda r: (r[1], r[0], r[2])):
        log.info("%s: %s (%s, %d)", what, name, etype, number)
    return len(rows)


def settle(
    conn: Conn,
    log: logging.Logger,
    day: dt.date,
    held: Collection[int],
    lost: Collection[int],
    *,
    doubles: Collection[int] = (),
    twice: bool = False,
) -> dict[str, int]:
    """End what the file of ``day`` lacks (``lost``), bring back what it has again (``held``). Each is logged by name.

    ``twice``: only what two files in a row lack is ended. ``doubles``: what the file has, but another entity stands
    for it: ended at once. A place with new measurements is left, or brought back, and named in the log."""
    alike = set(doubles)
    lacking = (set(lost) | alike) - set(held)
    live = {int(i) for (i,) in conn.execute(_LIVE, [sorted(lacking), LIVE])}
    if live:
        rows = conn.execute(
            "SELECT name, type, entity_id FROM entity WHERE entity_id = ANY(%s)", [sorted(live)]
        ).fetchall()
        _log(log, "not in the register, but its measurements go on, so it stays", rows)
    back = conn.execute(_BACK, [sorted(set(held) | live)]).fetchall()
    gone = lacking - live
    ended = conn.execute(_END, {"day": day, "ids": sorted(gone & alike), "twice": False}).fetchall()
    ended += conn.execute(_END, {"day": day, "ids": sorted(gone - alike), "twice": twice}).fetchall()
    missed = conn.execute(_MISSED, [day.isoformat(), sorted(gone - alike)]).fetchall() if twice else []
    return {
        "ended": _log(log, "no longer in the register, ended", ended),
        "missed": _log(log, "missing for the first time, ended if the next file lacks it too", missed),
        "back": _log(log, "exists again", back),
        "live": len(live),
    }
