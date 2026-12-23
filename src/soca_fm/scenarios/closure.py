"""Type 2: roads are closed; who loses the way to a hospital or a fire station, and whose way gets longer
(docs/SCENARIOS.md §7, D-187).

The graph is that of ``infra/road_access.py``: the public roads of the cadastre, with ends that miss each
other by a few metres joined. On it the quickest way from every home to the nearest facility is looked for
twice, with all roads and without the closed ones.

- A **road is closed from junction to junction**: an edge of the graph is closed whole.
- A road with **separate carriageways** is drawn as two lines, and the cadastre does not say which way
  either is driven. With one closed the other would carry both directions, so both are closed: the other
  is found by its section, which has the same name. Where it cannot be found the closure is refused.
- **Minutes** rest on ``SPEED_KMH``, one assumed speed per class of road. Kilometres are those of the same way.
- **Homes** stand at the nearer end of the nearest public road, as for the single accesses. Results are for
  whole settlements: residents to the nearest ten, fewer than ten never as a number, and the length of a way
  only for at least ``FEW`` residents in at least ``HOMES`` homes.
- A way over the roads of a neighbouring country or over forest roads is not taken; where it would exist, the
  row of the settlement says so (``perhaps``).

Placing half a million homes on the roads takes most of a minute, so the worker keeps the graph (``_net``)
until a register behind it changes.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import heapq
import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from importlib import resources
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from soca_fm.infra import road_access as access
from soca_fm.infra.roads import CLASSES
from soca_fm.store.existing import existing

from .base import FEW, BadSpec, Conn, Outcome, Row, common_limits, limit, pop_estimate
from .exposure import ID_MAX

# Assumed for an empty road, in km/h; no measurement stands behind them. Below the permitted speed, since roads
# bend and pass through settlements. What the results show with them is always "about" (D-187).
SPEED_KMH = {1: 110, 2: 90, 3: 70, 4: 70, 5: 60, 6: 55, 7: 50, 8: 45, 9: 45, 10: 35, 11: 40, 12: 35, 13: 30}
PEOPLE_TO = 10  # residents are told to the nearest of these
HOMES = 5  # a way is told for at least this many homes
LONGER_MIN = 1.0  # a way counts as longer from this on
STATE = 8  # up to this class two sections of the same name are the two carriageways of a road
ACROSS_M = 150  # how far apart the carriageways of such a road may run
TWIN_M = 100  # the same for two lines of one motorway section, such as the tubes of a tunnel
BESIDE_M = 30  # a line of the same class this near all along may be the other carriageway
KINDS = ("hospital", "fire_station")
MAIN = "hospital"  # a settlement without a way to one of these counts as cut off

Edge = tuple[int, float, float, int]  # the other end, minutes, km, edge id (negative: no road)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClosedSection(_Model):
    """A section of a public road, whole. `GET /scenario-roads` finds its number by name."""

    kind: Literal["section"]
    section: str = Field(pattern=r"^[0-9A-Za-z]{4,12}$", examples=["1028"])


class ClosedLine(_Model):
    """One line of the cadastre, as a road event names it (`road_edge.ext_id`)."""

    kind: Literal["line"]
    ext_id: str = Field(pattern=r"^[0-9]{1,24}$")


class ClosedEntity(_Model):
    """A bridge, a tunnel, or a stretch of road that is the only way in."""

    kind: Literal["entity"]
    entity_id: int = Field(ge=1, le=ID_MAX)


class RoadClosureSpec(_Model):
    """The assumptions of the type `road_closure`: which roads are closed, for everybody and in both directions."""

    closed: list[Annotated[ClosedSection | ClosedLine | ClosedEntity, Field(discriminator="kind")]] = Field(
        min_length=1, max_length=100
    )


# ------------------------------------------------------------------ the closed roads
_SECTION = "SELECT edge_id FROM road_edge WHERE public_road AND section = %s ORDER BY 1"
_LINE = "SELECT edge_id FROM road_edge WHERE public_road AND ext_id = %s ORDER BY 1"
_STRETCH = """
SELECT r.edge_id FROM entity_xref x JOIN road_edge r ON r.ext_id = split_part(x.code, ':', 1)
   AND r.part = split_part(x.code, ':', 2)::int
 WHERE x.scheme = %s AND x.entity_id = %s AND r.public_road ORDER BY 1
