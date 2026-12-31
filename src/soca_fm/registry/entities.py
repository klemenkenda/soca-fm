"""Entities: one row per physical thing, however many providers name it.

Two steps, kept apart so the rules can be read and tested without a database:

``clusters(places, overrides)``   which provider codes are the same thing (pure)
``apply(conn, clusters)``         find or create the entities and their cross-references

The merging rules are those of the old sensor map (``dashboard/sensors.py``) with what plan 05
adds; each automatic merge is written to ``attrs.merged_from`` and can be undone by a row in
``overrides.csv``:

1. The same code in the same scheme is the same thing (ARSO's river gauge in the archive, the live
   feed and the 2020 crawl all use scheme ``arso_hydro``).
2. A station of ARSO's live weather feed is the nearest station of the weather archive within 500 m.
3. An EEA air-quality station is the nearest ARSO air-quality station within 300 m, or within
   500 m when the two also have the same name (the EEA's coordinates of some stations are coarse).
4. Two monitoring stations of the same kind with the same normalised name within 500 m are one
   station (successive instruments at one site). Only between exact positions: a position that is
   the centre of a settlement says nothing about distance.
5. Road-weather stations are never merged: DARS and DRSI number and place theirs independently.
6. Rules 2 to 4 hold only among places of one class: one that its provider's terms close (``Place.access_class``)
   stays beside the public station at the same spot. Merged, it would close that one, or be shown with it.
7. A source that is not public never changes what a public place shows (D-214): its name, position, height and
   attributes are those of the public sources, in whatever order the sources come. What only a closed source knows
   of such a place is not taken; its series stand there with their own class. A place that everybody sees and that only
   closed sources describe follows them as before, but only in a sync with all sources on the table.

A thing its provider gives no name, only a code, is called after the settlement it stands in; the code
stays in ``entity_xref`` and ``attrs.origin``. When a thing gets another name, the titles of its alerts
follow, as they begin with it.

**Who may see a new place** (D-195). What the place itself says goes first (``Place.access_class``). Else it is
``public`` when a public source has series there or its type is one of ``COMMON``, and has the class of its sources
when none of them is public; a source the code does not know counts as ``restricted``. A place that exists keeps its
class, unless a public source comes to it, the place says another, or only internal sources have it. The last is for
a sync with all sources to say, not for the loader, which sees one at a time; and the database must agree: a source
whose file is missing or cannot be read is not on the table, but its series are still there. Nor does it hold for a
place that a register describes.

Entities are never deleted. When a later run merges two that already exist, the series and codes
move to one of them and the other stays, with ``attrs.merged_into``.
"""

from __future__ import annotations

import csv
import json
import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store import db

from . import sources
from .normalise import Place, norm_name

log = logging.getLogger(__name__)

TYPES = Path(__file__).with_name("entity_types.csv")
OVERRIDES = Path(__file__).with_name("overrides.csv")

# (from scheme, into scheme, within metres, names must match)
NEAREST = (
    ("arso_live_meteo", "arso_meteo", 500.0, False),
    ("eea_station", "arso_aq", 300.0, False),
    ("eea_station", "arso_aq", 500.0, True),
)
SAME_NAME_M = 500.0
# names and outlines that everybody knows, whoever reports about them
COMMON = frozenset({"admin_unit", "bidding_zone", "country", "municipality", "settlement", "statistical_region"})
_OPEN = ("public", "restricted", "internal")
SAME_NAME_KINDS = frozenset({"meteo", "hydro", "groundwater", "air_quality", "sea"})
# Which code names the entity when several are one thing: the archive before the live feed,
# the national network before the European copy.
PRIORITY = ("arso_hydro", "arso_meteo", "arso_aq", "nib_buoy", "arso_live_meteo", "eea_station")
_QUALITY = {"exact": 0, "approximate": 1, "settlement": 2, "unknown": 3}
# set by hand, by an earlier merge or by an importer of a register (soca_fm.infra; ``power`` is of ``infra.plants``):
# a sync leaves them. ``missing_since`` is of ``store.existing``: without it a place would never end
KEPT_ATTRS = ("locked", "note", "merged_into", "missing_since", "register", "power")


