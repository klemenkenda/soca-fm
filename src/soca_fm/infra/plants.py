"""Power plants, airfields and substations that the cadastre lacks (D-144, D-147): a table first, then OpenStreetMap.

``places.csv``
    a table kept by hand. ``source`` says whose facts the name and the power are: ``seng`` (Soške elektrarne Nova
    Gorica, https://www.seng.si) and ``sel`` (Savske elektrarne Ljubljana, https://www.sel.si), both read on 2026-12-22;
    neither states a licence, so only facts are taken: name, kind, power, position. ``entsoe``: the power is the sum of the
    units that produce, as ENTSO-E's outages give it (D-166). ``position`` is ``seng``, ``wikidata`` (CC0) or
    ``plants_live`` (the place of the plant's own feed). ``entity`` is the ``attrs.origin`` of a place that is here already and lacks only a position.
    The substations are of OpenStreetMap (``osm``, position ``osm``: ODbL), so their origin is ``osm:<id>`` as below.
    ``voltage_kv`` decides which lines are tied to them; ``likely`` is one at which the cadastre has no line.
``raw/osm/files/power_<yyyymmdd>.jsonl``
    what volunteers drew (connector ``osm``, product ``power``): ``ODbL``, so everything made of it has the origin
    ``osm:<id>`` and can be left out. Taken are plants of the ``KINDS``, whatever their size, and airfields, in Slovenia;
    not emergency generators (diesel), what gives only heat, or what is disused.

**Types.** ``power_plant`` and ``airport`` are critical: they count in the hazard views and the supply areas. A plant under
``LARGE`` MW, or of unknown power, is a ``small_power_plant`` and an airfield without scheduled traffic an ``airfield``;
neither is critical, or a thousand roofs would drown the counts of critical places in a flood zone.

**One plant.** Objects of one kind closer than ``JOIN`` metres are one plant (the roofs of a farm, the turbines of a park).
What lies within ``NEAR`` metres of a plant of the same kind from a better source is that plant.

**Power (D-166).** Such a plant gets the power that OpenStreetMap has for it as ``attrs.power`` = {mw, source, code}, beside
its register and not in it: the import of a register writes that anew. The register's own power goes before it, always.

**What is gone.** An object that two files in a row lack is ended, not deleted (``store.existing``, D-194); one for which a
better source now has the plant is ended at once.

**Names.** One without a name is called after its settlement, with a number when there are several; an existing one keeps its
name. A small plant is often called after the family that owns it: its name is kept only when it begins with the name of
a settlement or a watercourse within ``AROUND`` metres, or when it is that of a company, a public body or a plant of the
table. A name with a sole trader's in it is dropped. A plant that is here and has a name that is not kept gets the other one.
"""

from __future__ import annotations

import csv
import functools
import itertools
import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.store.existing import day_of, existing, refuse_partial, settle

from . import utilities

Conn = psycopg.Connection[Any]
log = logging.getLogger(__name__)
TABLE = Path(__file__).with_name("places.csv")
SCHEME = "places"  # code: the name in places.csv
SCHEME_OSM = "osm_power"  # code: the id of every object the plant consists of
REGISTER = "osm:power"
LARGE = 10  # MW
SRID = 3794
KINDS = {
    "solar": "Sončna elektrarna",
    "hydro": "Mala hidroelektrarna",
    "wind": "Vetrna elektrarna",
    "biogas": "Bioplinarna",
    "biomass": "Elektrarna na biomaso",
    "gas": "Plinska elektrarna",
    "waste": "Elektrarna na odpadke",
    "airfield": "Vzletišče",
}
JOIN = {"solar": 40, "hydro": 150, "wind": 300, "airfield": 500}  # metres; the others JOIN_OTHER
JOIN_OTHER = 150
NEAR = {"solar": 100, "hydro": 400, "airfield": 1500}
AROUND = 5000
NAMESAKE = 3000  # an owner's plant of the same name this near is the same
NEAR_OTHER = 1000  # a boiler house of a large thermal plant
PUBLISHERS = {
    "seng": ("Soške elektrarne Nova Gorica", "https://www.seng.si"),
    "sel": ("Savske elektrarne Ljubljana", "https://www.sel.si"),
    "entsoe": ("ENTSO-E Transparency Platform", "https://transparency.entsoe.eu"),
}
_TRADER = re.compile(r"\bs\.\s?p\b", re.I)
# what only a company, a public body or a building for all has in its name
_NOBODYS = re.compile(
    r"\bd\.?\s?o\.?\s?o\b|\bd\.\s?d\b|\bk\.\s?d\b|\bz\.\s?o\.\s?o\b|\bz\.\s?b\.\s?o\b"
    # whole words: "Šolar" and "Javnik" are surnames
    r"|\b(občin[ae]|občinsk\w+|šol[ae]|vrtec|vrtca|zavod|zadrug[ae]|komunal[ae]|komunalno|javn[aio]|gasilsk\w+|bolnišnic[ae]"
    r"|univerz[ae]|inštitut|letališč[ea]|avtocest[ae]|odlagališč[ea]|čistiln[ae]|toplarn[ae]|industrijsk\w+|elektro|holding"
    r"|muzej|knjižnic[ae]|zdravstven[io]|športn\w+|oš|pgd|čn|ccn)\b",
    re.I,
)
_PREFIX = re.compile(
    r"^(m\.?\s?he|m?he|m?ve|se|sfve|m\.?\s?fe|(mala )?hidroelektrarna|((mala )?sončna|vetrna) elektrarna|bioplinarna|bioplinska elektrarna)\b\.?\s*",
    re.I,
)
# a name that says no more than what it is
_GENERIC = re.compile(
    r"(hydro power station|hidroelektrarna|m?he|sončna elektrarna|električna centrala( i+)?|toplarna|kotlovnica)?", re.I
)


