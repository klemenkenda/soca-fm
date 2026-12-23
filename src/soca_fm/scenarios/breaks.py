"""The state roads on which one break does the most (docs/SCENARIOS.md §7.6, D-196).

    python -m soca_fm.scenarios breaks [--force]

Every state road is closed at one place at a time, from junction to junction, with the graph, the homes, the
speeds and the facilities of ``closure.py``. Two lists come of it for each kind of facility:

    none      residents left without a way on public roads in Slovenia
    longer    residents whose way takes at least ``LIMIT_MIN`` minutes longer

each with the worst place of every section. Whole sections are not ranked: one of 28 km closed at once cuts
off every side street along it, which no landslide does.

**Two readings.** In ``winter`` the roads that the road events mark as closed for the winter are closed
already, each at the one place the event names: that ends the way through, and whoever lives along the road
still gets out on one side. An event has a point and a name; one that fits no state road is told, not dropped.
Some passes with that mark are open with snow chains on most days (``chains``); they count as closed.

Each row names the winter roads that make the difference (``because``): those of which any one, if it were
open, would take back at least half of what the winter adds. Where only several together would, none is named.

**How firm a row is.** All speeds a tenth lower or higher is the same as a limit a tenth shorter or longer,
so ``at`` gives the residents for 9 and 11 minutes too; a row that keeps less than half of them is ``shaky``.

**Quick and exact.** Closing a place changes nothing for homes whose quickest way does not lead over it. So
the tree of quickest ways is built once per reading, and for each place only what hangs behind it is looked
for again. All 25,000 places take seconds. The database is not connected meanwhile.
"""

from __future__ import annotations

import dataclasses
import hashlib
import heapq
import json
import logging
import re
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from typing import Any

import psutil
import psycopg
from psycopg.types.json import Jsonb

from soca_fm.config import get_settings
from soca_fm.infra.roads import CLASSES
from soca_fm.infra.section_names import readable

from . import closure as c
from .base import FEW, BadSpec

log = logging.getLogger("soca_fm.scenarios.breaks")

Conn = psycopg.Connection[Any]
METHOD = 2  # a change of the method computes everything again
LIMIT_MIN = 10.0
FIRM = (9.0, 11.0)
TOP = 20
PLACES = 8  # settlements named in a row
NEAR_M = 50  # how far the point of an event may lie from its road
MEMORY_MB = 2000  # above this the job gives up rather than press on the machine
READINGS = ("summer", "winter")

Piece = frozenset[int]


# ------------------------------------------------------------------ what is read
@dataclasses.dataclass(frozen=True)
class Road:
    section: str
    name: str
    class_: int
    km: float


@dataclasses.dataclass
class Data:
    net: c.Net
    roads: dict[int, Road]  # state roads by edge
    pieces: list[Piece]  # what is closed at once: an edge, with the other carriageway
    unpaired: int  # edges of a road with two carriageways whose other one was not found
    winter: list[dict[str, Any]]  # the winter closures: section, name, chains, source, edge
    unmatched: list[str]  # winter closures that fit no state road
    names: dict[int, str]
    inputs: dict[str, Any]