def distance_m(a: Place, b: Place) -> float:
    """Metres between two places (flat earth: good to a metre at these distances)."""
    assert a.lat is not None and a.lon is not None and b.lat is not None and b.lon is not None
    dy = (a.lat - b.lat) * 111_320.0
    dx = (a.lon - b.lon) * 111_320.0 * math.cos(math.radians((a.lat + b.lat) / 2))
    return math.hypot(dx, dy)


@dataclass(frozen=True)
class Override:
    scheme: str
    code: str
    action: str  # split | merge
    target: tuple[str, str] | None  # for merge: (scheme, code)
    note: str = ""


def overrides(path: Path | None = None) -> list[Override]:
    out = []
    with (path or OVERRIDES).open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            r = {k: (v or "").strip() for k, v in r.items()}
            if not r["scheme"] or r["scheme"].startswith("#"):
                continue
            if r["action"] not in ("split", "merge"):
                raise ValueError(f"overrides.csv: action {r['action']!r} for {r['scheme']}:{r['code']}")
            target = None
            if r["action"] == "merge":
                scheme, _, code = r["target"].partition(":")
                if not scheme or not code:
                    raise ValueError(f"overrides.csv: merge of {r['scheme']}:{r['code']} needs target scheme:code")
                target = (scheme, code)
            out.append(Override(r["scheme"], r["code"], r["action"], target, r.get("note", "")))
    return out


@dataclass
class Cluster:
    """Provider codes that are one thing. ``head`` names it and gives the position."""

    head: Place
    members: list[Place]
    merged_from: list[dict[str, Any]] = field(default_factory=list)
    said: frozenset[str] = frozenset()  # the classes its descriptions state themselves
    sources: frozenset[str] = frozenset()  # whose series stand here
    passed: list[Place] = field(default_factory=list)  # descriptions of closed sources that a public one goes before

    def shown(self) -> list[Place]:
        """The members whose words may be shown: at a public place those of open sources, if there are any."""
        open_ = [p for p in self.members if is_open(p)]
        return open_ if open_ and self.access() == "public" else self.members

    def quiet(self) -> bool:
        """Only closed sources describe it: they say nothing about a place that is public already."""
        return not self.said and not any(is_open(p) for p in self.members)

    def access(self) -> str:
        """The class of a new entity: the strictest that is stated, else the most open of its sources."""
        if self.said:
            return max(self.said, key=_OPEN.index)
        if self.head.type in COMMON:
            return "public"
        return min((sources.access_class(s) for s in self.sources), key=_OPEN.index, default="restricted")

    @property
    def origin(self) -> str:
        return f"{self.head.scheme}:{self.head.code}"

    def attrs(self) -> dict[str, Any]:
        a: dict[str, Any] = dict(self.head.attrs)
        if self.head.kind:
            a["kind"] = self.head.kind
        a["origin"] = self.origin
        if self.merged_from:
            a["merged_from"] = self.merged_from
        return a

    def position(self) -> Place | None:
        """The member with the best position (the head's own when it is as good as any)."""
        with_pos = [p for p in self.shown() if p.lat is not None]
        if not with_pos:
            return None
        return min(with_pos, key=lambda p: (_QUALITY[p.geom_quality], p is not self.head))


def is_open(p: Place) -> bool:
    """May everybody see this description? What the place itself says goes first, then its source; one that no source
    gives is our own list (``administrative``)."""
    if p.access_class:
        return p.access_class == "public"
    return p.type in COMMON or p.source is None or sources.access_class(p.source) == "public"


