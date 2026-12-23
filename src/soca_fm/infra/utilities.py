"""Power, gas, wastewater and airports from the GURS cadastre of public infrastructure, as entities.

Input: the newest ``raw/gurs_kgi/files/<layer>_<yyyymmdd>.zip`` of the layers ``power``, ``gas``,
``sewage`` and ``airports`` (connector ``gurs_kgi``): GeoPackages of points, lines and polygons in
D96/TM and the cadastre's code lists. The cadastre holds millions of objects down to the single
pole and manhole; only these become entities:

type               what of the cadastre
substation         "razdelilna transformatorska postaja" of 110 kV or more: its name says so, or a
                   line of 110 kV or more passes within ``NEAR_LINE`` of it. Of the points only those with
                   such a name or run by a distribution company: the others are poles and manholes.
                   ``attrs.register.operators`` names the companies that run it
power_line         overhead lines of 110, 220 and 400 kV and cables of 110 kV. Sections of the same
                   name and voltage are one line; sections without a name are joined where they touch.
                   Underground "400 kV" and "220 kV" cables are left out: there are none in the
                   country, the code stands there for 0.4 kV
power_plant        areas of hydropower plants
gas_pipeline       pipelines of the transmission operator: whoever runs the border stations
gas_point          border, compressor and metering-regulation stations of the transmission operator
wastewater_plant   "čistilna naprava za komunalno odpadno vodo"
airport            "območje letališča"

One installation is many objects (a fence, a building, a switchyard), so objects of one type closer
than ``Rule.near`` are one entity; it carries the code ``gurs_gji_obj:<EID>`` of every object in it, by
which the next import finds it again. A plant or gas station another source already brought is
not made twice (``Rule.adopt``): it keeps its name and gets the register's codes.

``connects`` relations go from a line to the substations within ``END`` metres of it (of a substation whose voltages are
known, ``infra.plants``, only the lines of these), ``attrs.confidence = 'derived'``: the cadastre does not say what a line is connected to, its geometry does. The network is
the transmission grid from open data, not an operator's model.

Idempotent: a layer whose file is imported already is skipped; a second run over the same file
writes nothing.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import logging
import re
import sqlite3
import tempfile
import unicodedata
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.store import db

from .roads import fix_text, wkb

log = logging.getLogger(__name__)
SOURCE = "gurs_kgi"
SCHEME = "gurs_gji_obj"
SCHEME_ELES = "eles_line"  # the slug of the series eles:line_flow:<slug>
SRID = 3794
NEAR_LINE = 200  # metres
END = 200
MIN_LINE = 100  # metres: a shorter piece without a name is a stub inside a station
RELATIONS = "derived:gurs_kgi_power"
LAYERS = ("power", "gas", "sewage", "airports")
PARTS = {"tocke": "EID_TOCKA", "linije": "EID_LINIJA", "poligoni": "EID_POLIGON"}
Conn = psycopg.Connection[Any]


@dataclasses.dataclass(frozen=True)
class Rule:
    near: float  # metres within which objects are one installation
    fallback: str  # the name of one without a name, before its settlement's
    name: re.Pattern[str]  # what a name that names the installation looks like
    adopt: float = 0  # metres within which an entity of another source is the same thing


RULES = {
    "substation": Rule(150, "RTP", re.compile(r"\bRTP\b|\bHE\b|\d+\s*kV", re.I)),
    "power_plant": Rule(400, "MHE", re.compile(r"\bM?HE\b", re.I), adopt=1500),
    "gas_point": Rule(60, "Plinska postaja", re.compile(r"\b(R?MRP|MMRP|MP|RP|KP)\b"), adopt=3000),
    "wastewater_plant": Rule(150, "Čistilna naprava", re.compile(r"\w*ČN\b|istilna naprava", re.I)),
    "airport": Rule(1500, "Letališče", re.compile(r"letali", re.I)),
}
# who runs the grid, by registration number: the five distribution companies and the transmission operator
DISTRIBUTION = {"5227992": "Elektro Ljubljana", "5231698": "Elektro Maribor", "5223067": "Elektro Celje",
                "5229839": "Elektro Primorska", "5175348": "Elektro Gorenjska"}  # fmt: skip
OPERATORS = DISTRIBUTION | {"5427223": "ELES"}
BORDER = "Mejna merilno regulatorska postaja"
GAS_STATIONS = {BORDER: "border", "Kompresorska postaja": "compressor",
                "Merilno regulatorska postaja": "metering-regulation"}  # fmt: skip
OVERHEAD = {"Nadzemni vod - daljnovod", "Polizolirani nadzemni vod - daljnovod"}
CABLE = {"Kablovod - podzemni kabelski vod", "Kabelski nadzemni vod - daljnovod"}
VOLTAGES = {"110 kV": 110, "220 kV": 220, "400 kV": 400}
RTP = "Razdelilna transformatorska postaja"
RTP_AREA = "Območje razdelilne transformatorske postaje"
HYDRO_AREA = "območje hidroelektrarne"
# names whose č was lost on the way into the cadastre, as they occur in it
LOST = {"Berieevo": "Beričevo", "Kleee": "Kleče", "Divaea": "Divača", "Ajdovšeina": "Ajdovščina",
        "Kidrieevo": "Kidričevo", "Maveiee": "Mavčiče", "Raee": "Rače", "Tržie": "Tržič", "Zlatolie": "Zlatolič"}  # fmt: skip
# the cadastre has no name for an airport, which is then called after its settlement; these have a better known one
AIRPORTS = {"Letališče Orehova vas": "Letališče Edvarda Rusjana Maribor", "Letališče Podgora": "Letališče Novo mesto",
            "Letališče Zgornji Brnik": "Letališče Jožeta Pučnika Ljubljana"}  # fmt: skip
# the line to Croatia ends in the substation Tumbri: ELES names that, the cadastre the city
ALIAS = {"tumbri": "zagreb"}
_C1 = str.maketrans("\x8a\x9a\x8e\x9e", "ŠšŽž")  # Windows-1250 read as Latin-1
_BRACKETS = re.compile(r"\s*\([^)]*(\)|$)\s*")
_ROUTE = re.compile(r"\w[\w .]*\s*[-\u2013]\s*\w")
_GENERIC = re.compile(r"^(dv|kbv|kb|el|vod|odsek|kabel|kablovod|kabli|podzemni|nadzemni|daljnovod|kabelski|vn|sn|v|zemlji|"
                      r"kv|110|220|400|3|x|110kv|\W)+$", re.I)  # fmt: skip


@dataclasses.dataclass
class Thing:
    type: str
    eid: str
    name: str | None
    kind: str
    wkb: bytes
    voltage: int | None = None
    group: str | None = None  # lines: sections with the same key are one line
    operators: list[str] = dataclasses.field(default_factory=list)


def clean(name: str | None) -> str | None:
    """A name as it should read: undone double encodings, no empty text."""
    text = fix_text(name)
    text = text.translate(_C1) if text else None
    if text and re.match(r"m?he\b", text, re.I):
        text = re.sub(r"^m?he\b", lambda m: m[0].upper(), text, flags=re.I)
    for wrong, right in LOST.items():
        text = text.replace(wrong, right) if text else text
    return text or None


def line_name(name: str | None) -> str | None:
    """The name of the whole line a section belongs to ("Šoštanj-Podlog(SM3)" -> "Šoštanj-Podlog");
    None when the name says only what the thing is ("110 kV kablovod")."""
    text = clean(name)
    if not text or _GENERIC.match(text) or re.match(r"odsek", text, re.I) or not _ROUTE.search(text):
        return None
    whole = " ".join(_BRACKETS.sub(" ", text).split()).replace(" - ", "-").replace(" \u2013 ", "-")
    return whole if _ROUTE.search(whole) and whole[0] not in "-\u2013" and whole[-1] not in "-\u2013" else text


def ends(name: str) -> frozenset[str]:
    """The places a line joins, comparable between the cadastre and ELES: without diacritics,
    voltage and direction. "DV 220 kV Kleče-Divača" and "divaca_klece" are equal."""
    text = re.sub(r"^\s*(dv|kbv)\b|\b(\d\s*x\s*)?(110|220|400)(\s*kv)?\b", " ", name.lower())
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return frozenset(ALIAS.get(w, w) for w in re.split(r"[^a-z0-9]+", plain) if w)


def newest(data_dir: Path, layer: str) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{layer}_*.zip"))
    return files[-1] if files else None


class Archive:
    """One layer's zip: its code lists, managers and objects."""

    def __init__(self, path: Path, tmp: str) -> None:
        self.zip = zipfile.ZipFile(path)
        self.tmp = tmp
        self.kinds = self.names("GJI_VRSTE_OBJEKTOV")
        self.atr1, self.atr2 = self.names("GJI_ATR1"), self.names("GJI_ATR2")

    def _csv(self, member: str) -> Iterator[dict[str, str]]:
        with self.zip.open(member) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))

    def names(self, code_list: str) -> dict[int, str]:
        return {int(r["id"]): (r["nazivSl"] or "").strip() for r in self._csv(f"sifranti/{code_list}.CSV")}

    def _member(self, part: str, ending: str) -> str | None:
        return next((n for n in self.zip.namelist() if part in n and n.endswith(ending)), None)

    def managers(self, part: str) -> dict[str, set[str]]:
        """{object: registration numbers of those who run it}."""
        people, of = self._member("_udelezenci_upr_izv_", ".csv"), self._member(f"_x_{part}_", ".csv")
        if people is None or of is None:
            raise ValueError(f"{self.zip.filename}: no managers of the {part}")
        number = {r["UDELEZENEC_ID"]: r["MATICNA"] for r in self._csv(people)}
        out: dict[str, set[str]] = {}
        for r in self._csv(of):
            if number.get(r["UDELEZENEC_ID"]):
                out.setdefault(r[PARTS[part]], set()).add(number[r["UDELEZENEC_ID"]])
        return out

    def objects(self, part: str, kinds: Iterable[str]) -> Iterator[tuple[str, str, str, str, str | None, bytes]]:
        """(EID, kind, first attribute, second attribute, name, WKB) of the objects of some kinds, in use."""
        ids = [i for i, n in self.kinds.items() if n in set(kinds)]
        if len(ids) < len(set(kinds)):
            raise ValueError(f"{self.zip.filename}: the code list of kinds has changed")
        member = self._member(f"_{part}_", ".gpkg")
        if member is None:
            return
        con = sqlite3.connect(self.zip.extract(member, self.tmp))
        try:
            table, srs = con.execute("SELECT table_name, srs_id FROM gpkg_geometry_columns").fetchone()
            if srs != SRID:
                raise ValueError(f"{self.zip.filename}: {table} is not in EPSG:{SRID}")
            rows = con.execute(
                f'SELECT {PARTS[part]}, GJI_VRSTA_OBJEKTA_ID, GJI_ATR1_ID, GJI_ATR2_ID, OPIS, GEOM FROM "{table}" '
                f"WHERE GJI_VRSTA_OBJEKTA_ID IN ({', '.join(map(str, ids))}) AND coalesce(GJI_OPUSCENOST_ID, 0) <> 2"
            )
            for eid, kind, a1, a2, name, geom in rows:
                g = wkb(geom) if geom else None
                if g is not None:
                    yield (str(eid), self.kinds[int(kind)], self.atr1.get(int(a1 or 0), ""),
                           self.atr2.get(int(a2 or 0), ""), name, g)  # fmt: skip
        finally:
            con.close()