_ROADS = f"""
SELECT edge_id, section, coalesce(name, ''), class, length_m::float8 / 1000 FROM road_edge
 WHERE public_road AND class <= {c.STATE} ORDER BY edge_id
"""
# the other line of the same section: as in closure._BESIDE, for all roads at once
_TWINS = f"""
SELECT c.edge_id, p.edge_id FROM road_edge c
  JOIN road_edge p ON p.public_road AND p.class = c.class AND p.section = c.section AND p.edge_id <> c.edge_id
       AND p.geom && ST_Expand(c.geom, 0.0015)
 WHERE c.public_road AND c.class <= {c.STATE} AND (
       ((c.class > 2 OR c.edge_id = ANY(%(paired)s)) AND least(c.length_m, p.length_m) > {2 * c.BESIDE_M}
         AND (({c._along("p", "c", c.BESIDE_M)}) OR ({c._along("c", "p", c.BESIDE_M)})))
    OR (c.class <= 2 AND c.edge_id = ANY(%(paired)s) AND least(c.length_m, p.length_m) > {2 * c.TWIN_M}
         AND (({c._along("p", "c", c.TWIN_M)}) OR ({c._along("c", "p", c.TWIN_M)}))))
 ORDER BY 1, 2
"""
# The marks of a winter closure in the road events. Those of the last year count, so that the list is there in summer.
_WINTER = r"""
SELECT e.ext_id, coalesce(e.attrs->>'road', '-'), s.name,
       e.type <> 'closure' AND coalesce(e.attrs->>'text_en', '') !~* 'road closed'
  FROM event e JOIN source s USING (source_id)
 WHERE e.type IN ('closure', 'restriction', 'weather_condition', 'road_event_other') AND e.geom IS NOT NULL
   AND e.t_start > now() - interval '400 days'
   AND (e.attrs->>'detail' ILIKE '%%for the winter%%' OR e.attrs->>'text_en' ~* 'closed in winter|snow condition, road closed')
 ORDER BY e.attrs->>'road', e.t_start DESC, e.ext_id
"""
_AT = f"""
SELECT e.ext_id, r.edge_id, r.section, coalesce(r.name, ''), ST_Distance(r.geom::geography, e.geom::geography)
  FROM event e JOIN road_edge r ON r.public_road AND r.class <= {c.STATE} AND r.geom && ST_Expand(e.geom, 0.001)
 WHERE e.ext_id = ANY(%s) AND ST_DWithin(r.geom::geography, e.geom::geography, {NEAR_M})
 ORDER BY 1, 5, 2
"""


def _words(name: str) -> set[str]:
    plain = "".join(x for x in unicodedata.normalize("NFD", name.lower()) if not unicodedata.combining(x))
    return {w for w in re.split(r"[^a-z]+", plain) if len(w) >= 4}


def winter(conn: Conn) -> tuple[list[dict[str, Any]], list[str]]:
    """(the winter closures on state roads, the names of those that fit none). An event belongs to the nearest
    road of which at least one word of the name is its own."""
    found: dict[str, tuple[str, str, bool]] = {}
    for ext_id, road, source, chains in conn.execute(_WINTER):
        found.setdefault(road, (ext_id, source, chains))
    near = defaultdict(list)
    for ext_id, edge, section, name, _m in conn.execute(_AT, [[x[0] for x in found.values()]]):
        near[ext_id].append((edge, section, name))
    out, lost = [], []
    for road, (ext_id, source, chains) in sorted(found.items()):
        fits = [x for x in near[ext_id] if _words(road) & _words(x[2])]
        if fits:
            edge, section, name = fits[0]
            out.append({"section": section, "name": name, "chains": chains, "source": source, "edge": edge})
        else:
            lost.append(road)
    return out, lost


def pieces(conn: Conn, roads: dict[int, Road]) -> tuple[list[Piece], int]:
    """What is closed at once, the same as ``closure.resolve`` closes for a single line."""
    beside: dict[int, set[int]] = defaultdict(set)
    named: dict[int, bool] = defaultdict(bool)
    for mine, theirs, _other, near in conn.execute(c._NAMED, [sorted(roads)]):
        named[mine] |= near
        if near:
            beside[mine].add(theirs)
    for mine, theirs in conn.execute(_TWINS, {"paired": sorted(named)}):
        beside[mine].add(theirs)
        beside[theirs].add(mine)
    out: dict[Piece, None] = {}
    unpaired = 0
    for edge in sorted(roads):
        if edge in named and not beside[edge]:
            unpaired += 1  # closing one side would let the other carry both directions
            continue
        piece, new = {edge}, {edge}
        for _round in range(3):
            new = {o for e in new for o in beside.get(e, ())} - piece
            piece |= new
        out[frozenset(piece)] = None
    return list(out), unpaired


