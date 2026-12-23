"""What could be affected when infrastructure is out of service (docs/DEPENDENCY-MODEL.md §5).

``cascade`` follows the stated links between things; it is no simulation and no forecast. It never says
that something "fails": the failed ones are given, and the effects are

cut_off          a substation has no remaining connection to the rest of its transmission grid
supply_lost      the normal supply of a resource is gone
out_of_service   supply_lost for longer than the known backup lasts
no_road_access   the main road network cannot be reached

Every row carries the confidence of the weakest link it rests on. ``both`` gives the two answers that
are always shown side by side: over declared and derived links, and with the assumed ones.

``follow`` is the mechanics on plain data, without a database.
"""

from __future__ import annotations

import dataclasses
import heapq
from collections import defaultdict
from collections.abc import Collection, Iterable
from datetime import datetime, timedelta
from typing import Any

import psycopg

from soca_fm.store.existing import existing

Conn = psycopg.Connection[Any]
RANK = {"declared": 0, "derived": 1, "assumed": 2}
LABEL = {v: k for k, v in RANK.items()}


@dataclasses.dataclass(frozen=True)
class Link:
    """``dependant`` needs ``needs`` for a resource. Links of one ``group`` are alternatives."""

    dependant: int
    needs: int
    resource: str
    confidence: str
    group: str | None = None
    backup_hours: float | None = None
    backup_confidence: str | None = None
    asset: bool = True  # False: an area, which has no backup to speak of


@dataclasses.dataclass(frozen=True)
class Row:
    entity_id: int
    effect: str
    resource: str
    starts_at: datetime
    ends_at: datetime
    via: tuple[int, ...]  # from a failed entity to this one
    confidence: str
    backup: str  # "none stated" | "unknown" | "<h> h (<confidence>)"


def _parts(nodes: Iterable[int], joins: Iterable[tuple[int, int]]) -> list[set[int]]:
    near: dict[int, set[int]] = {n: set() for n in nodes}
    for a, b in joins:
        if a in near and b in near:
            near[a].add(b)
            near[b].add(a)
    seen: set[int] = set()
    out = []
    for n in sorted(near):
        if n in seen:
            continue
        part, todo = {n}, [n]
        while todo:
            for m in near[todo.pop()] - part:
                part.add(m)
                todo.append(m)
        seen |= part
        out.append(part)
    return out


def cut_off(failed: Collection[int], stations: Collection[int], joins: Collection[tuple[int, int]]) -> dict[int, int]:
    """{station that lost its grid: a failed element beside the part it is left in}. ``joins``: which
    line meets which station or line.

    The grid as known is in pieces even unharmed. A station is compared with its own piece: it is cut off
    when it no longer hangs together with the largest remaining part of that piece. A piece of fewer than
    three stations says nothing about the grid, so its stations are never called cut off."""
    gone, station = set(failed), set(stations)
    nodes = station | {n for j in joins for n in j}
    out: dict[int, int] = {}
    for piece in _parts(nodes, joins):
        if len(piece & station) < 3 or not piece & gone:
            continue
        inside = [j for j in joins if j[0] in piece]
        rest = _parts(piece - gone, inside)
        if not rest:
            continue
        main = max(rest, key=lambda p: (len(p & station), -min(p)))
        for part in rest:
            if part is main or not part & station:
                continue
            beside = {
                b if a in part else a for a, b in inside if (a in part and b in gone) or (b in part and a in gone)
            }
            for s in part & station:
                out[s] = min(beside)
    return out