def _power(a: Archive) -> Iterator[Thing]:
    area = "Območje objekta elektro energetske infrastrukture"
    runs = {part: a.managers(part) for part in ("poligoni", "tocke")}

    def who(part: str, eid: str) -> list[str]:
        return sorted(OPERATORS[m] for m in runs[part].get(eid, ()) if m in OPERATORS)

    for eid, kind, a1, _a2, name, g in a.objects("poligoni", [RTP, area]):
        if kind == RTP or a1 == RTP_AREA:
            yield Thing("substation", eid, clean(name), "RTP", g, operators=who("poligoni", eid))
        elif a1 == HYDRO_AREA:
            yield Thing("power_plant", eid, clean(name), "hydro", g)
    for eid, _kind, _a1, _a2, name, g in a.objects("tocke", [RTP]):
        text = clean(name)
        # Elektro Celje, Gorenjska, Maribor and Primorska give a station as one point without a name of its
        # own ("Razdelilna trans.postaja", "0"); the other points are manholes and poles of a station
        if (text and RULES["substation"].name.search(text)) or runs["tocke"].get(eid, set()) & DISTRIBUTION.keys():
            yield Thing("substation", eid, text, "RTP", g, operators=who("tocke", eid))
    for eid, kind, _a1, a2, name, g in a.objects("linije", OVERHEAD | CABLE):
        kv = VOLTAGES.get(a2)
        if (
            kv is None
            or (kind in CABLE and kv > 110)
            or "KATODNE" in (name or "").upper()
            or re.match(r"BP |\dx PE", name or "")
        ):
            continue
        whole = line_name(name)
        what = "overhead" if kind in OVERHEAD else "cable"
        yield Thing("power_line", eid, whole, what, g, kv, f"{kv}:{'|'.join(sorted(ends(whole)))}" if whole else None)