"""
# the road that carries a structure, not one that passes under it
_STRUCTURE = """
SELECT r.edge_id FROM entity b JOIN road_edge r ON r.public_road AND r.geom && ST_Expand(b.geom, 0.0001)
 WHERE b.entity_id = %s AND ST_Length(b.geom) > 0
   AND ST_Length(ST_Intersection(b.geom, ST_Buffer(r.geom::geography, 3)::geometry)) > 0.5 * ST_Length(b.geom)
 ORDER BY 1
"""
_PLAIN = r"upper(regexp_replace({0}, '[^[:alnum:]]', '', 'g'))"  # DRAŽENCI - PODLEHNIK is DRAŽENCI-PODLEHNIK
_NAMED = f"""
SELECT c.edge_id, p.edge_id, p.section <> c.section,
       ST_DWithin(p.geom::geography, ST_LineInterpolatePoint(c.geom, 0.5)::geography, {ACROSS_M})
       OR ST_DWithin(c.geom::geography, ST_LineInterpolatePoint(p.geom, 0.5)::geography, {ACROSS_M})
  FROM road_edge c JOIN road_edge p ON p.public_road AND p.class = c.class AND p.section <> c.section
       AND {_PLAIN.format("p.name")} = {_PLAIN.format("c.name")}
 WHERE c.edge_id = ANY(%s) AND c.class <= {STATE} AND {_PLAIN.format("c.name")} <> '' ORDER BY 1, 2
"""


def _along(p: str, c: str, metres: int) -> str:
    """Whether the line ``p`` keeps within ``metres`` of ``c`` all along ``c``."""
    return " AND ".join(
        f"ST_DWithin({p}.geom::geography, ST_LineInterpolatePoint({c}.geom, {at})::geography, {metres})"
        for at in (0.25, 0.5, 0.75)
    )


_BESIDE = f"""
SELECT DISTINCT c.edge_id, p.edge_id, p.section, p.name,
       p.section = c.section AND (c.class > 2 OR c.edge_id = ANY(%(paired)s))  -- slip roads of one junction are not one road
  FROM road_edge c JOIN road_edge p ON p.public_road AND p.class = c.class AND NOT p.edge_id = ANY(%(closed)s)
       AND p.geom && ST_Expand(c.geom, 0.0015)
 WHERE c.edge_id = ANY(%(closed)s)
   AND ((least(c.length_m, p.length_m) > {2 * BESIDE_M}
         AND (({_along("p", "c", BESIDE_M)}) OR ({_along("c", "p", BESIDE_M)})))
     OR (p.section = c.section AND c.class <= 2 AND c.edge_id = ANY(%(paired)s) AND least(c.length_m, p.length_m) > {2 * TWIN_M}
         AND (({_along("p", "c", TWIN_M)}) OR ({_along("c", "p", TWIN_M)}))))
 ORDER BY 1, 2
