"""Events counted per day, for the country and for every municipality, as series (plan 12 step 16).

    events:<type>:SI:per_day              the country
    events:<type>:obcina:<number>:per_day a municipality, by its official number

The series belong to the source of the events, so its access class and licence hold for them too; ``kind`` is
``derived``. A value is stamped with its local calendar day at 00:00 UTC, as every daily value here (D-004).

- A day without events is **0** where the source covers the day, and has **no value** where it does not:
  before ``first``, after the last day known, and in the ``gaps`` (the police never published November and
  December 2025; the gaps are also written to ``source.meta.gaps``).
- An event counts on the local day it began. Roadworks count on every day they were active, as far as they were
  seen: the planned end is not believed.
- The country holds the events without a municipality as well, except for lightning, whose record reaches
  beyond the border.
- Municipalities get the types that are frequent enough for a daily count to say something.

``run`` works everything out anew and writes only what differs, so late and corrected files need no care.
Counts need events that are linked to their municipality (``events link``) and municipalities with their number.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from typing import Any

import numpy as np
import psycopg
import pyarrow as pa
from numpy.typing import NDArray

from soca_fm import admins_only
from soca_fm.registry import sources
from soca_fm.store import loader

log = logging.getLogger(__name__)
TZ = "Europe/Ljubljana"
Conn = psycopg.Connection[Any]
D = dt.date
Days = NDArray[np.datetime64]


@dataclass(frozen=True)
class Count:
    code: str  # the event type the series is named after
    source: str
    quantity: str
    unit: str
    first: D  # the first day the source covers in full
    places: bool = True  # also per municipality
    children: bool = False  # the types below this one are counted, not the type itself
    active: bool = False  # every day the event was active, not the day it began
    to_last: bool = False  # published late: covered up to the newest event, not up to yesterday
    inland: bool = False  # the country is the sum of its municipalities


def _sos(code: str, **kw: Any) -> Count:
    return Count(code, "sos112", "emergency_incidents", "{incidents}/d", D(2005, 1, 1), **kw)


COUNTS = (
    Count("traffic_accident", "police_accidents", "road_accidents", "{accidents}/d", D(2009, 1, 1), to_last=True),
    _sos("intervention", children=True),
    *(_sos(f"intervention_{t}") for t in ("natural", "rescue", "transport", "fire", "hazmat", "assistance")),
    *(_sos(f"intervention_{t}", places=False)
      for t in ("medical", "nuclear_other", "ordnance_supply", "false_alarm", "other")),
    Count("lightning", "lightning", "lightning_flashes", "{flashes}/d", D(2024, 7, 7), inland=True),
    Count("road_event", "nap", "active_traffic_events", "{count}", D(2026, 12, 19), children=True),
    Count("roadworks", "nap", "active_traffic_events", "{count}", D(2026, 12, 19), active=True),
)  # fmt: skip
# source -> [(first day, last day, why)]
GAPS: dict[str, list[tuple[D, D, str]]] = {
    "police_accidents": [(D(2025, 11, 1), D(2025, 12, 31), "not in the published file (D-024)")]
}

_BEGAN = f"""
SELECT coalesce(m.entity_id, 0), (e.t_start AT TIME ZONE '{TZ}')::date, count(*)
  FROM event e LEFT JOIN entity m ON m.entity_id = e.entity_id AND m.type = 'municipality'
 WHERE e.source_id = %(source)s AND e.type = ANY(%(types)s) GROUP BY 1, 2
"""
_ACTIVE = f"""
SELECT coalesce(m.entity_id, 0), d::date, count(*)
  FROM event e LEFT JOIN entity m ON m.entity_id = e.entity_id AND m.type = 'municipality'
 CROSS JOIN LATERAL generate_series(
       greatest(date_trunc('day', e.t_start AT TIME ZONE '{TZ}'), %(first)s::timestamp),
       least(coalesce(e.t_end, e.last_seen), e.last_seen) AT TIME ZONE '{TZ}', interval '1 day') d
 WHERE e.source_id = %(source)s AND e.type = ANY(%(types)s) GROUP BY 1, 2
"""
_SERIES = """
INSERT INTO series AS s (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label,
                         time_source, kind, access_class, meta)
VALUES (%(key)s, %(source)s, %(entity)s, (SELECT quantity_id FROM quantity WHERE code = %(quantity)s), %(variable)s,
        %(unit)s, 'count', interval '1 day', 'local_day', 'feed', 'derived', %(access)s, %(meta)s::jsonb)
ON CONFLICT (key) DO UPDATE SET (entity_id, quantity_id, unit, access_class, meta) =
   (EXCLUDED.entity_id, EXCLUDED.quantity_id, EXCLUDED.unit, EXCLUDED.access_class, EXCLUDED.meta)
 WHERE (s.entity_id, s.quantity_id, s.unit, s.access_class, s.meta) IS DISTINCT FROM
   (EXCLUDED.entity_id, EXCLUDED.quantity_id, EXCLUDED.unit, EXCLUDED.access_class, EXCLUDED.meta)