def _gas(a: Archive) -> Iterator[Thing]:
    runs = a.managers("poligoni")
    stations = list(a.objects("poligoni", GAS_STATIONS))
    operator = {m for eid, kind, *_ in stations if kind == BORDER for m in runs.get(eid, ())}
    if len(operator) != 1:
        raise ValueError(f"{a.zip.filename}: the border stations are run by {len(operator)} operators, not one")
    for eid, kind, _a1, _a2, name, g in stations:
        if runs.get(eid, set()) & operator:
            yield Thing("gas_point", eid, clean(name), GAS_STATIONS[kind], g)
    of = a.managers("linije")
    for eid, _kind, _a1, _a2, name, g in a.objects("linije", ["Plinovod"]):
        if of.get(eid, set()) & operator:
            text = clean(name)
            named = text if text and re.fullmatch(r"[A-Z]{1,2}-?\d[\w/]*", text) else None
            yield Thing("gas_pipeline", eid, named, "transmission", g, None, named)


def _sewage(a: Archive) -> Iterator[Thing]:
    for eid, _kind, _a1, _a2, name, g in a.objects("poligoni", ["Čistilna naprava za komunalno odpadno vodo"]):
        text = clean(name)
        if text and re.search(r"lovilec|greznica", text, re.I):  # oil separators and septic tanks
            continue
        yield Thing("wastewater_plant", eid, text, "municipal", g)