def kind(tags: dict[str, str]) -> str | None:
    """The kind of plant, or None when it is not taken."""
    if any(tags.get(k, "no") != "no" for k in ("disused", "abandoned")):
        return None
    if "aeroway" in tags:
        return "airfield"
    source = tags.get("plant:source") or tags.get("generator:source") or ""
    method = tags.get("plant:method") or tags.get("generator:method") or ""
    if method == "thermal" or tags.get("generator:type") == "boiler":
        return None
    if "plant:output:heat" in tags and "plant:output:electricity" not in tags:
        return None
    if method == "photovoltaic" or tags.get("generator:type") == "solar_photovoltaic_panel":
        return "solar"
    return source if source in KINDS else None


def megawatts(tags: dict[str, str]) -> float | None:
    text = tags.get("plant:output:electricity") or tags.get("generator:output:electricity") or ""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*([kM])Wp?\s*", text)
    return round(float(m[1].replace(",", ".")) / (1000 if m[2] == "k" else 1), 6) if m else None


def metres(lon: float, lat: float, x: float, y: float) -> float:
    return math.hypot((lon - x) * math.cos(math.radians(lat)), lat - y) * 111_200


def bare(name: str) -> str:
    """A plant's name without the word for what it is: "MHE Log" and "HE Log" are both "log"."""
    return _PREFIX.sub("", name).strip().lower()


@functools.cache
def _in_table() -> frozenset[str]:
    with TABLE.open(encoding="utf-8", newline="") as f:
        return frozenset(
            bare(r["name"]) for r in csv.DictReader(f) if r["type"] in ("power_plant", "small_power_plant")
        )


def own_name(name: str | None, what: str, places: set[str]) -> str | None:
    """The name when it is one, and not a person's."""
    name = " ".join((name or "").split())
    if _TRADER.search(name) or _GENERIC.fullmatch(name):
        return None
    if what != "airfield" and name and not _NOBODYS.search(name) and bare(name) not in _in_table():
        words = bare(name).split()
        if not any(" ".join(words[:n]) in places for n in range(1, len(words) + 1)):
            return None
    if what == "airfield" and name and not re.search(r"letali[sš]|vzleti[sš]|airstrip", name, re.I):
        name = f"{KINDS[what]} {name}"
    return name or None


_MUNICIPALITY = """(SELECT m.entity_id FROM entity m WHERE m.type = 'municipality' AND ST_Intersects(m.geom, {g})
                     ORDER BY m.entity_id LIMIT 1)"""
_POINT = "ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)"
_SAME = "e.type = %(type)s AND e.name = %(name)s AND ST_Equals(e.geom, {g}) AND e.attrs @> %(attrs)s"


