"""Fuel stations that the provider's list no longer has get an end date (D-194).

A station has ended when none of the last ``LISTS`` lists has it and as many days with prices went by since its own
last price. Both are counted by what really came, so days without a download end nothing. Its end is the day of its
last price; when a list has it again, the end is taken away. One that is closed for a time stays on the list, without
prices, and does not end.

The rule of ``store.existing`` that a place with a value of the last 60 days has not ended is not taken here: the
prices come from the same list, so it would only delay the end.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import logging
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store.existing import FEW, LOST

log = logging.getLogger("soca_fm.registry")
LISTS = 14
SOURCE = SCHEME = "goriva"
DAYS = "goriva:si:n_stations:95"  # one value for each day with prices

_HELD = """
SELECT e.entity_id, e.name, e.valid_to, array_agg(DISTINCT x.code),
       (SELECT max(s.last_ts) FROM series s JOIN source o USING (source_id)
         WHERE s.entity_id = e.entity_id AND o.name = %(source)s)
  FROM entity e JOIN entity_xref x USING (entity_id)
 WHERE e.type = 'fuel_station' AND x.scheme = %(scheme)s GROUP BY 1, 2, 3 ORDER BY 2, 1
"""
_SINCE = "SELECT o.ts FROM obs o JOIN series s USING (series_id) WHERE s.key = %s ORDER BY o.ts DESC LIMIT %s"


class Refused(Exception):
    """The newest list lacks too many stations to be believed; nothing was written."""


def lists(raw: Path, n: int = LISTS) -> list[set[str]]:
    """The stations on the newest list of each of the last ``n`` days that have one, the newest first."""
    out: list[set[str]] = []
    for day in sorted((raw / SOURCE / "files" / "snapshot").glob("[0-9]" * 8), reverse=True):
        files = sorted(day.glob("search_*.json.gz"))
        if files and len(out) < n:
            out.append({str(s["pk"]) for s in json.loads(gzip.decompress(files[-1].read_bytes()))["results"]})
    return out


def settle(conn: psycopg.Connection[Any], raw: Path, dry: bool = False) -> dict[str, int]:
    """End the stations that are gone and bring back those on the newest list. Each is logged by name.
    ``dry``: only the log."""
    seen = lists(raw)
    if not seen:
        return {"ended": 0, "back": 0}
    before: set[str] = set().union(*seen[1:])
    if len(lost := before - seen[0]) > max(FEW, LOST * len(before)):
        raise Refused(f"the newest list of fuel stations lacks {len(lost)} of {len(before)}: no station is ended")
    listed = before | seen[0]
    days = [ts for (ts,) in conn.execute(_SINCE, [DAYS, LISTS])]
    gone: list[tuple[dt.date, str, int]] = []
    back: list[tuple[str, int]] = []
    for number, name, ended, codes, last in conn.execute(_HELD, {"source": SOURCE, "scheme": SCHEME}).fetchall():
        if ended and seen[0] & set(codes):
            back.append((name, number))
        elif not ended and last and not listed & set(codes) and len(days) == LISTS and last < days[-1]:
            gone.append((last.date(), name, number))
    would = "would be " if dry else ""
    for day, name, number in sorted(gone):
        log.info("fuel station no longer on the list, %sended with %s: %s (%d)", would, day, name, number)
    for name, number in back:
        log.info("fuel station on the list again, %staken as existing: %s (%d)", would, name, number)
    if not dry:
        for day, _, number in gone:
            conn.execute("UPDATE entity SET valid_to = %s WHERE entity_id = %s", [day, number])
        conn.execute("UPDATE entity SET valid_to = NULL WHERE entity_id = ANY(%s)", [[n for _, n in back]])
    return {"ended": len(gone), "back": len(back)}