def _airports(a: Archive) -> Iterator[Thing]:
    for eid, _kind, _a1, _a2, name, g in a.objects("poligoni", ["Območje letališča"]):
        yield Thing("airport", eid, clean(name), "area", g)


READERS = {"power": _power, "gas": _gas, "sewage": _sewage, "airports": _airports}
TYPES = {"power": ("substation", "power_line", "power_plant"), "gas": ("gas_point", "gas_pipeline"),
         "sewage": ("wastewater_plant",), "airports": ("airport",)}  # fmt: skip
LINES = ("power_line", "gas_pipeline")

_STAGE = """
CREATE TEMP TABLE _obj (type text, eid text, name text, kind text, voltage integer, grp text, operators text[], wkb bytea, geom geometry);
CREATE TEMP TABLE _new (n serial, type text, name text, geom geometry, attrs jsonb, codes text[], entity_id bigint)
"""
_GEOM = f"UPDATE _obj SET geom = ST_Force2D(ST_GeomFromWKB(wkb, {SRID})); CREATE INDEX ON _obj USING gist (geom); ANALYZE _obj"
# a station of 110 kV or more: one of its objects says so, or a line of that voltage passes it
_HIGH = f"""
SELECT DISTINCT o.eid FROM _obj o
 WHERE o.type = 'substation' AND (o.name ~* '\\y(110|220|400)\\y' OR EXISTS (
       SELECT 1 FROM _obj l WHERE l.type = 'power_line' AND ST_DWithin(l.geom, o.geom, {NEAR_LINE})))
"""
_CLUSTERS = """
SELECT array_agg(eid ORDER BY eid), array_agg(name ORDER BY ST_Area(geom) DESC, eid), array_agg(DISTINCT kind),
       ST_AsEWKB(ST_PointOnSurface((array_agg(geom ORDER BY ST_Area(geom) DESC, eid))[1])), sum(ST_Area(geom)),
       (SELECT array_agg(DISTINCT w ORDER BY w) FROM _obj m, unnest(m.operators) w WHERE m.type = %(type)s AND m.eid = ANY(array_agg(o.eid)))
  FROM (SELECT *, ST_ClusterDBSCAN(geom, %(near)s, 1) OVER () AS c FROM _obj WHERE type = %(type)s) o
 GROUP BY c ORDER BY min(eid)
"""
_LINES = """
SELECT array_agg(eid ORDER BY eid), mode() WITHIN GROUP (ORDER BY name), array_agg(DISTINCT kind), voltage,
       ST_AsEWKB(ST_Multi(ST_CollectionExtract(ST_LineMerge(ST_Collect(geom)), 2))), sum(ST_Length(geom))
  FROM (SELECT *, CASE WHEN grp IS NULL THEN ST_ClusterDBSCAN(geom, 5, 1) OVER (PARTITION BY voltage, grp IS NULL) END AS c
          FROM _obj WHERE type = %(type)s) o
 GROUP BY voltage, grp, c ORDER BY min(eid)
"""
_KNOWN = f"""
UPDATE _new n SET entity_id = (SELECT min(x.entity_id) FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = ANY(n.codes))
"""
# each is the other's nearest: two plants side by side are not merged into one
_ADOPT = """
WITH pair AS (
  SELECT e.entity_id, k.n, ST_Distance(e.geom::geography, k.geom::geography) AS m
    FROM entity e JOIN _new k ON k.type = e.type AND k.entity_id IS NULL
   WHERE e.type = %(type)s AND NOT e.attrs ? 'register' AND e.geom IS NOT NULL AND k.attrs->>'kind' = ANY(%(kinds)s)
     AND ST_DWithin(e.geom::geography, k.geom::geography, %(adopt)s)
), ranked AS (
  SELECT entity_id, n, row_number() OVER (PARTITION BY n ORDER BY m, entity_id) AS a,
         row_number() OVER (PARTITION BY entity_id ORDER BY m, n) AS b FROM pair
)
UPDATE _new n SET entity_id = r.entity_id FROM ranked r WHERE r.n = n.n AND r.a = 1 AND r.b = 1
"""
_PLACE = """
UPDATE _new n SET name = n.name || ' ' || s.name
  FROM entity s WHERE s.type = 'settlement' AND n.attrs ? 'unnamed' AND GeometryType(n.geom) = 'POINT' AND ST_Intersects(s.geom, n.geom)
"""
_CREATE = f"""
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, parent_id, access_class, attrs)
  SELECT n.type, n.name, n.geom, 'exact',
         CASE WHEN GeometryType(n.geom) = 'POINT' THEN (SELECT m.entity_id FROM entity m WHERE m.type = 'municipality'
              AND ST_Intersects(m.geom, n.geom) ORDER BY m.entity_id LIMIT 1) END,
         'public', jsonb_build_object('origin', '{SOURCE}:' || n.codes[1], 'register', n.attrs)
    FROM _new n WHERE n.entity_id IS NULL ORDER BY n.n
  RETURNING entity_id, attrs->>'origin' AS origin
)
UPDATE _new n SET entity_id = made.entity_id FROM made WHERE made.origin = '{SOURCE}:' || n.codes[1]
"""
# an adopted entity keeps the name its own source gave it
_UPDATE = f"""
UPDATE entity e SET geom = n.geom, geom_quality = 'exact', attrs = e.attrs || jsonb_build_object('register', n.attrs),
       name = CASE WHEN e.attrs->>'origin' LIKE '{SOURCE}:%%' THEN n.name ELSE e.name END
  FROM _new n
 WHERE e.entity_id = n.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.attrs->'register' IS DISTINCT FROM n.attrs OR e.geom IS NULL OR NOT ST_Equals(e.geom, n.geom)
        OR (e.attrs->>'origin' LIKE '{SOURCE}:%%' AND e.name <> n.name))
"""
_XREF = f"""
INSERT INTO entity_xref (entity_id, scheme, code) SELECT n.entity_id, '{SCHEME}', unnest(n.codes) FROM _new n
ON CONFLICT (scheme, code) DO NOTHING
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""
_CONNECT = """
INSERT INTO relation (src_id, dst_id, type, attrs, source)
SELECT l.entity_id, s.entity_id, 'connects',
       '{"confidence": "derived", "completeness": "transmission only, from open data"}', %(source)s
  FROM entity l JOIN entity s ON s.type = 'substation' AND s.attrs ? 'register' AND s.geom && ST_Expand(l.geom, 0.01)
       AND ST_DWithin(l.geom::geography, s.geom::geography, %(end)s)
       AND (NOT s.attrs->'register' ? 'voltage_kv' OR (s.attrs->'register'->'voltage_kv') @> (l.attrs->'register'->'voltage_kv'))
 WHERE l.type = 'power_line' AND l.attrs ? 'register'