"""


@dataclasses.dataclass(frozen=True)
class Closed:
    asked: frozenset[int]  # what the assumptions name
    other: frozenset[int]  # the other carriageways, closed with it
    beside: tuple[str, ...]  # roads that run along a closed one and stay open


def _ids(conn: Conn, query: str, args: list[Any]) -> list[int]:
    return [int(r[0]) for r in conn.execute(query, args)]


def _asked(conn: Conn, item: ClosedSection | ClosedLine | ClosedEntity) -> list[int]:
    if isinstance(item, ClosedSection):
        if not (got := _ids(conn, _SECTION, [item.section])):
            raise BadSpec(f"closed: there is no public road with the section {item.section}.")
        return got
    if isinstance(item, ClosedLine):
        if not (got := _ids(conn, _LINE, [item.ext_id])):
            raise BadSpec(f"closed: there is no public road with the line {item.ext_id}.")
        return got
    found = conn.execute("SELECT type, name FROM entity WHERE entity_id = %s", [item.entity_id]).fetchone()
    if found is None:
        raise BadSpec(f"closed: there is no entity {item.entity_id}.")
    if found[0] in ("bridge", "tunnel"):
        got = _ids(conn, _STRUCTURE, [item.entity_id])
    else:
        got = _ids(conn, _STRETCH, [access.SCHEME, item.entity_id]) if found[0] == "road_segment" else []
    if not got:
        raise BadSpec(f"closed: no public road runs over {found[1] or found[0]} (entity {item.entity_id}).")
    return got


def resolve(conn: Conn, spec: RoadClosureSpec) -> Closed:
    """The edges that are closed. ``BadSpec`` for a road that does not exist, and for one carriageway whose
    other one is not found."""
    asked: set[int] = set()
    whole: set[int] = set()
    for item in spec.closed:
        got = _asked(conn, item)
        asked.update(got)
        if item.kind == "section":
            whole.update(got)
    pairs = conn.execute(_NAMED, [sorted(asked)]).fetchall()
    other: set[int] = set()
    paired: dict[int, bool] = defaultdict(bool)
    for mine, theirs, _named, near in pairs:
        paired[mine] |= near
        if near or mine in whole:
            other.add(theirs)
    beside: set[str] = set()
    twins: set[int] = set()
    # of one section the two carriageways can be pieces of the same number
    for _round in range(3):
        rows = conn.execute(
            _BESIDE, {"closed": sorted(asked | other), "paired": sorted(paired.keys() | other)}
        ).fetchall()
        same = {p for _c, p, _s, _n, mine in rows if mine}
        other |= same
        twins.update(c for c, _p, _s, _n, mine in rows if mine)
        beside = {f"{n or '-'} ({s})" for _c, p, s, n, mine in rows if not mine}
        if not same:
            break
    if lone := [e for e, found in paired.items() if not found and e not in whole | twins]:
        name = conn.execute("SELECT section, name FROM road_edge WHERE edge_id = %s", [min(lone)]).fetchone()
        assert name is not None
        raise BadSpec(
            f"closed: {name[1]} (section {name[0]}) has two carriageways, and the one beside this piece was not found. "
            "Close the whole section."
        )
    return Closed(frozenset(asked), frozenset(other - asked), tuple(sorted(beside)))


# ------------------------------------------------------------------ the graph
@dataclasses.dataclass
class Net:
    near: dict[int, list[Edge]]  # public roads and the gaps joined
    minor: dict[int, list[int]]  # {node: nodes} over forest roads, with the edges' gaps
    abroad: set[int]  # nodes from which a road goes on across the border
    ends: dict[int, int]  # {edge: one of its nodes}
    main: set[int]  # the nodes of the largest connected part
    homes: list[tuple[int, int, float, int]]  # settlement, node, residents, homes
    places: dict[str, dict[int, list[int]]]  # {kind: {node: facilities}}
    excluded: list[dict[str, Any]]


_FINGERPRINT = f"""
SELECT current_database(),
       (SELECT array_agg(register || '|' || file || '|' || imported_at ORDER BY register) FROM register_import),
       (SELECT array[count(*), sum(edge_id), sum(length_m::numeric)] FROM road_edge),
       (SELECT array[count(*), sum(building_id), sum(people::numeric)] FROM building WHERE people > 0),
       (SELECT array_agg(entity_id || type || coalesce(ST_AsText(geom), '') ORDER BY entity_id)
          FROM entity WHERE type IN ('hospital', 'fire_station') AND {existing("entity")}),
       (SELECT array[count(*), sum(entity_id)] FROM entity WHERE type IN ('settlement', 'municipality') AND geom IS NOT NULL)
"""
_FACILITIES = f"""
SELECT e.entity_id, e.type, e.attrs->>'origin', n.node
  FROM entity e LEFT JOIN LATERAL (
    SELECT CASE WHEN ST_LineLocatePoint(r.geom, e.geom) < 0.5 THEN r.src_node ELSE r.dst_node END AS node
      FROM (SELECT * FROM road_edge WHERE public_road ORDER BY geom <-> e.geom LIMIT 1) r
     WHERE ST_DWithin(e.geom::geography, r.geom::geography, {access.REACH})) n ON true
 WHERE e.type = ANY(%s) AND {existing("e")} AND (e.geom IS NULL OR GeometryType(e.geom) = 'POINT') ORDER BY 1