def _better(a: Place, b: Place) -> Place:
    """Of two descriptions of the same code, the one of an open source, then the one with the better position, then
    the one with a name."""
    ka = (not is_open(a), a.lat is None, _QUALITY[a.geom_quality], a.nameless)
    kb = (not is_open(b), b.lat is None, _QUALITY[b.geom_quality], b.nameless)
    return b if kb < ka else a


def _rank(p: Place) -> tuple[Any, ...]:
    scheme = PRIORITY.index(p.scheme) if p.scheme in PRIORITY else len(PRIORITY)
    return (scheme, p.lat is None, _QUALITY[p.geom_quality], len(p.code), p.code)


def clusters(places: Iterable[Place], rules: Iterable[Override] = ()) -> list[Cluster]:
    """Group the places that are the same thing (rules 1 to 5 above, then the overrides)."""
    by_xref: dict[tuple[str, str], Place] = {}
    said: dict[tuple[str, str], set[str]] = {}
    whose: dict[tuple[str, str], set[str]] = {}
    closed: dict[tuple[str, str], list[Place]] = {}
    for p in places:
        if p.access_class:
            said.setdefault(p.xref, set()).add(p.access_class)
        if p.source:
            whose.setdefault(p.xref, set()).add(p.source)
        if not is_open(p) and p not in closed.setdefault(p.xref, []):
            closed[p.xref].append(p)
        by_xref[p.xref] = _better(by_xref[p.xref], p) if p.xref in by_xref else p
    rules = list(rules)
    split = {(o.scheme, o.code) for o in rules if o.action == "split"}
    stated = {x: max(said.get(x, {"public"}), key=_OPEN.index) for x in by_xref}
    parent = {x: x for x in by_xref}
    why: dict[tuple[str, str], dict[str, Any]] = {}

    def find(x: tuple[str, str]) -> tuple[str, str]:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: Place, b: Place, rule: str, metres: float | None, both: bool = False) -> None:
        """``a`` is the same thing as ``b``; the reason is kept for ``a`` (and for ``b`` when asked)."""
        ra, rb = find(a.xref), find(b.xref)
        if ra != rb:
            parent[ra] = rb
        for p in (a, b) if both else (a,):
            why.setdefault(p.xref, {"rule": rule, **({"distance_m": round(metres)} if metres is not None else {})})

    stations = [
        p for x, p in by_xref.items() if p.type == "monitoring_station" and p.lat is not None and x not in split
    ]
    by_scheme: dict[str, list[Place]] = {}
    for p in stations:
        by_scheme.setdefault(p.scheme, []).append(p)
    for frm, into, limit, need_name in NEAREST:
        for p in by_scheme.get(frm, ()):
            near = [
                (distance_m(p, q), q)
                for q in by_scheme.get(into, ())
                if q.kind == p.kind and stated[q.xref] == stated[p.xref]
            ]
            if not near:
                continue
            d, q = min(near, key=lambda t: (t[0], t[1].code))
            if d < limit and (not need_name or norm_name(p.name) == norm_name(q.name)):
                union(p, q, f"nearest {into} station" + (" of the same name" if need_name else ""), d)
    named: dict[tuple[str, str, str], list[Place]] = {}
    for p in stations:
        if p.kind in SAME_NAME_KINDS and p.geom_quality == "exact" and norm_name(p.name):
            named.setdefault((p.kind, norm_name(p.name), stated[p.xref]), []).append(p)
    for group in named.values():
        for i, p in enumerate(group):
            for q in group[i + 1 :]:
                d = distance_m(p, q)
                if d < SAME_NAME_M:
                    union(p, q, "same name and kind within 500 m", d, both=True)
    for o in rules:
        if o.action == "merge" and o.target in by_xref and (o.scheme, o.code) in by_xref:
            union(by_xref[(o.scheme, o.code)], by_xref[o.target], "overrides.csv", None)

    groups: dict[tuple[str, str], list[Place]] = {}
    for x, p in by_xref.items():
        groups.setdefault(find(x), []).append(p)
    out = []
    for members in groups.values():
        members.sort(key=_rank)
        c = Cluster(
            members[0],
            members,
            said=frozenset().union(*(said.get(p.xref, ()) for p in members)),
            sources=frozenset().union(*(whose.get(p.xref, ()) for p in members)),
        )
        shown = c.shown()
        c.head = shown[0]
        c.merged_from = [
            {
                "scheme": p.scheme,
                "code": p.code,
                **({"name": p.name} if p in shown else {}),
                **why.get(p.xref, {"rule": "merged"}),
            }
            for p in members
            if p is not c.head
        ]
        if c.access() == "public" and is_open(c.head):
            c.passed = [q for p in members for q in closed.get(p.xref, ())]
        out.append(c)
    out.sort(key=lambda c: c.head.xref)
    return out