ON CONFLICT (src_id, dst_id, type) DO NOTHING
"""


def installation_name(names: list[str | None], rule: Rule) -> str | None:
    """The name of an installation out of its objects' names: one that names the installation and
    says more than what it is; the largest object first."""
    for name in names:
        if name and rule.name.search(name):
            rest = rule.name.sub("", name)
            if re.search(r"[^\W\d_]{3,}", rest) and not re.search(r"obmo[cč]je|objekt|stavba|ograja|bazen", rest, re.I):
                return name
    return None


def _install(conn: Conn, etype: str) -> list[tuple[Any, ...]]:
    rule = RULES[etype]
    out = []
    for eids, names, kinds, point, area, operators in conn.execute(
        _CLUSTERS, {"near": rule.near, "type": etype}
    ).fetchall():
        name = installation_name(names, rule)
        kind = next((k for k in GAS_STATIONS.values() if k in kinds), kinds[0])
        attrs = {"source": SOURCE, "kind": kind, "objects": len(eids), "area_m2": round(area)}
        if operators:
            attrs["operators"] = operators
        if name is None:
            attrs["unnamed"] = True
        out.append((etype, name or rule.fallback, point, Jsonb(attrs), eids))
    return out


def _routes(conn: Conn, etype: str) -> list[tuple[Any, ...]]:
    out = []
    for eids, name, kinds, kv, geom, length in conn.execute(_LINES, {"type": etype}).fetchall():
        if name is None and length < MIN_LINE:
            continue
        attrs = {"source": SOURCE, "kind": "+".join(kinds), "objects": len(eids), "length_km": round(length / 1000, 2)}
        if kv:
            attrs |= {"voltage_kv": kv, "completeness": "transmission only, from open data"}
        if name is None:
            attrs["unnamed"] = True
        out.append((etype, name or (f"Vod {kv} kV" if kv else "Plinovod"), geom, Jsonb(attrs), eids))
    return out


def load(conn: Conn, path: Path, layer: str, again: bool = False) -> dict[str, Any]:
    """Write the entities of one layer's file. The caller's transaction decides when it is final."""
    register = f"{SOURCE}:{layer}"
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [register]).fetchone()
    if held and held[0] == path.name and not again:
        return {"layer": layer, "file": path.name, "skipped": True}
    conn.execute(_STAGE)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Archive(path, tmp)
        try:
            n = db.copy_rows(conn, "_obj", ["type", "eid", "name", "kind", "voltage", "grp", "operators", "wkb"],
                             ((t.type, t.eid, t.name, t.kind, t.voltage, t.group, t.operators, t.wkb) for t in READERS[layer](archive)))  # fmt: skip
        finally:
            archive.zip.close()
    if not n:
        raise ValueError(f"{path.name}: nothing of {', '.join(TYPES[layer])}")
    conn.execute(_GEOM)
    out: dict[str, Any] = {"layer": layer, "file": path.name, "objects": n}
    if layer == "power":  # the whole installation counts, not only the object at the line
        high = {r[0] for r in conn.execute(_HIGH)}
    for etype in TYPES[layer]:
        rows = _routes(conn, etype) if etype in LINES else _install(conn, etype)
        if etype == "substation":
            rows = [r for r in rows if high.intersection(r[4])]
        for row in rows:
            conn.execute(
                "INSERT INTO _new (type, name, geom, attrs, codes) "
                "VALUES (%s, %s, ST_Transform(ST_GeomFromEWKB(%s), 4326), %s, %s)",
                row,
            )
        out[etype] = len(rows)
    conn.execute(_KNOWN)
    # two installations of today that were one before: only the first stays that entity
    conn.execute(
        "UPDATE _new n SET entity_id = NULL WHERE EXISTS (SELECT 1 FROM _new m WHERE m.entity_id = n.entity_id AND m.n < n.n)"
    )
    for etype in TYPES[layer]:
        if etype in RULES and RULES[etype].adopt:
            kinds = ["border"] if etype == "gas_point" else ["hydro"]
            conn.execute(_ADOPT, {"type": etype, "adopt": RULES[etype].adopt, "kinds": kinds})
    conn.execute(_PLACE)
    for wrong, right in AIRPORTS.items():
        conn.execute("UPDATE _new SET name = %s WHERE type = 'airport' AND name = %s", [right, wrong])
    out["adopted"] = _one(
        conn, "SELECT count(*) FROM _new n JOIN entity e USING (entity_id) WHERE NOT e.attrs ? 'register'"
    )
    out["created"] = _one(conn, "SELECT count(*) FROM _new WHERE entity_id IS NULL")
    conn.execute(_CREATE)
    out["updated"] = conn.execute(_UPDATE).rowcount
    conn.execute(_XREF)
    if layer == "power":
        conn.execute("DELETE FROM relation WHERE source = %s", [RELATIONS])
        out["connects"] = connect(conn)
        out["eles_lines"] = match_eles(conn)
    conn.execute(_NOTE, [register, path.name, n])
    conn.execute("DROP TABLE _obj, _new")
    return out


def _one(conn: Conn, query: str, params: Any = None) -> int:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return int(row[0])


def connect(conn: Conn) -> int:
    """Add the ties of lines to substations that are missing; those that are there stay. Returns how many."""
    return conn.execute(_CONNECT, {"source": RELATIONS, "end": END}).rowcount


def match_eles(conn: Conn) -> int:
    """Give a power line the code of ELES's flow series on it (``eles_line:<slug>``): the same voltage
    and the same two places. A line with two circuits has one geometry here, so both series lead to
    it when the cadastre does not tell the circuits apart. Returns how many series found a line."""
    lines: dict[tuple[int, frozenset[str]], int] = {}
    for eid, name, kv in conn.execute(
        "SELECT entity_id, name, (attrs->'register'->>'voltage_kv')::int FROM entity WHERE type = 'power_line' "
        "AND attrs ? 'register' AND NOT attrs->'register' ? 'unnamed' ORDER BY entity_id DESC"
    ):
        lines[kv, ends(name)] = eid
    found = 0
    for (key,) in conn.execute("SELECT key FROM series WHERE key LIKE 'eles:line\\_flow:%%'", []).fetchall():
        slug = key.rsplit(":", 1)[1]
        m = re.match(r"(\d+)_kv_(.+)", slug)
        if m is None:
            continue
        kv, places = int(m[1]), ends(m[2])
        eid = lines.get((kv, places)) or lines.get((kv, frozenset(p for p in places if not re.fullmatch(r"i+|\d+", p))))
        if eid is None:
            continue
        conn.execute(
            "INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, %s, %s) "
            "ON CONFLICT (scheme, code) DO UPDATE SET entity_id = EXCLUDED.entity_id",
            [eid, SCHEME_ELES, slug],
        )
        found += 1
    return found


def run(conn: Conn, data_dir: Path, layers: list[str] | None = None, again: bool = False) -> list[dict[str, Any]]:
    """Import the newest file of each layer that is on disk."""
    done = []
    for layer in layers or list(LAYERS):
        path = newest(data_dir, layer)
        if path is None:
            log.warning(
                "[utilities] no file of %s on disk: run `python -m soca_fm.ingest gurs_kgi --layers %s`", layer, layer
            )
            continue
        done.append(load(conn, path, layer, again))
    if not done:
        raise FileNotFoundError(
            f"no layer on disk: run `python -m soca_fm.ingest gurs_kgi --layers {','.join(LAYERS)}` first"
        )
    return done


def check(conn: Conn) -> dict[str, Any]:
    """What of the utilities is in the database."""
    types = sorted({t for v in TYPES.values() for t in v})
    rows = conn.execute(
        "SELECT type, count(*), count(*) FILTER (WHERE attrs->'register' ? 'unnamed') FROM entity "
        "WHERE type = ANY(%s) AND attrs->'register'->>'source' = %s GROUP BY 1 ORDER BY 1",
        [types, SOURCE],
    ).fetchall()
    if not rows:
        return {}
    km = conn.execute(
        "SELECT (attrs->'register'->>'voltage_kv')::int, round(sum(ST_Length(geom::geography)) / 1000)::int FROM entity "
        "WHERE type = 'power_line' AND attrs->'register'->>'source' = %s GROUP BY 1 ORDER BY 1",
        [SOURCE],
    ).fetchall()
    return {
        "entities": {t: {"n": n, "unnamed": u} for t, n, u in rows},
        "line_km": {str(kv): n for kv, n in km},
        "connects": _one(conn, "SELECT count(*) FROM relation WHERE source = %s", [RELATIONS]),
        "eles_lines": _one(conn, "SELECT count(*) FROM entity_xref WHERE scheme = %s", [SCHEME_ELES]),
    }