"""


def hospitals() -> dict[str, str]:
    """{origin: name} of the general hospitals and university centres, as the register of health care
    providers names them (SB, splošna bolnišnica, UKC). The register has others that take no emergencies:
    psychiatric ones, rehabilitation, private surgeries."""
    text = resources.files(__package__).joinpath("hospitals.csv").read_text(encoding="utf-8")
    return {r["origin"]: r["name"] for r in csv.DictReader(text.splitlines())}


def _build(conn: Conn) -> Net:
    near: dict[int, list[Edge]] = defaultdict(list)
    minor: dict[int, list[int]] = defaultdict(list)
    ends: dict[int, int] = {}
    for e, a, b, m, c, public in conn.execute(
        "SELECT edge_id, src_node, dst_node, length_m::float8, class, public_road FROM road_edge ORDER BY edge_id"
    ):
        if public:
            km = m / 1000
            minutes = km / SPEED_KMH[c] * 60
            near[a].append((b, minutes, km, e))
            near[b].append((a, minutes, km, e))
            ends[e] = a
        elif c in access.MINOR:
            minor[a].append(b)
            minor[b].append(a)
    if not near:
        raise BadSpec("The road network is not loaded.")
    for a, b in sorted(conn.execute(access._JOINS, {"gap": access.GAP, "minor": [0]}).fetchall()):
        near[a].append((b, 0.0, 0.0, -1))
        near[b].append((a, 0.0, 0.0, -1))
    for a, b in sorted(conn.execute(access._JOINS, {"gap": access.GAP, "minor": list(access.MINOR)}).fetchall()):
        minor[a].append(b)
        minor[b].append(a)
    conn.execute(access._BORDER)
    abroad = {n for n, c in conn.execute(access._ABROAD, [access.BORDER]) if c <= access.ABROAD}
    conn.execute("DROP TABLE _border")
    homes = sorted((s, n, float(p), int(h)) for s, n, p, h in conn.execute(access.HOMES))

    wanted = hospitals()
    places: dict[str, dict[int, list[int]]] = {k: defaultdict(list) for k in KINDS}
    lost: dict[str, int] = defaultdict(int)
    for entity_id, kind, origin, node in conn.execute(_FACILITIES, [list(KINDS)]):
        if kind == "hospital" and wanted.pop(origin, None) is None:
            continue
        if node is None:
            lost[kind] += 1
        else:
            places[kind][node].append(entity_id)
    if empty := [k for k in KINDS if not places[k]]:
        raise BadSpec(f"No {empty[0].replace('_', ' ')} is known on the road network.")
    excluded = [{"code": "facility_without_road", "type": k, "n": n} for k, n in sorted(lost.items())]
    if wanted:
        excluded.append({"code": "hospital_not_in_register", "type": "hospital", "n": len(wanted)})
    return Net(near, minor, abroad, ends, _largest(near), homes, places, excluded)


def _largest(near: dict[int, list[Edge]], closed: Collection[int] = ()) -> set[int]:
    seen: set[int] = set()
    best: set[int] = set()
    for start in near:
        if start in seen:
            continue
        part, todo = {start}, [start]
        while todo:
            for other, _t, _km, edge in near[todo.pop()]:
                if other not in part and edge not in closed:
                    part.add(other)
                    todo.append(other)
        seen |= part
        if len(part) > len(best):
            best = part
    return best


_kept: tuple[Any, Net] | None = None


def _net(conn: Conn) -> Net:
    """The graph with the homes on it; the one kept, as long as nothing behind it has changed."""
    global _kept
    now = conn.execute(_FINGERPRINT).fetchone()
    if _kept is None or _kept[0] != now:
        _kept = None  # not two of them in memory
        _kept = (now, _build(conn))
    return _kept[1]


Way = tuple[float, float, int]  # minutes, km, the facility


def ways(near: dict[int, list[Edge]], places: dict[int, list[int]], closed: Collection[int] = ()) -> dict[int, Way]:
    """{node: the quickest way to the nearest facility}. Of ways that take equally long the shorter one
    counts, then the facility with the smaller id: the same input gives the same answer."""
    out: dict[int, Way] = {}
    queue = [(0.0, 0.0, min(ids), node) for node, ids in places.items()]
    heapq.heapify(queue)
    while queue:
        minutes, km, facility, node = heapq.heappop(queue)
        if node in out:
            continue
        out[node] = (minutes, km, facility)
        for other, t, length, edge in near.get(node, ()):
            if other not in out and edge not in closed:
                heapq.heappush(queue, (minutes + t, km + length, facility, other))
    return out


def _over(net: Net, start: Iterable[int], closed: Collection[int], abroad: bool, minor: bool) -> set[int]:
    """The nodes that hang together with ``start`` when roads abroad or forest roads may be taken too."""
    seen, todo = set(start), list(start)
    out_there = False
    while todo:
        node = todo.pop()
        beyond = [o for o, _t, _k, e in net.near.get(node, ()) if e not in closed]
        if minor:
            beyond += net.minor.get(node, ())
        if abroad and not out_there and node in net.abroad:
            out_there = True
            beyond += net.abroad
        for other in beyond:
            if other not in seen:
                seen.add(other)
                todo.append(other)
    return seen


def apart(net: Net, closed: Collection[int]) -> list[int]:
    """The facilities that the closure itself takes off the network: what the result says of the ways to them
    comes from that, and not from a road on the way."""
    left = _largest(net.near, closed)
    return sorted(
        f for places in net.places.values() for n, ids in places.items() if n in net.main and n not in left for f in ids
    )


# ------------------------------------------------------------------ the result
_ROADS = """
SELECT r.section, min(r.name), r.class, bool_or(r.edge_id = ANY(%(asked)s)), sum(r.length_m::float8) / 1000,
       ST_AsBinary(ST_Multi(ST_CollectionExtract(ST_LineMerge(ST_Collect(r.geom ORDER BY r.edge_id)), 2)))
  FROM road_edge r WHERE r.edge_id = ANY(%(all)s) GROUP BY r.section, r.class ORDER BY r.class, r.section