def owners(conn: Conn, rows: list[dict[str, str]] | None = None) -> dict[str, int]:
    """The places of the table. Returns how many are new or changed."""
    if rows is None:
        with TABLE.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    done: Counter[str] = Counter()
    for r in rows:
        register: dict[str, Any] = {"source": r["source"] or r["position"], "position": r["position"]}
        if r["kind"]:
            register["kind"] = r["kind"]
        if r["power_mw"]:
            register["power_mw"] = float(r["power_mw"])
        if r["source"] in PUBLISHERS:
            register["publisher"], register["url"] = PUBLISHERS[r["source"]]
        attrs: dict[str, Any] = {"register": register}
        if r.get("voltage_kv"):
            register["voltage_kv"] = [int(v) for v in r["voltage_kv"].split()]
        if r.get("likely"):
            register["likely"] = True
        if r.get("osm"):
            register["code"] = r["osm"]
            attrs["origin"] = f"osm:{r['osm']}"
        elif not r["entity"]:
            attrs["origin"] = f"places:{r['name']}"
        p = {
            "type": r["type"],
            "name": r["name"],
            "lon": float(r["lon"]),
            "lat": float(r["lat"]),
            "attrs": Jsonb(attrs),
        }
        if r["entity"]:
            found = conn.execute(
                "SELECT min(entity_id) FROM entity WHERE type = %s AND attrs->>'origin' = %s", [r["type"], r["entity"]]
            ).fetchone()
        else:
            found = conn.execute(
                "SELECT min(entity_id) FROM entity_xref WHERE scheme = %s AND code = %s", [SCHEME, r["name"]]
            ).fetchone()
        eid = found[0] if found else None
        if eid is None and r["entity"]:
            done["not_here"] += 1  # `infra eic` makes it
            continue
        if eid is None:
            made = conn.execute(
                f"""INSERT INTO entity (type, name, geom, geom_quality, access_class, parent_id, attrs)
                    SELECT %(type)s, %(name)s, {_POINT}, 'exact', 'public', {_MUNICIPALITY.format(g=_POINT)}, %(attrs)s
                    RETURNING entity_id""",
                p,
            ).fetchone()
            assert made is not None
            conn.execute(
                "INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, %s, %s)", [made[0], SCHEME, r["name"]]
            )
            done["new"] += 1
        else:
            done["changed"] += conn.execute(
                f"""UPDATE entity e SET type = %(type)s, name = %(name)s, geom = {_POINT}, geom_quality = 'exact',
                           parent_id = coalesce({_MUNICIPALITY.format(g=_POINT)}, e.parent_id), attrs = e.attrs || %(attrs)s
                     WHERE e.entity_id = %(eid)s AND NOT coalesce((e.attrs->>'locked')::boolean, false)
                       AND (e.geom IS NULL OR NOT ({_SAME.format(g=_POINT)}))""",
                p | {"eid": eid},
            ).rowcount
    done["places"] = len(rows)
    return dict(done)


_STAGE = """
CREATE TEMP TABLE _pl (code text PRIMARY KEY, kind text, plant boolean, name text, power_mw float8, pt geometry, area geometry,
                       grp text) ON COMMIT DROP
"""
_GROUP = """
UPDATE _pl p SET grp = g.first FROM (
  SELECT code, min(code) OVER (PARTITION BY kind, c) AS first FROM (
    SELECT code, kind, ST_ClusterDBSCAN(area, %(m)s, 1) OVER () AS c FROM _pl WHERE kind = %(kind)s) x) g
 WHERE g.code = p.code
"""
# of each group the object that stands for it: a whole plant, one with a name, the largest; then where it is
_PLANTS = """
SELECT DISTINCT ON (p.grp) p.grp, p.code, p.kind, (SELECT array_agg(o.code ORDER BY o.code) FROM _pl o WHERE o.grp = p.grp),
       (SELECT array_agg(o.name ORDER BY o.plant DESC, o.code) FROM _pl o WHERE o.grp = p.grp AND o.name IS NOT NULL),
       p.power_mw, p.plant, ST_X(p.pt), ST_Y(p.pt), m.entity_id, s.name,
       CASE WHEN p.kind <> 'airfield' THEN (SELECT array_agg(DISTINCT lower(n.name)) FROM entity n
          WHERE n.type IN ('settlement', 'watercourse') AND n.geom && ST_Expand(p.pt, 0.08)
            AND ST_DWithin(n.geom::geography, p.pt::geography, %(around)s)) END
  FROM _pl p JOIN entity m ON m.type = 'municipality' AND ST_Intersects(m.geom, p.pt)
  LEFT JOIN entity s ON s.type = 'settlement' AND ST_Intersects(s.geom, p.pt)
 ORDER BY p.grp, p.plant DESC, p.name IS NULL, ST_Area(p.area) DESC, p.code
"""
# what a better source has: the plants and airports that are not of this file, with their kind
_BETTER = f"""
SELECT DISTINCT p.grp FROM _pl p JOIN entity e ON e.geom IS NOT NULL AND e.attrs->>'origin' NOT LIKE 'osm:%%'
   AND ((p.kind = 'airfield' AND e.type IN ('airport', 'airfield'))
     OR (p.kind <> 'airfield' AND e.type IN ('power_plant', 'small_power_plant')
         AND coalesce(e.attrs->'register'->>'kind', e.attrs->>'kind', 'hydro') = ANY(%(kinds)s)))
   AND ST_DWithin(ST_Transform(e.geom, {SRID}), p.area, %(m)s)
 WHERE p.kind = %(kind)s
"""
# the power of a plant drawn as a whole for the plant of a better source, when each is the other's nearest of its kind
_POWER = f"""
WITH near AS (
  SELECT e.entity_id, p.code, p.power_mw, e.attrs->'register' ? 'power_mw' AS own,
         ST_Distance(ST_Transform(e.geom, {SRID}), ST_Transform(p.pt, {SRID})) AS d
    FROM entity e JOIN _pl p ON p.plant AND p.kind = e.attrs->'register'->>'kind'
     AND ST_DWithin(ST_Transform(e.geom, {SRID}), p.area, coalesce((%(near)s::jsonb->>p.kind)::float8, %(other)s))
   WHERE e.type IN ('power_plant', 'small_power_plant') AND e.attrs->>'origin' NOT LIKE 'osm:%%'),
ranked AS (
  SELECT *, row_number() OVER (PARTITION BY entity_id ORDER BY d, code) AS a,
            row_number() OVER (PARTITION BY code ORDER BY d, entity_id) AS b FROM near),
want AS (
  SELECT e.entity_id, r.entity_id IS NOT NULL AS has,
         jsonb_build_object('mw', r.power_mw, 'source', 'osm', 'code', r.code) AS power
    FROM entity e LEFT JOIN ranked r ON r.entity_id = e.entity_id AND r.a = 1 AND r.b = 1
     AND r.power_mw IS NOT NULL AND NOT r.own
   WHERE e.type IN ('power_plant', 'small_power_plant') AND e.attrs->>'origin' NOT LIKE 'osm:%%')
UPDATE entity e SET attrs = CASE WHEN w.has THEN e.attrs || jsonb_build_object('power', w.power) ELSE e.attrs - 'power' END
  FROM want w
 WHERE w.entity_id = e.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND e.attrs->'power' IS DISTINCT FROM CASE WHEN w.has THEN w.power END
"""