def follow(
    failed: Collection[int],
    links: Iterable[Link],
    at: datetime,
    duration: timedelta,
    stations: Collection[int] = (),
    joins: Collection[tuple[int, int]] = (),
) -> list[Row]:
    """The effects of ``failed`` being out from ``at`` for ``duration``, in order of time, then entity."""
    end = at + duration
    rows: list[Row] = []
    needed_by: dict[int, list[Link]] = defaultdict(list)
    groups: dict[tuple[Any, ...], set[int]] = defaultdict(set)

    def key(link: Link) -> tuple[Any, ...]:
        own = ("group", link.group) if link.group else ("one", link.needs)
        return (link.dependant, link.resource, *own)

    for link in sorted(links, key=lambda x: (x.dependant, x.needs, x.resource)):
        needed_by[link.needs].append(link)
        groups[key(link)].add(link.needs)
    # (hours after the start, weakness, entity, way): an entity that no longer does its work
    queue: list[tuple[float, int, int, tuple[int, ...]]] = [(0.0, 0, f, (f,)) for f in set(failed)]
    for station, cause in cut_off(failed, stations, joins).items():
        way: tuple[int, ...] = (cause, station)
        rows.append(Row(station, "cut_off", "power", at, end, way, "derived", "none stated"))
        queue.append((0.0, RANK["derived"], station, way))
    heapq.heapify(queue)
    down: dict[int, tuple[int, tuple[int, ...]]] = {}
    lost: set[tuple[int, str]] = set()
    while queue:
        hours, rank, entity, way = heapq.heappop(queue)
        if entity in down:
            continue
        down[entity] = (rank, way)
        for link in needed_by[entity]:
            who, members = link.dependant, groups[key(link)]
            if who in failed or (who, link.resource) in lost or not members <= down.keys():
                continue
            weakest = max(rank, RANK[link.confidence], *(down[m][0] for m in members))
            lost.add((who, link.resource))
            begins = at + timedelta(hours=hours)
            path = (*way, who)
            if link.resource == "road":
                rows.append(Row(who, "no_road_access", "road", begins, end, path, LABEL[weakest], "none stated"))
                continue
            known = link.backup_hours
            if known is None:
                backup = "unknown" if link.asset else "none stated"
            else:
                backup = f"{known:g} h ({link.backup_confidence or 'assumed'})"
            rows.append(Row(who, "supply_lost", link.resource, begins, end, path, LABEL[weakest], backup))
            if known is not None and begins + timedelta(hours=known) < end:
                weakest = max(weakest, RANK[link.backup_confidence or "assumed"])
                rows.append(Row(who, "out_of_service", link.resource, begins + timedelta(hours=known), end, path,
                                LABEL[weakest], backup))  # fmt: skip
                heapq.heappush(queue, (hours + known, weakest, who, path))
    return sorted(rows, key=lambda r: (r.starts_at, r.entity_id, r.effect, r.resource))


_LINKS = f"""
SELECT CASE WHEN r.type = 'supplies' THEN r.dst_id ELSE r.src_id END, CASE WHEN r.type = 'supplies' THEN r.src_id ELSE r.dst_id END,
       r.attrs->>'resource', r.attrs->>'confidence', r.attrs->>'alt_group', (r.attrs->>'backup_hours')::float,
       r.attrs->>'backup_confidence', r.type = 'depends_on'
  FROM relation r WHERE r.type IN ('supplies', 'depends_on') AND r.attrs->>'confidence' = ANY(%s) AND r.attrs ? 'resource'
   AND (SELECT bool_and({existing("e")}) FROM entity e WHERE e.entity_id IN (r.src_id, r.dst_id))
"""


def cascade(conn: Conn, failed: Collection[int], at: datetime, duration: timedelta, include_assumed: bool) -> list[Row]:
    """The effects over the links in the database. The caller answers for who may see them: the links
    are ``internal``."""
    if duration <= timedelta(0):
        raise ValueError("the duration must be longer than nothing")
    known = {r[0] for r in conn.execute("SELECT entity_id FROM entity WHERE entity_id = ANY(%s)", [list(failed)])}
    if missing := set(failed) - known:
        raise ValueError(f"no entity {min(missing)}")
    labels = ["declared", "derived", *(["assumed"] if include_assumed else [])]
    links = [Link(*r) for r in conn.execute(_LINKS, [labels])]
    stations = [
        r[0] for r in conn.execute("SELECT entity_id FROM entity WHERE type = 'substation' AND attrs ? 'register'")
    ]
    joins = conn.execute("SELECT src_id, dst_id FROM relation WHERE type = 'connects'").fetchall()
    return follow(set(failed), links, at, duration, stations, [(a, b) for a, b in joins])