"""
_POINTS = "SELECT entity_id, ST_AsBinary(ST_PointOnSurface(geom)) FROM entity WHERE entity_id = ANY(%s)"
_NAMES = """
SELECT entity_id, type, coalesce(nullif(name, ''), '-'), attrs->>'origin' FROM entity
 WHERE entity_id = ANY(%s) ORDER BY type DESC, name, entity_id
"""
_SOURCES = ("gurs_kgi", "gurs_kn", "census_grid", "zzzs_rizddz", "gurs_rpe", "osm")
_REGISTERS = """
SELECT register, file, rows FROM register_import
 WHERE register IN ('gurs_kgi:roads', 'gurs_kn:buildings', 'zzzs_rizddz:health', 'osm:stations')
    OR split_part(register, ':', 1) = 'census_grid' ORDER BY register
"""


def _told(people: float) -> str:
    n = PEOPLE_TO * round(people / PEOPLE_TO)
    return f"{n}" if people >= FEW else f"< {FEW}"


def _middle(pairs: list[tuple[float, float]], share: float) -> float:
    """The value below which ``share`` of the weight lies. ``pairs``: value, weight."""
    pairs = sorted(pairs)
    goal, run = share * sum(w for _v, w in pairs), 0.0
    for value, w in pairs:
        run += w
        if run >= goal:
            return value
    return pairs[-1][0]


def compare(net: Net, closed: Collection[int]) -> tuple[list[Row], dict[str, float], bool]:
    """(the rows per settlement and for all, {kind: residents without a way before}, whether some of those
    without a way might have one abroad or over a forest road)."""
    rows: list[Row] = []
    before: dict[str, float] = {}
    for kind in KINDS:
        places = net.places[kind]
        old, new = ways(net.near, places), ways(net.near, places, closed)
        none = 0.0
        lost: dict[int, list[tuple[int, float]]] = defaultdict(list)
        longer: dict[int, list[tuple[Way, Way, float, int]]] = defaultdict(list)
        had: dict[int, float] = defaultdict(float)
        for settlement, node, people, homes in net.homes:
            if node not in old:
                none += people
                continue
            had[settlement] += people
            if node not in new:
                lost[settlement].append((node, people))
            elif new[node][0] - old[node][0] >= LONGER_MIN:
                longer[settlement].append((old[node], new[node], people, homes))
        before[kind] = none
        round_ = {}
        if lost:
            round_ = {
                "abroad": _over(net, places, closed, abroad=True, minor=False),
                "forest_road": _over(net, places, closed, abroad=False, minor=True),
            }
        for settlement, there in sorted(lost.items()):
            people = sum(p for _n, p in there)
            perhaps = [how for how, on in round_.items() if sum(p for n, p in there if n in on) >= 0.5 * people]
            attrs = {"perhaps": perhaps} if perhaps else {}
            rows.append(Row(f"people_no_way_{kind}", people, settlement, attrs))
            if kind == MAIN and people >= access.SHARE * had[settlement]:
                rows.append(Row("settlements_no_access", 1, settlement, attrs))
        everybody = []
        for settlement, moved in sorted(longer.items()):
            people = sum(p for *_x, p, _h in moved)
            rows.append(Row(f"people_longer_way_{kind}", people, settlement))
            everybody += [(b[0] - a[0], p) for a, b, p, _h in moved]
            if people < FEW or sum(h for *_x, h in moved) < HOMES:
                continue  # that would be the way of a single house

            def mean(which: int, what: int, moved: Any = moved, people: float = people) -> float:
                return float(sum(m[which][what] * m[2] for m in moved) / people)

            def usual(which: int, moved: Any = moved) -> int:
                count: dict[int, float] = defaultdict(float)
                for m in moved:
                    count[m[which][2]] += m[2]
                return min(count, key=lambda f: (-count[f], f))

            t0, t1, k0, k1 = mean(0, 0), mean(1, 0), mean(0, 1), mean(1, 1)
            told = {
                "facility": kind,
                "minutes_before": round(t0),
                "minutes_after": round(t1),
                "km_before": round(k0, 1),
                "km_after": round(k1, 1),
                "nearest_before": usual(0),
                "nearest_after": usual(1),
            }
            rows.append(Row("detour_min", round(t1) - round(t0), settlement, told))
        weight = sum(p for _d, p in everybody)
        if weight >= FEW and any(r.indicator == "detour_min" and r.attrs["facility"] == kind for r in rows):
            half, tenth = (round(_middle(everybody, q)) for q in (0.5, 0.9))
            rows.append(Row("detour_min", half, None, {"facility": kind, "all": True, "p90": tenth}))
    rows.append(Row("people_no_way_before", before[MAIN]))
    return rows, before, any(r.attrs.get("perhaps") for r in rows)


class RoadClosure:
    code = "road_closure"
    version = "1"
    claim = "computed"
    experimental = True
    name_en = "Roads are closed: whose way to a hospital or a fire station gets longer or is lost"
    name_sl = "Zaprte ceste: komu se pot do bolnišnice ali gasilskega doma podaljša ali prekine"
    spec_model: type[BaseModel] = RoadClosureSpec

    def check(self, conn: Conn, spec: RoadClosureSpec) -> None:
        resolve(conn, spec)

    def run(self, conn: Conn, spec: RoadClosureSpec, base_time: dt.datetime) -> Outcome:
        shut = resolve(conn, spec)
        net = _net(conn)
        closed = shut.asked | shut.other
        if off := sorted(e for e in shut.asked if net.ends[e] not in net.main):
            name = conn.execute("SELECT section, name FROM road_edge WHERE edge_id = %s", [off[0]]).fetchone()
            assert name is not None
            raise BadSpec(
                f"closed: {name[1] or 'a road'} (section {name[0]}) is not connected with the road network, so nothing "
                "can be computed for it."
            )
        rows, before, perhaps = compare(net, closed)
        roads = []
        for section, name, class_, asked, km, wkb in conn.execute(
            _ROADS, {"asked": sorted(shut.asked), "all": sorted(closed)}
        ):
            attrs = {"section": section, "name": name, "class": class_, "asked": asked}
            rows.append(Row("road_km_closed", round(km, 3), attrs=attrs, wkb=bytes(wkb)))
            roads.append({"section": section, "name": name or "", "km": round(km, 1)})
        general = hospitals()
        off_road = [
            {"entity_id": i, "type": kind, "name": general.get(origin, name)}
            for i, kind, name, origin in conn.execute(_NAMES, [apart(net, closed)])
        ]
        about = sorted(
            {r.entity_id for r in rows if r.entity_id and r.indicator in ("detour_min", "settlements_no_access")}
        )
        points = {i: bytes(w) for i, w in conn.execute(_POINTS, [about]) if w is not None}
        for r in rows:
            if r.indicator in ("detour_min", "settlements_no_access") and r.entity_id:
                r.wkb = points.get(r.entity_id)

        year = (conn.execute("SELECT max(year) FROM pop_grid").fetchone() or [None])[0]
        inputs = {
            "sources": list(_SOURCES),
            "registers": [dict(zip(("register", "file", "rows"), r, strict=True)) for r in conn.execute(_REGISTERS)],
            "population_year": year,
            "speeds_kmh": {CLASSES[c]: v for c, v in SPEED_KMH.items()},
            "hospitals": sorted(general.values()),
            "roads_closed": roads,
            "facilities_apart": off_road,
        }
        limits = [
            *common_limits(base_time, dt.datetime.now(dt.UTC), net.excluded),
            *_limits(shut, before, perhaps, [f["name"] for f in off_road]),
            pop_estimate(year),
        ]
        tiles = (
            "road_km_closed",
            "settlements_no_access",
            *(f"people_{x}_{k}" for k in KINDS for x in ("no_way", "longer_way")),
        )
        return Outcome(rows, limits, inputs, net.excluded, tiles, people_to=PEOPLE_TO)


def _limits(shut: Closed, before: dict[str, float], perhaps: bool, off_road: list[str]) -> list[dict[str, str]]:
    out = [
        limit(
            "L-ACC-NETWORK",
            "Computed on the network of public roads as the cadastre of public infrastructure has it. Roads that are "
            "missing there are not used, so a place can look cut off that is not. The cadastre does not say which roads "
            "are one-way.",
            "Izračunano na omrežju javnih cest, kot je v katastru gospodarske javne infrastrukture. Cest, ki jih tam ni, "
            "izračun ne upošteva, zato je lahko kot odrezan prikazan kraj, ki to ni. Kataster ne pove, katere ceste so "
            "enosmerne.",
        ),
        limit(
            "L-ACC-SPEED",
            "The minutes are approximate. They rest on one assumed speed for each class of road, listed with the "
            "result, on an empty road. Emergency vehicles, queues and weather are not taken into account.",
            "Minute so približne. Temeljijo na eni predpostavljeni hitrosti za vsako kategorijo ceste, navedeni ob "
            "rezultatu, in na prazni cesti. Intervencijska vozila, zastoji in vreme niso upoštevani.",
        ),
        limit(
            "L-ACC-NO-REROUTE",
            "Diverted traffic is not modelled; real detours over small roads are slower than shown.",
            "Preusmerjeni promet ni modeliran; dejanski obvozi po manjših cestah so počasnejši od prikazanih.",
        ),
        limit(
            "L-ACC-JUNCTION",
            "A road is taken as closed from one junction to the next. Homes along the closed part are counted at its "
            "nearer end.",
            "Cesta velja za zaprto od enega križišča do naslednjega. Domovi ob zaprtem delu so šteti na njegovem "
            "bližnjem koncu.",
        ),
        limit(
            "L-ACC-NEAREST",
            "The nearest facility by road is used: of the hospitals only the general ones and the two university "
            "centres. Which hospital takes a patient, and which firefighters are called, is decided otherwise.",
            "Upoštevan je po cesti najbližji objekt, med bolnišnicami le splošne in oba univerzitetna klinična centra. "
            "Katera bolnišnica sprejme bolnika in kateri gasilci so poklicani, se določa drugače.",
        ),
        limit(
            "L-OSM",
            "Fire stations come from OpenStreetMap and may be missing, out of date or slightly misplaced.",
            "Gasilski domovi so iz OpenStreetMap; lahko manjkajo, so zastareli ali nekoliko zamaknjeni.",
        ),
    ]
    if off_road:
        some = "; ".join(off_road[:5]) + (f" (+{len(off_road) - 5})" if len(off_road) > 5 else "")
        out.append(
            limit(
                "L-ACC-FACILITY",
                f"The closure leaves a hospital or a fire station itself without a way to the rest of the network: {some}. "
                "Longer and lost ways can come from that alone. Each stands at the junction nearest to it; a drive that "
                "the cadastre does not have may still be open.",
                f"Zaradi zapore je brez povezave s preostalim omrežjem sama bolnišnica ali gasilski dom: {some}. Daljše in "
                "prekinjene poti so lahko samo posledica tega. Vsak objekt je postavljen na najbližje križišče; dovoz, ki "
                "ga v katastru ni, je lahko še odprt.",
            )
        )
    if any(before.values()):
        h, f = (_told(before[k]) for k in KINDS)
        out.append(
            limit(
                "L-ACC-BEFORE",
                f"Already without the closure the network as known has no way to a hospital for some residents ({h}) and "
                f"none to a fire station for some ({f}). These are gaps in the data; they are not counted as cut off.",
                f"Že brez zapore na znanem omrežju nekateri prebivalci nimajo poti do bolnišnice ({h}) oziroma do "
                f"gasilskega doma ({f}). To so vrzeli v podatkih; med odrezane niso šteti.",
            )
        )
    if shut.other:
        out.append(
            limit(
                "L-ACC-CARRIAGEWAYS",
                "The road has separate carriageways. Both are closed, also where only one was named.",
                "Cesta ima ločeni smerni vozišči. Zaprti sta obe, tudi če je bilo navedeno le eno.",
            )
        )
    if shut.beside:
        some = "; ".join(shut.beside[:5]) + (" …" if len(shut.beside) > 5 else "")
        out.append(
            limit(
                "L-ACC-BESIDE",
                f"A road of the same class runs right beside a closed one and stays open: {some}. If it is the other "
                "direction of the same road, close it as well.",
                f"Tik ob zaprti cesti poteka cesta iste kategorije, ki ostaja odprta: {some}. Če je to druga smer iste "
                "ceste, zaprite tudi njo.",
            )
        )
    if perhaps:
        out.append(
            limit(
                "L-ACC-PERHAPS",
                "Some places without a way may have one over forest roads or through the neighbouring country. They are "
                "marked; whether such a road can be driven is not known.",
                "Nekateri kraji brez poti jo morda imajo po gozdnih cestah ali čez sosednjo državo. Označeni so; ali je "
                "taka cesta prevozna, ni znano.",
            )
        )
    return out


# ------------------------------------------------------------------ finding a road by its name
_FIND = f"""
SELECT 'section' AS kind, section, NULL::bigint AS entity_id, min(name) AS name, min(class) AS class,
       round((sum(length_m) / 1000)::numeric, 1)::float8 AS km,
       (SELECT m.name FROM entity m WHERE m.type = 'municipality' AND ST_Intersects(m.geom, ST_StartPoint((array_agg(r.geom ORDER BY edge_id))[1]))
         ORDER BY m.entity_id LIMIT 1) AS municipality
  FROM road_edge r WHERE public_road AND section ~ '^[0-9A-Za-z]{{4,12}}$' AND (name ILIKE %(q)s OR section = %(exact)s) GROUP BY section