def fingerprint(conn: Conn) -> str:
    """What the result depends on. The same again: nothing to compute."""
    behind = conn.execute(c._FINGERPRINT).fetchone()
    text = json.dumps([METHOD, LIMIT_MIN, c.SPEED_KMH, sorted(c.hospitals()), behind, winter(conn)], default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def read(conn: Conn) -> Data:
    net = c._build(conn)
    roads = {e: Road(s, n, k, km) for e, s, n, k, km in conn.execute(_ROADS)}
    found, unpaired = pieces(conn, roads)
    closed, lost = winter(conn)
    wanted = {s for s, *_ in net.homes} | {f for at in net.places.values() for ids in at.values() for f in ids}
    names = dict(
        conn.execute("SELECT entity_id, coalesce(name, '-') FROM entity WHERE entity_id = ANY(%s)", [sorted(wanted)])
    )
    year = (conn.execute("SELECT max(year) FROM pop_grid").fetchone() or [None])[0]
    inputs = {
        "sources": [*c._SOURCES, *sorted({w["source"] for w in closed})],
        "registers": [dict(zip(("register", "file", "rows"), r, strict=True)) for r in conn.execute(c._REGISTERS)],
        "population_year": year,
        "speeds_kmh": {CLASSES[k]: v for k, v in c.SPEED_KMH.items()},
    }
    return Data(net, roads, found, unpaired, closed, lost, names, inputs)


# ------------------------------------------------------------------ the ways
@dataclasses.dataclass
class Tree:
    """The quickest ways of one reading, and what hangs behind every edge."""

    near: dict[int, list[c.Edge]]
    base: Piece  # closed already
    ways: dict[int, c.Way]
    below: dict[int, list[int]]  # {node: the nodes whose way leads over it}
    over: dict[int, list[int]]  # {edge: the nodes whose way begins with it}


def tree(near: dict[int, list[c.Edge]], places: dict[int, list[int]], base: Piece = frozenset()) -> Tree:
    out = Tree(near, base, {}, defaultdict(list), defaultdict(list))
    queue: list[tuple[float, float, int, int, int, int]] = [(0.0, 0.0, min(f), n, n, 0) for n, f in places.items()]
    heapq.heapify(queue)
    while queue:
        minutes, km, facility, node, by, edge = heapq.heappop(queue)
        if node in out.ways:
            continue
        out.ways[node] = (minutes, km, facility)
        if by != node:
            out.below[by].append(node)
            out.over[edge].append(node)
        for other, t, length, e in near.get(node, ()):
            if other not in out.ways and e not in base:
                heapq.heappush(queue, (minutes + t, km + length, facility, other, node, e))
    return out


def behind(t: Tree, closed: Collection[int]) -> tuple[set[int], dict[int, c.Way]]:
    """(the nodes whose quickest way leads over what is closed, their new ways as far as there is one)."""
    hit: set[int] = set()
    todo = [n for e in closed for n in t.over.get(e, ())]
    while todo:
        node = todo.pop()
        if node not in hit:
            hit.add(node)
            todo.extend(t.below.get(node, ()))
    shut = t.base.union(closed)
    queue = []
    for node in hit:
        for other, minutes, km, e in t.near[node]:
            if other in t.ways and other not in hit and e not in shut:
                m, k, facility = t.ways[other]
                queue.append((m + minutes, k + km, facility, node))
    heapq.heapify(queue)
    new: dict[int, c.Way] = {}
    while queue:
        m, k, facility, node = heapq.heappop(queue)
        if node in new:
            continue
        new[node] = (m, k, facility)
        for other, minutes, km, e in t.near[node]:
            if other in hit and other not in new and e not in shut:
                heapq.heappush(queue, (m + minutes, k + km, facility, other))
    return hit, new


# ------------------------------------------------------------------ the lists
Homes = dict[int, list[tuple[int, float, int]]]  # {node: settlement, residents, homes}


def _told(people: float) -> int | None:
    """Residents to the nearest ten; None: fewer than ten, and more than none."""
    if people <= 0:
        return 0
    return c.PEOPLE_TO * round(people / c.PEOPLE_TO) if people >= FEW else None


def _count(t: Tree, homes: Homes, piece: Piece) -> tuple[float, float]:
    hit, new = behind(t, piece)
    none = longer = 0.0
    for node in hit:
        if node in homes:
            people = sum(p for _s, p, _h in homes[node])
            if node not in new:
                none += people
            elif new[node][0] - t.ways[node][0] >= LIMIT_MIN:
                longer += people
    return none, longer


def _what(t: Tree, homes: Homes, piece: Piece) -> dict[str, Any]:
    """What a break does, as far as it may be told."""
    hit, new = behind(t, piece)
    none = 0.0
    moved: list[tuple[float, float, int]] = []
    for node in hit:
        for _s, people, n in homes.get(node, ()):
            if node not in new:
                none += people
            else:
                moved.append((new[node][0] - t.ways[node][0], people, n))
    at = {limit: sum(p for d, p, _n in moved if d >= limit) for limit in (FIRM[0], LIMIT_MIN, FIRM[1])}
    far = [(d, p, n) for d, p, n in moved if d >= LIMIT_MIN]
    out = {"none": _told(none), "longer": _told(at[LIMIT_MIN]), "at": {f"{k:g}": _told(v) for k, v in at.items()}}
    if at[LIMIT_MIN] >= FEW and sum(n for *_x, n in far) >= c.HOMES:
        out["minutes"] = round(c._middle([(d, p) for d, p, _n in far], 0.5))
    return out


def _settlements(t: Tree, homes: Homes, piece: Piece, which: str) -> list[dict[str, Any]]:
    hit, new = behind(t, piece)
    people: dict[int, float] = defaultdict(float)
    for node in hit:
        lost = node not in new
        if lost if which == "none" else not lost and new[node][0] - t.ways[node][0] >= LIMIT_MIN:
            for s, p, _h in homes.get(node, ()):
                people[s] += p
    told = sorted(((p, s) for s, p in people.items() if p >= FEW), key=lambda x: (-x[0], x[1]))
    return [{"entity_id": s, "people": _told(p)} for p, s in told[:PLACES]]


def _round(net: c.Net, places: dict[int, list[int]], t: Tree, homes: Homes, piece: Piece) -> list[str]:
    """Whether most of those without a way would have one abroad or over forest roads."""
    hit, new = behind(t, piece)
    lost = {n: sum(p for _s, p, _h in homes[n]) for n in hit if n not in new and n in homes}
    out = []
    for how, abroad, minor in (("abroad", True, False), ("forest_road", False, True)):
        on = c._over(net, places, t.base | piece, abroad=abroad, minor=minor)
        if sum(p for n, p in lost.items() if n in on) >= 0.5 * sum(lost.values()):
            out.append(how)
    return out


def _because(trees: dict[str, Tree], without: list[tuple[str, Tree]], homes: Homes, piece: Piece) -> list[str]:
    """The sections of the winter roads that make the difference between the readings."""
    if "winter" not in trees or piece <= trees["winter"].base:
        return []
    summer, winter = _count(trees["summer"], homes, piece), _count(trees["winter"], homes, piece)
    which = 0 if winter[0] - summer[0] >= FEW else 1  # no way at all counts before a longer one
    more = winter[which] - summer[which]
    if more < FEW:
        return []
    return [s for s, t in without if winter[which] - _count(t, homes, piece)[which] >= 0.5 * more]


def _worst(d: Data, counted: Iterable[tuple[float, Piece]]) -> list[Piece]:
    """The worst place of every section, the ``TOP`` of them."""
    out: list[Piece] = []
    seen: set[str] = set()
    for people, piece in sorted(counted, key=lambda x: (-x[0], min(x[1]))):
        sections = {d.roads[e].section for e in piece}
        if people < FEW or len(out) == TOP:
            break
        if not sections & seen:
            out.append(piece)
        seen |= sections
    return out


def compute(d: Data) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(the rows, what is told beside them)."""
    homes: Homes = defaultdict(list)
    for settlement, node, people, n in d.net.homes:
        homes[node].append((settlement, people, n))
    homes = dict(homes)
    whole = {e: p for p in d.pieces for e in p}
    base = {
        "summer": frozenset[int](),
        "winter": frozenset(e for w in d.winter for e in whole.get(w["edge"], {w["edge"]})),
    }
    readings = [r for r in READINGS if r == "summer" or d.winter]
    rows: list[dict[str, Any]] = []
    before: dict[str, dict[str, int | None]] = {r: {} for r in readings}
    for kind in c.KINDS:
        places = d.net.places[kind]
        trees = {r: tree(d.net.near, places, base[r]) for r in readings}
        # the winter with one of its roads open
        without = [
            (w["section"], tree(d.net.near, places, base["winter"] - whole.get(w["edge"], frozenset({w["edge"]}))))
            for w in d.winter
        ]
        for reading, t in trees.items():
            before[reading][kind] = _told(sum(p for _s, n, p, _h in d.net.homes if n not in t.ways))
            counted = [(p, _count(t, homes, p)) for p in d.pieces if not p <= t.base]
            apart0 = set(c.apart(d.net, t.base))
            for which, i in (("none", 0), ("longer", 1)):
                for rank, piece in enumerate(_worst(d, ((both[i], p) for p, both in counted)), 1):
                    roads = sorted({(d.roads[e].section, d.roads[e].name, d.roads[e].class_) for e in piece})
                    here = _what(t, homes, piece)
                    of10, of11 = here["at"][f"{LIMIT_MIN:g}"], here["at"][f"{FIRM[1]:g}"]
                    apart = [f for f in c.apart(d.net, t.base | piece) if f not in apart0]
                    attrs = {
                        "sections": [s for s, _n, _k in roads],
                        "class": roads[0][2],
                        "here": here,
                        "other": {
                            r: _what(o, homes, piece) for r, o in trees.items() if r != reading and not piece <= o.base
                        },
                        "because": _because(trees, without, homes, piece),
                        "settlements": _settlements(t, homes, piece, which),
                        "perhaps": _round(d.net, places, t, homes, piece) if which == "none" else [],
                        "facilities_apart": apart,
                        "shaky": which == "longer" and (of11 or 0) < 0.5 * of10,
                    }
                    rows.append(
                        {"reading": reading, "facility": kind, "list": which, "rank": rank, "name": readable(roads[0][1]),
                         "km": round(max(d.roads[e].km for e in piece), 2), "people": here[which], "attrs": attrs,
                         "edges": sorted(piece)}
                    )  # fmt: skip
    about = {
        **d.inputs,
        "limit_min": LIMIT_MIN,
        "firm_min": list(FIRM),
        "places": len(d.pieces),
        "places_left_out": d.unpaired,
        "readings": readings,
        "winter_roads": [
            {"section": w["section"], "name": readable(w["name"]), "chains": w["chains"]} for w in d.winter
        ],
        "winter_unmatched": d.unmatched,
        "no_way_before": before,
        "excluded": d.net.excluded,
    }
    return rows, about


# ------------------------------------------------------------------ the job
_GEOM = "SELECT ST_Multi(ST_CollectionExtract(ST_LineMerge(ST_Collect(geom ORDER BY edge_id)), 2)) FROM road_edge WHERE edge_id = ANY(%s)"


def write(conn: Conn, mark: str, rows: list[dict[str, Any]], about: dict[str, Any], names: dict[int, str]) -> bool:
    """Put the new lists in the place of the old ones; False when the registers changed meanwhile."""
    with conn.transaction():
        if fingerprint(conn) != mark:
            return False
        run = conn.execute(
            "INSERT INTO road_break_run (fingerprint, inputs) VALUES (%s, %s) RETURNING run_id", [mark, Jsonb(about)]
        ).fetchone()
        assert run is not None
        for r in rows:
            for x in r["attrs"]["settlements"]:
                x["name"] = names.get(x["entity_id"], "-")
            r["attrs"]["facilities_apart"] = [names.get(f, "-") for f in r["attrs"]["facilities_apart"]]
            conn.execute(
                "INSERT INTO road_break (run_id, reading, facility, list, rank, name, km, people, attrs, geom) "
                f"VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, ({_GEOM}))",
                [run[0], r["reading"], r["facility"], r["list"], r["rank"], r["name"], r["km"], r["people"],
                 Jsonb(r["attrs"]), r["edges"]],
            )  # fmt: skip
        conn.execute("DELETE FROM road_break_run WHERE run_id <> %s", [run[0]])
    return True


def _connect() -> Conn:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    return psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.scenarios.breaks")


def run(connect: Callable[[], Conn] = _connect, force: bool = False) -> str:
    """Compute the lists when something behind them changed. Returns what was done, in words."""
    started = time.monotonic()
    with connect() as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        mark = fingerprint(conn)
        last = conn.execute("SELECT fingerprint FROM road_break_run ORDER BY run_id DESC LIMIT 1").fetchone()
        if last and last[0] == mark and not force:
            return "nothing changed"
        try:
            data = read(conn)
        except BadSpec as e:  # the registers are not there yet
            return f"not computed: {e}"
    log.info("read in %.0f s: %d places on state roads", time.monotonic() - started, len(data.pieces))
    if (mb := psutil.Process().memory_info().rss / 1e6) > MEMORY_MB:
        raise MemoryError(f"{mb:.0f} MB after reading, more than the {MEMORY_MB} this job may take")
    rows, about = compute(data)
    log.info("computed after %.0f s, %.0f MB", time.monotonic() - started, psutil.Process().memory_info().rss / 1e6)
    with connect() as conn:
        if not write(conn, mark, rows, about, data.names):
            return "the registers changed meanwhile: computed again with the next run"
    return f"{len(rows)} rows from {len(data.pieces)} places in {time.monotonic() - started:.0f} s"