def read(path: Path) -> list[tuple[Any, ...]]:
    """(code, kind, whether a whole plant, name, MW, lon, lat, reach) of what is taken."""
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            what = kind(r["tags"])
            if what:
                tags = r["tags"]
                whole = tags.get("power") == "plant" or tags.get("aeroway") == "aerodrome"
                out.append((r["id"], what, whole, tags.get("name"), megawatts(tags), r["lon"], r["lat"], r["reach"]))
    return out


def load(conn: Conn, path: Path, again: bool = False) -> dict[str, Any]:
    """Write the plants and airfields of one file. The caller's transaction decides when it is final."""
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == path.name and not again:
        return {"file": path.name, "skipped": True}
    rows = read(path)
    conn.execute(_STAGE)
    with conn.cursor() as cur:
        cur.executemany(
            f"""INSERT INTO _pl (code, kind, plant, name, power_mw, pt, area)
                SELECT v.*, ST_Buffer(ST_Transform(v.pt, {SRID}), greatest(%s::float8, 1), 4)
                  FROM (SELECT %s::text, %s::text, %s::boolean, %s::text, %s::float8,
                               ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS pt) v""",
            [(r[7], *r[:7]) for r in rows],
        )
    better: set[str] = set()
    for what in KINDS:
        conn.execute(_GROUP, {"kind": what, "m": JOIN.get(what, JOIN_OTHER)})
        kinds = [what] if what in ("solar", "hydro", "wind") else [what, "thermal"]
        near = {"kind": what, "kinds": kinds, "m": NEAR.get(what, NEAR_OTHER)}
        better |= {g for (g,) in conn.execute(_BETTER, near)}
    counts: Counter[str] = Counter()
    counts["power_passed_on"] = conn.execute(_POWER, {"near": json.dumps(NEAR), "other": NEAR_OTHER}).rowcount
    known = {
        bare(n): (x, y)
        for n, x, y in conn.execute(
            """SELECT name, ST_X(geom), ST_Y(geom) FROM entity
                WHERE type IN ('power_plant', 'small_power_plant') AND attrs->>'origin' LIKE 'places:%%'"""
        )
    }
    codes = dict(conn.execute("SELECT code, entity_id FROM entity_xref WHERE scheme = %s", [SCHEME_OSM]).fetchall())
    names = dict(
        conn.execute(
            "SELECT entity_id, name FROM entity WHERE entity_id IN (SELECT entity_id FROM entity_xref WHERE scheme = %s)",
            [SCHEME_OSM],
        ).fetchall()
    )
    there = dict(
        conn.execute(
            f"SELECT e.entity_id, e.type FROM entity e WHERE e.entity_id = ANY(%s) AND {existing('e')}", [list(names)]
        ).fetchall()
    )
    plants, seen = [], set()
    for grp, code, what, members, given, power, whole, lon, lat, parent, settlement, around in conn.execute(
        _PLANTS, {"around": AROUND}
    ).fetchall():
        name = next((n for n in (own_name(x, what, set(around or [])) for x in given or []) if n), None)
        same = [known[bare(n)] for n in given or [] if what == "hydro" and bare(n) in known]
        if grp in better or any(metres(lon, lat, x, y) < NAMESAKE for x, y in same):
            continue
        eid = next((codes[m] for m in members if m in codes and codes[m] not in seen), None)
        seen.add(eid)
        base = name or (f"{KINDS[what]} {settlement}" if settlement else KINDS[what])
        mw = power if whole or len(members) == 1 else None
        plants.append((code, what, members, base, name is not None, mw, lon, lat, parent, eid))
    lost = set(names) - seen
    refuse_partial(path.name, ((etype, i in lost) for i, etype in there.items()))
    drawn = {codes[c] for (c,) in conn.execute("SELECT code FROM _pl") if c in codes}
    counts.update(
        settle(conn, log, day_of(path.name), {i for i in seen if i is not None}, lost, doubles=lost & drawn, twice=True)
    )
    # of several with one name each has a number; a plant that was here keeps its own
    used = {names[p[-1]] for p in plants if p[-1] is not None}
    several = Counter(p[3] for p in plants)
    for code, what, members, base, named, power, lon, lat, parent, eid in plants:
        old = names.get(eid)
        if old is not None and re.fullmatch(re.escape(base) + r"( \d+)?", old):
            name = old
        elif several[base] == 1 and base not in used:
            name = base
        else:
            name = next(n for n in (f"{base} {i}" for i in itertools.count(1)) if n not in used)
        used.add(name)
        etype = "airfield" if what == "airfield" else "power_plant" if (power or 0) >= LARGE else "small_power_plant"
        register: dict[str, Any] = {"source": "osm", "code": code, "named": named, "objects": len(members)}
        if what != "airfield":
            register |= {"kind": what} | ({"power_mw": power} if power else {})
        new = {"type": etype, "name": name, "lon": lon, "lat": lat, "parent": parent, "eid": eid,
             "attrs": Jsonb({"origin": f"osm:{code}", "register": register})}  # fmt: skip
        if eid is None:
            made = conn.execute(
                f"""INSERT INTO entity (type, name, geom, geom_quality, access_class, parent_id, attrs)
                    VALUES (%(type)s, %(name)s, {_POINT}, 'approximate', 'public', %(parent)s, %(attrs)s) RETURNING entity_id""",
                new,
            ).fetchone()
            assert made is not None
            eid = made[0]
            counts["new"] += 1
        else:
            counts["changed"] += conn.execute(
                f"""UPDATE entity e SET type = %(type)s, name = %(name)s, geom = {_POINT}, parent_id = %(parent)s,
                           attrs = e.attrs || %(attrs)s
                     WHERE e.entity_id = %(eid)s AND NOT coalesce((e.attrs->>'locked')::boolean, false)
                       AND NOT ({_SAME.format(g=_POINT)} AND e.parent_id IS NOT DISTINCT FROM %(parent)s)""",
                new,
            ).rowcount
            conn.execute("DELETE FROM entity_xref WHERE scheme = %s AND entity_id = %s", [SCHEME_OSM, eid])
        conn.execute(
            """INSERT INTO entity_xref (entity_id, scheme, code) SELECT %s, %s, unnest(%s::text[])
               ON CONFLICT (scheme, code) DO UPDATE SET entity_id = EXCLUDED.entity_id""",
            [eid, SCHEME_OSM, members],
        )
        counts[what] += 1
    conn.execute(
        """INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
           ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()""",
        [REGISTER, path.name, len(plants)],
    )
    conn.execute("DROP TABLE _pl")
    return {"file": path.name, "read": len(rows), "plants": len(plants), **counts}


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    """The table, then the newest file on disk. Run it after ``infra utilities`` and ``infra eic``."""
    files = sorted((data_dir / "raw" / "osm" / "files").glob("power_*.jsonl"))
    if not files:
        raise FileNotFoundError("no power file of osm on disk: run `python -m soca_fm.ingest osm power` first")
    with conn.transaction():
        return {"owners": owners(conn), "connects": utilities.connect(conn), "osm": load(conn, files[-1], again)}