UNION ALL
SELECT e.type, NULL, e.entity_id, e.name, (e.attrs->'register'->>'road_class')::int, round((ST_Length(e.geom::geography) / 1000)::numeric, 1)::float8,
       (SELECT m.name FROM entity m WHERE m.type = 'municipality' AND ST_Intersects(m.geom, ST_PointOnSurface(e.geom)) ORDER BY m.entity_id LIMIT 1)
  FROM entity e WHERE e.type IN ('bridge', 'tunnel') AND e.name ILIKE %(q)s AND e.access_class = 'public'
   AND (e.attrs->'register'->>'road_class')::int BETWEEN {min(SPEED_KMH)} AND {max(SPEED_KMH)}
 ORDER BY class, name, section, entity_id LIMIT %(limit)s
"""


def find(conn: Conn, text: str, limit: int) -> list[dict[str, Any]]:
    """Sections, bridges and tunnels whose name holds ``text``, or the section of that number; important roads first."""
    q = "%" + re.sub(r"([\\%_])", r"\\\1", text) + "%"
    keys = ("kind", "section", "entity_id", "name", "class", "km", "municipality")
    return [
        {**dict(zip(keys, r, strict=True)), "road": CLASSES.get(r[4], "")}
        for r in conn.execute(_FIND, {"q": q, "exact": text, "limit": limit})
    ]