"""


def covered(first: D, last: D, gaps: list[tuple[D, D, str]]) -> Days:
    """The days from ``first`` to ``last`` that lie in no gap."""
    days = np.arange(np.datetime64(first), np.datetime64(last + dt.timedelta(days=1)))
    keep = np.ones(len(days), bool)
    for a, b, _why in gaps:
        keep &= (days < np.datetime64(a)) | (days > np.datetime64(b))
    return days[keep]


def _note_gaps(conn: Conn) -> None:
    for source, gaps in GAPS.items():
        noted = [{"from": a.isoformat(), "to": b.isoformat(), "why": why} for a, b, why in gaps]
        conn.execute(
            "UPDATE source SET meta = meta || jsonb_build_object('gaps', %s::jsonb) "
            "WHERE name = %s AND meta->'gaps' IS DISTINCT FROM %s::jsonb",
            [json.dumps(noted), source, json.dumps(noted)],
        )


def _count(conn: Conn, c: Count, source: int, places: dict[int, str], country: int, today: D) -> dict[str, int]:
    types = [c.code]
    if c.children:
        types = [t for (t,) in conn.execute("SELECT code FROM event_type WHERE parent = %s", [c.code])]
    query = _ACTIVE if c.active else _BEGAN
    rows = conn.execute(query, {"source": source, "types": types, "first": c.first}).fetchall()
    if not rows:
        return {}
    last = min(max(r[1] for r in rows), today) if c.to_last else today - dt.timedelta(days=1)
    days = covered(c.first, last, GAPS.get(c.source, []))
    if not len(days):
        return {}
    ids = [country, *(places if c.places else ())]
    at = {e: i for i, e in enumerate(ids)}
    column = {d: i for i, d in enumerate(days.tolist())}
    want = np.zeros((len(ids), len(days)))
    for place, day, n in rows:
        j = column.get(day)
        if j is None:
            continue
        if place or not c.inland:
            want[0, j] += n
        if place in at:
            want[at[place], j] += n
    keys = [f"events:{c.code}:SI:per_day", *(f"events:{c.code}:obcina:{places[e]}:per_day" for e in ids[1:])]
    meta = json.dumps({"derived_from": "event", "event_type": c.code, "counts": "active" if c.active else "start"})
    access = sources.access_class(c.source)
    with conn.cursor() as cur:
        cur.executemany(
            _SERIES,
            [{"key": k, "source": source, "entity": e, "quantity": c.quantity, "variable": c.code, "unit": c.unit,
              "access": access, "meta": meta} for k, e in zip(keys, ids, strict=True)],
        )  # fmt: skip
    series = {k: i for k, i in conn.execute("SELECT key, series_id FROM series WHERE key = ANY(%s)", [keys])}
    sid = np.array([series[k] for k in keys], np.int32)
    row = {int(s): i for i, s in enumerate(sid)}
    have = np.full(want.shape, np.nan)
    for s, day, value in conn.execute(
        "SELECT series_id, (ts AT TIME ZONE 'UTC')::date, value FROM obs WHERE series_id = ANY(%s)", [sid.tolist()]
    ):
        j = column.get(day)
        if j is not None and value is not None:
            have[row[s], j] = value
    i, j = np.nonzero(want != have)  # a day without a value is NaN, which equals nothing
    if len(i):
        ts = days[j].astype("datetime64[us]")
        t = pa.table({"series_id": sid[i], "ts": pa.array(ts, pa.timestamp("us", tz="UTC")), "value": want[i, j],
                      "flag": np.zeros(len(i), np.int16)})  # fmt: skip
        loader._store_obs(conn, t, overwrite=True)
    return {"series": len(keys), "days": len(days), "events": int(want[0].sum()), "written": len(i)}


def run(conn: Conn, today: D | None = None) -> dict[str, dict[str, int]]:
    """Every count up to yesterday. Each type is a transaction of its own: the loader never waits for all."""
    if today is None:
        row = conn.execute(f"SELECT (now() AT TIME ZONE '{TZ}')::date").fetchone()
        assert row is not None
        today = row[0]
    ids = dict(conn.execute("SELECT name, source_id FROM source").fetchall())
    places = {int(e): str(code) for e, code in conn.execute(
        "SELECT entity_id, code FROM entity_xref WHERE scheme = 'gurs_obcina' ORDER BY entity_id")}  # fmt: skip
    country = conn.execute("SELECT entity_id FROM entity_xref WHERE scheme = 'iso3166' AND code = 'SI'").fetchone()
    if country is None or not places:
        raise ValueError("no country or no municipalities: run the registry and `soca_fm.infra units` first")
    out = {}
    with conn.transaction():
        _note_gaps(conn)
    for c in COUNTS:
        if c.source not in ids or c.source in admins_only.NAMES:
            continue
        with conn.transaction():
            done = _count(conn, c, ids[c.source], places, int(country[0]), today)
        if done:
            out[c.code] = done
            log.info("%s: %s", c.code, done)
    return out