def people(conn: Conn, failed: Collection[int], rows: Collection[Row]) -> dict[str, dict[str, int]]:
    """Residents of the areas that could lose a supply or their road, each person once.

    Electricity is a range (§4.1): ``low`` where every substation that might feed the place is out,
    ``high`` where at least one is, ``drawn`` where the nearest is. Residents are an estimate from
    the census grid."""
    out: dict[str, dict[str, int]] = {}
    stations = sorted(set(failed) | {r.entity_id for r in rows if r.effect in ("cut_off", "out_of_service")})
    if any(r.resource == "power" and r.effect == "supply_lost" and r.confidence == "assumed" for r in rows):
        got = conn.execute(
            "SELECT coalesce(sum(people) FILTER (WHERE candidates <@ %(s)s::bigint[]), 0), "
            "coalesce(sum(people) FILTER (WHERE nearest_id = ANY(%(s)s)), 0), coalesce(sum(people), 0) "
            "FROM supply_cell WHERE candidates && %(s)s::bigint[]", {"s": stations}).fetchone()  # fmt: skip
        assert got is not None
        out["power"] = dict(zip(("low", "drawn", "high"), (round(x) for x in got), strict=True))
    # a road behind another closed one adds nobody
    got = conn.execute("""
        WITH RECURSIVE closed AS (
          SELECT entity_id, parent_id, people FROM road_access WHERE entity_id = ANY(%(f)s) OR structures && %(f)s::bigint[]
        ), up AS (
          SELECT entity_id, parent_id FROM closed
           UNION SELECT u.entity_id, a.parent_id FROM up u JOIN road_access a ON a.entity_id = u.parent_id
        )
        SELECT count(*), coalesce(sum(people), 0) FROM closed c
         WHERE NOT EXISTS (SELECT 1 FROM up JOIN closed o ON o.entity_id = up.parent_id WHERE up.entity_id = c.entity_id)
    """, {"f": list(failed)}).fetchone()  # fmt: skip
    assert got is not None
    if got[0]:
        out["road"] = {"drawn": round(got[1])}
    return out


def unclear(conn: Conn, failed: Collection[int]) -> list[int]:
    """Those of ``failed`` that are lines without a name at more than two stations. The cadastre does
    not say where one such line ends and the next begins, so they are many lines in one entity, and what
    the loss of one of them does cannot be told."""
    got = conn.execute("""
        SELECT e.entity_id FROM entity e WHERE e.entity_id = ANY(%s) AND e.type = 'power_line' AND e.attrs->'register' ? 'unnamed'
           AND (SELECT count(*) FROM relation r JOIN entity s ON s.entity_id = r.dst_id AND s.type = 'substation'
                 WHERE r.src_id = e.entity_id AND r.type = 'connects') > 2 ORDER BY 1
    """, [list(failed)])  # fmt: skip
    return [r[0] for r in got]


def both(conn: Conn, failed: Collection[int], at: datetime, duration: timedelta) -> dict[str, Any]:
    """The two answers of §5.3: over what is known, and with the assumed links as well. ``not_followed``
    are the failed lines of which nothing can be said (``unclear``)."""
    lumps = unclear(conn, failed)
    failed = set(failed) - set(lumps)
    firm = cascade(conn, failed, at, duration, include_assumed=False)
    full = cascade(conn, failed, at, duration, include_assumed=True)
    return {
        "known": {"rows": firm, "people": people(conn, failed, firm)},
        "with_assumed": {"rows": full, "people": people(conn, failed, full)},
        "not_followed": lumps,
    }