# ------------------------------------------------------------------ database
def sync_types(conn: psycopg.Connection[Any], path: Path | None = None) -> int:
    """entity_types.csv -> entity_type. Returns the number of rows written or changed."""
    with (path or TYPES).open(encoding="utf-8", newline="") as f:
        rows = [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    n = 0
    for r in rows:
        cur = conn.execute(
            """
            INSERT INTO entity_type (code, name_en, name_sl, geom_kind, critical)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (code) DO UPDATE
               SET name_en = EXCLUDED.name_en, name_sl = EXCLUDED.name_sl,
                   geom_kind = EXCLUDED.geom_kind, critical = EXCLUDED.critical
             WHERE (entity_type.name_en, entity_type.name_sl, entity_type.geom_kind, entity_type.critical)
                   IS DISTINCT FROM (EXCLUDED.name_en, EXCLUDED.name_sl, EXCLUDED.geom_kind, EXCLUDED.critical)
            """,
            [
                r["code"],
                r["name_en"],
                r["name_sl"] or None,
                r["geom_kind"],
                r["critical"].lower() in ("1", "true", "yes"),
            ],
        )
        n += cur.rowcount
    return n


_STAGE = """
CREATE TEMP TABLE _entity (
  origin text PRIMARY KEY, entity_id bigint, type text, name text, lat double precision, lon double precision,
  geom_quality text, elevation real, access_class text, said boolean, alone boolean, attrs jsonb, nameless boolean,
  quiet boolean, open boolean, keep boolean NOT NULL DEFAULT false
) ON COMMIT DROP;
CREATE TEMP TABLE _passed (origin text, lat double precision, lon double precision, elevation real) ON COMMIT DROP;
CREATE TEMP TABLE _xref (scheme text, code text, origin text, PRIMARY KEY (scheme, code)) ON COMMIT DROP;
"""

# Farther than this from a settlement (a grid point abroad) the made-up name stays.
_SETTLEMENT_DEG = 0.02
_CALL = """
UPDATE _entity n SET name = CASE WHEN n.type = 'grid_point' THEN 'Grid point at ' || p.name ELSE p.name END
  FROM (SELECT s.origin, near.name
          FROM _entity s CROSS JOIN LATERAL (
               SELECT e.name, e.geom <-> ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326) AS far
                 FROM entity e WHERE e.type = 'settlement' AND e.geom IS NOT NULL
                ORDER BY 2 LIMIT 1) near
         WHERE s.nameless AND s.lat IS NOT NULL AND near.far < %(limit)s) p
 WHERE n.origin = p.origin
"""
# What an importer found out about a nameless thing (the road of a section, ``sections``) is its name.
_KNOWN = """
UPDATE _entity n SET name = e.attrs->'register'->>'name' FROM entity e
 WHERE e.entity_id = n.entity_id AND n.nameless AND e.attrs->'register'->>'name' <> ''
"""
# A closed source has nothing to say about a public place (rule 7): what the place has stands. It speaks only when all
# sources are on the table, none of them is open there, and the database knows neither an open one (its file may be
# missing) nor a register.
_QUIET = """
UPDATE _entity n SET keep = true FROM entity e
 WHERE e.entity_id = n.entity_id AND n.quiet AND e.access_class = 'public'
   AND (NOT %(whole)s OR e.attrs ? 'register' OR EXISTS (
        SELECT 1 FROM series x JOIN source USING (source_id)
         WHERE x.entity_id = e.entity_id AND (source.access_class = 'public' OR n.alone AND source.access_class <> 'internal')))
"""
_TITLES = """
UPDATE alert a SET title = n.name || substr(a.title, length(e.name) + 1)
  FROM _entity n JOIN entity e USING (entity_id)
 WHERE a.entity_id = e.entity_id AND NOT n.keep AND e.name <> n.name AND starts_with(a.title, e.name || ': ')
   AND NOT coalesce((e.attrs->>'locked')::boolean, false)
"""

_CREATE = """
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, elevation_m, access_class, attrs)
  SELECT s.type, s.name,
         CASE WHEN s.lat IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326) END,
         s.geom_quality, s.elevation, s.access_class, s.attrs
    FROM _entity s WHERE s.entity_id IS NULL
  RETURNING entity_id, attrs->>'origin' AS origin
)
UPDATE _entity s SET entity_id = made.entity_id FROM made WHERE made.origin = s.origin
"""

# A place without a position leaves the entity's geometry alone (the regions' polygons are set
# by sync_regions; a later source may know where a counter is).
_UPDATE = """
UPDATE entity e
   SET type = n.type, name = n.name, access_class = n.access_class, geom = n.geom,
       geom_quality = n.geom_quality, elevation_m = n.elevation, attrs = n.attrs
  FROM (SELECT s.entity_id, s.keep, s.type, s.name,
               CASE WHEN s.said OR s.access_class = 'public' THEN s.access_class
                    WHEN s.alone AND NOT o.attrs ? 'register' AND NOT EXISTS (
                         SELECT 1 FROM series x JOIN source USING (source_id)
                          WHERE x.entity_id = o.entity_id AND source.access_class <> 'internal') THEN 'internal'
                    ELSE o.access_class END AS access_class,
               CASE WHEN s.lat IS NULL AND (gone.place OR first) THEN NULL
                    WHEN s.lat IS NULL THEN o.geom ELSE ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326) END AS geom,
               CASE WHEN s.lat IS NOT NULL THEN s.geom_quality
                    WHEN o.geom IS NULL OR gone.place OR first THEN 'unknown' ELSE o.geom_quality END AS geom_quality,
               coalesce(s.elevation, CASE WHEN NOT (gone.height OR first) THEN o.elevation_m END) AS elevation,
               s.attrs || coalesce((SELECT jsonb_object_agg(k, v) FROM jsonb_each(o.attrs) AS t(k, v)
                                     WHERE k = ANY(%(kept)s)), '{}'::jsonb) AS attrs
          FROM _entity s JOIN entity o USING (entity_id)
          CROSS JOIN LATERAL (SELECT
               -- what stands there is the word of a closed source that a public one now goes before
               NOT o.attrs ? 'register' AND EXISTS (SELECT 1 FROM _passed p WHERE p.origin = s.origin
                          AND ST_Equals(o.geom, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326))) AS place,
               NOT o.attrs ? 'register' AND EXISTS (SELECT 1 FROM _passed p WHERE p.origin = s.origin AND p.elevation = o.elevation_m) AS height) gone
          -- the first public source comes to a place that only closed ones had; a register's own outline stays
          CROSS JOIN LATERAL (SELECT s.open AND s.access_class = 'public' AND o.access_class <> 'public'
                                     AND NOT o.attrs ? 'register' AS first) f) n
 WHERE e.entity_id = n.entity_id AND NOT n.keep
   AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND ((e.type, e.name, e.access_class, e.geom_quality, e.elevation_m, e.attrs)
        IS DISTINCT FROM (n.type, n.name, n.access_class, n.geom_quality, n.elevation, n.attrs)
        OR (e.geom IS NULL) <> (n.geom IS NULL) OR NOT ST_Equals(e.geom, n.geom))
"""


def apply(conn: psycopg.Connection[Any], groups: list[Cluster], whole: bool = False) -> dict[str, int]:
    """Find or create one entity per cluster and point every member's code at it. ``whole``: the clusters were made
    of the places of all sources, so what only internal ones have becomes internal, also when it exists already,
    unless the database knows a series of another source there.

    Idempotent: a second run with the same clusters changes no row. Returns counts."""
    if not groups:
        return {"entities": 0, "created": 0, "updated": 0, "xrefs": 0, "merged": 0}
    existing = dict(
        ((scheme, code), eid) for scheme, code, eid in conn.execute("SELECT scheme, code, entity_id FROM entity_xref")
    )
    # which entity each cluster is: the one its head already points at, else the oldest of its
    # members' entities that no other cluster has taken, else a new one. The public ones choose first: where a
    # public and a closed place were one until now, the public one keeps the entity and its address
    first = sorted(groups, key=lambda c: c.access() != "public")
    taken: dict[int, Cluster] = {}
    chosen: dict[str, int | None] = {}
    for c in first:
        eid = existing.get(c.head.xref)
        if eid is not None and eid not in taken:
            taken[eid] = c
            chosen[c.origin] = eid
    for c in first:
        if c.origin in chosen:
            continue
        free = sorted({existing[p.xref] for p in c.members if p.xref in existing} - set(taken))
        chosen[c.origin] = free[0] if free else None
        if free:
            taken[free[0]] = c

    conn.execute(_STAGE)
    rows = []
    for c in groups:
        pos, h = c.position(), c.head
        rows.append(
            (
                c.origin,
                chosen[c.origin],
                h.type,
                h.name,
                pos.lat if pos else None,
                pos.lon if pos else None,
                pos.geom_quality if pos else "unknown",
                next((p.elevation for p in c.shown() if p.elevation is not None), None),
                c.access(),
                bool(c.said),
                whole and c.access() == "internal",
                json.dumps(c.attrs(), ensure_ascii=False, sort_keys=True),
                h.nameless,
                c.quiet(),
                is_open(h),
            )
        )
    db.copy_rows(
        conn,
        "_entity",
        [
            "origin",
            "entity_id",
            "type",
            "name",
            "lat",
            "lon",
            "geom_quality",
            "elevation",
            "access_class",
            "said",
            "alone",
            "attrs",
            "nameless",
            "quiet",
            "open",
        ],
        rows,
    )
    db.copy_rows(
        conn,
        "_passed",
        ["origin", "lat", "lon", "elevation"],
        [(c.origin, p.lat, p.lon, p.elevation) for c in groups for p in c.passed],
    )
    db.copy_rows(
        conn, "_xref", ["scheme", "code", "origin"], ((p.scheme, p.code, c.origin) for c in groups for p in c.members)
    )
    conn.execute(_QUIET, {"whole": whole})
    conn.execute(_CALL, {"limit": _SETTLEMENT_DEG})
    conn.execute(_KNOWN)
    conn.execute(_TITLES)  # before the entities: the old name is what they begin with
    created = conn.execute(_CREATE).rowcount
    updated = conn.execute(_UPDATE, {"kept": list(KEPT_ATTRS)}).rowcount
    # codes that pointed elsewhere: their series follow, and an entity left without a code says where it went
    moved = conn.execute(
        """
        CREATE TEMP TABLE _moved ON COMMIT DROP AS
        SELECT x.entity_id AS old_id, s.entity_id AS new_id
          FROM _xref n JOIN _entity s USING (origin) JOIN entity_xref x USING (scheme, code)
         WHERE x.entity_id <> s.entity_id
         GROUP BY 1, 2
        """
    ).rowcount
    xrefs = conn.execute(
        """
        INSERT INTO entity_xref (entity_id, scheme, code)
        SELECT s.entity_id, n.scheme, n.code FROM _xref n JOIN _entity s USING (origin)
        ON CONFLICT (scheme, code) DO UPDATE SET entity_id = EXCLUDED.entity_id
         WHERE entity_xref.entity_id <> EXCLUDED.entity_id
        """
    ).rowcount
    if moved:
        conn.execute(
            """
            UPDATE series SET entity_id = m.new_id FROM _moved m
             WHERE series.entity_id = m.old_id
               AND NOT EXISTS (SELECT 1 FROM entity_xref x WHERE x.entity_id = m.old_id)
            """
        )
        conn.execute(
            """
            UPDATE entity e SET attrs = e.attrs || jsonb_build_object('merged_into', m.new_id) FROM _moved m
             WHERE e.entity_id = m.old_id
               AND NOT EXISTS (SELECT 1 FROM entity_xref x WHERE x.entity_id = m.old_id)
            """
        )
    conn.execute("DROP TABLE _entity, _xref, _moved, _passed")
    return {"entities": len(groups), "created": created, "updated": updated, "xrefs": xrefs, "merged": moved}


def belong(conn: psycopg.Connection[Any]) -> int:
    """A station without a position belongs to the municipality that its source names (``attrs.municipality``), if there is one
    of that name and not two (D-239). Returns the number of rows changed."""
    return conn.execute(
        """
        UPDATE entity e SET parent_id = m.entity_id
          FROM (SELECT name, min(entity_id) AS entity_id FROM entity
                 WHERE type = 'municipality' AND NOT attrs ? 'merged_into' GROUP BY name HAVING count(*) = 1) m
         WHERE e.type = 'monitoring_station' AND e.geom IS NULL AND e.attrs->>'municipality' = m.name
           AND e.parent_id IS DISTINCT FROM m.entity_id
        """
    ).rowcount


def sync_regions(conn: psycopg.Connection[Any]) -> int:
    """Outlines of the 12 statistical regions (NUTS 3) from ``ingest/geo.py``, and their parent.

    The boundary file is read from the cache; without it the regions keep what they have."""
    from soca_fm.ingest import geo

    try:
        regions = geo.nuts3_regions()
    except (OSError, ValueError) as e:  # the file is fetched on first use; no network must not stop a sync
        log.warning("region outlines not available: %s", e)
        return 0
    n = 0
    for code, r in sorted(regions.items()):
        gj = json.dumps({"type": "MultiPolygon", "coordinates": r["polygons"]})
        n += conn.execute(
            """
            UPDATE entity e
               SET geom = g.geom, geom_quality = 'exact',
                   parent_id = (SELECT entity_id FROM entity_xref WHERE scheme = 'iso3166' AND code = 'SI')
              FROM entity_xref x, (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326) AS geom) g
             WHERE x.scheme = 'nuts' AND x.code = %s AND e.entity_id = x.entity_id
               AND (e.geom IS NULL OR NOT ST_Equals(e.geom, g.geom) OR e.geom_quality <> 'exact'
                    OR e.parent_id IS DISTINCT FROM
                       (SELECT entity_id FROM entity_xref WHERE scheme = 'iso3166' AND code = 'SI'))
            """,
            [gj, code],
        ).rowcount
    return n


def administrative() -> list[Place]:
    """The country and its 12 statistical regions: they exist whether or not a series names them."""
    out = [Place("country", "iso3166", "SI", "Slovenia")]
    try:
        from soca_fm.ingest import geo

        out += [Place("statistical_region", "nuts", code, r["name"]) for code, r in sorted(geo.nuts3_regions().items())]
    except (OSError, ValueError) as e:
        log.warning("region list not available: %s", e)
    return out
