"""Hospitals, health centres, pharmacies and care homes from RIZDDZ, the register of providers of
health care, placed with GURS's register of addresses.

Input: the newest ``raw/zzzs_rizddz/files/rizddz_<yyyymmdd>.zip`` (connector ``zzzs_rizddz``) and
the newest ``raw/gurs_rn/files/addresses_<yyyymmdd>.zip`` (connector ``gurs_rn``).

The register has a row per provider and location, with the kind of provider (``TipIzvajalca``),
its legal status and its address as text. What becomes an entity:

=================  ==========================================================  ==============
entity type        rows of the register                                        one entity per
=================  ==========================================================  ==============
``hospital``       general hospital (3), special hospital (4), clinic (13)      institution
``health_centre``  primary care (1) of a public institute                       institution
``pharmacy``       pharmacy (5)                                                location
``care_home``      social care institution (7)                                 location
=================  ==========================================================  ==============

An *institution* is the register's superior provider (``SifraIVZNadrejeni``) when there is one,
otherwise the basic one (``SifraIVZOsnovni``): the units of UKC Ljubljana are one hospital. Its
point is the address of its seat, the row whose code is the institution's, or else the row under
the name most of its rows carry. NIJZ counts hospitals the same way, per public institute
(``PUBLIC_HOSPITALS``). Private hospitals are entities too, with ``attrs.register.public`` false.
``NOT_HOSPITALS`` names the clinics of the register that are not hospitals.

Codes: ``rizddz:<institution>`` for an institution, ``rizddz:<provider>/<location>`` for a location.
The parent of an entity is its municipality, as the register gives it.

An address is matched to a house number of the same postal code (else municipality), number and
letter, and a street or settlement of the same name, allowing for the register's abbreviations
("UL.", "C.") and names cut short (``geom_quality`` exact). Without a match the point is the
middle of the settlement's addresses (``settlement``), and without that there is no point.

Who may see these entities follows the source's access class (``registry.sources.ACCESS``): the
licence of the electronic publication is not stated.

A place that a newer file no longer has is ended with the date of that file, not deleted, and comes back when it is
listed again (``store.existing``, D-194). A file that lacks more than ``LOST`` of all is refused.

Idempotent: a second run over the same files writes nothing.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.ingest.xmlsafe import fromstring
from soca_fm.registry.sources import ACCESS
from soca_fm.store import db
from soca_fm.store.existing import day_of, existing, settle

log = logging.getLogger(__name__)
SOURCE = "zzzs_rizddz"
ADDRESSES = "gurs_rn"
REGISTER = "zzzs_rizddz:health"
SCHEME = "rizddz"
SRID = 3794
TYPES = {"3": "hospital", "4": "hospital", "13": "hospital", "1": "health_centre", "5": "pharmacy", "7": "care_home"}
PER_INSTITUTION = frozenset({"hospital", "health_centre"})
PUBLIC = "1"  # PravniStatusSifra of a public institute (javni zavod)
# clinics of the register that are not hospitals: code -> why
NOT_HOSPITALS = {
    "10741": "Zavod RS za transfuzijsko medicino: the blood transfusion service, not one of the six clinics NIJZ counts"
}
# Reference of the acceptance check: public hospitals in Slovenia, 2023.
PUBLIC_HOSPITALS = 27
REFERENCE = ("NIJZ, Zdravstveni statistični letopis Slovenije 2023, chapter 8 (Viri v zdravstvu), table 2: "
             "27 public hospitals (10 general, 11 special, 6 clinics)")  # fmt: skip
Conn = psycopg.Connection[Any]


def newest(data_dir: Path, source: str, pattern: str) -> Path | None:
    files = sorted((data_dir / "raw" / source / "files").glob(pattern))
    return files[-1] if files else None


# ------------------------------------------------------------------ the register
@dataclass(frozen=True)
class Row:
    code: str
    location: str
    institution: str
    name: str
    street: str
    post: str
    municipality: str | None
    kind: str
    kind_name: str
    status: str
    status_name: str


def read_register(path: Path) -> list[Row]:
    """The rows of the register that are valid now and of a kind in ``TYPES``."""
    with zipfile.ZipFile(path) as z:
        root = fromstring(z.read("BPI.XML"))
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""

    def t(e: ET.Element, p: str) -> str | None:
        x = e.find("/".join(ns + s for s in p.split("/")))
        return x.text.strip() if x is not None and x.text and x.text.strip() else None

    rows = []
    for r in root.iter(ns + "IVZIzvajalec"):
        kind = t(r, "TipIzvajalca/TipIzvajalcaSifra")
        if kind not in TYPES or t(r, "VeljaDo"):
            continue
        code = t(r, "SifraIVZIzvajalca") or ""
        rows.append(Row(
            code=code, location=t(r, "SifraLokacije") or "0",
            institution=t(r, "OrganizacijskaStruktura/SifraIVZNadrejeni") or t(r, "OrganizacijskaStruktura/SifraIVZOsnovni") or code,
            name=t(r, "NazivInNaslov/NazivOrganizacijskeEnote") or code,
            street=t(r, "NazivInNaslov/UlicaOrganizacijskeEnote") or "", post=t(r, "NazivInNaslov/PostaOrganizacijskeEnote") or "",
            municipality=t(r, "Obcina/ObcinaSifra"), kind=kind, kind_name=t(r, "TipIzvajalca/TipIzvajalcaOpis") or "",
            status=t(r, "PravniStatus/PravniStatusSifra") or "", status_name=t(r, "PravniStatus/PravniStatusOpis") or "",
        ))  # fmt: skip
    return rows


@dataclass
class Place:
    code: str
    type: str
    name: str
    row: Row  # the row whose address is the place's
    rows: int  # rows of the register behind it
    register: dict[str, Any]


def places(rows: list[Row]) -> list[Place]:
    """The entities to be: hospitals and health centres per institution, the rest per location."""
    out: list[Place] = []
    groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
    seen: set[str] = set()
    for r in rows:
        etype = TYPES[r.kind]
        if etype == "health_centre" and r.status != PUBLIC:
            continue
        if etype == "hospital" and r.institution in NOT_HOSPITALS:
            continue
        if etype in PER_INSTITUTION:
            groups[(etype, r.institution)].append(r)
            continue
        code = f"{r.code}/{r.location}"
        if code in seen:
            continue
        seen.add(code)
        out.append(Place(code, etype, r.name, r, 1, _register(r, etype)))
    for (etype, inst), rs in sorted(groups.items()):
        seat = [r for r in rs if r.code == inst]
        if not seat:
            common = Counter(r.name for r in rs).most_common(1)[0][0]
            seat = [r for r in rs if r.name == common]
        row = min(
            seat, key=lambda r: (int(r.code) if r.code.isdigit() else 0, int(r.location) if r.location.isdigit() else 0)
        )
        reg = _register(row, etype) | {
            "institution": inst,
            "locations": len(rs),
            "public": all(r.status == PUBLIC for r in rs),
        }
        out.append(Place(inst, etype, row.name, row, len(rs), reg))
    return out


def _register(r: Row, etype: str) -> dict[str, Any]:
    return {"source": SOURCE, "code": r.code, "location": r.location, "kind": r.kind_name.lower(),
            "status": r.status_name.lower(), "public": r.status == PUBLIC, "address": f"{r.street}, {r.post}".strip(", ")}  # fmt: skip


# ------------------------------------------------------------------ addresses
_ABBREV = [
    (r"\bUL\b\.?", "ULICA"),
    (r"\bC\b\.?", "CESTA"),
    (r"\bCES\b\.?", "CESTA"),
    (r"\bTR\b\.?", "TRG"),
    (r"\bPL\b\.?", "PLOŠČAD"),
]
GENERIC = frozenset({"ULICA", "CESTA", "TRG", "POT", "PLOŠČAD", "NABREŽJE", "PREHOD", "SPREHAJALIŠČE", "DREVORED"})
_NUMBER = re.compile(r"(\d+)\s*([A-Z]?)\s*(?:,[^,\d]*)?$")


def norm(s: str | None) -> str:
    """A name in capitals without punctuation, the register's abbreviations written out."""
    s = (s or "").upper().replace(".", ". ")
    for pat, full in _ABBREV:
        s = re.sub(pat, full, s)
    return " ".join(re.sub(r"[^0-9A-ZČŠŽĆĐ ]", " ", s).split())


def split_address(street: str) -> tuple[list[str], str, str] | None:
    """(names to try, number, letter) of an address as the register writes it. Before a comma there
    may be a settlement or the first words of the street: "RAKIČAN, UL DR. VRBNJAKA 6" ->
    (["ULICA DR VRBNJAKA", "RAKIČAN ULICA DR VRBNJAKA"], "6", ""); "OBALA 112, LUCIJA" -> (["OBALA"], "112", "")."""
    s = street.upper().strip()
    m = _NUMBER.search(s)
    if not m:
        return None
    name = s[: m.start()].strip(" ,/")
    names = [norm(name.rsplit(",", 1)[1]), norm(name)] if "," in name else [norm(name)]
    return names, m[1], m[2]


class Addresses:
    """The house numbers of the register of addresses, to look an address up."""

    def __init__(self, rows: Iterator[dict[str, str]]):
        self.by_post: dict[tuple[str, str, str], list[tuple[str, str, float, float]]] = defaultdict(list)
        self.by_municipality: dict[tuple[str, str, str], list[tuple[str, str, float, float]]] = defaultdict(list)
        sums: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
        seen: set[str] = set()
        for r in rows:
            if r["EID_HISNA_STEVILKA"] in seen:
                continue
            seen.add(r["EID_HISNA_STEVILKA"])
            e, n = float(r["E"]), float(r["N"])
            item = (norm(r["ULICA_NAZIV"]), norm(r["NASELJE_NAZIV"]), e, n)
            letter = (r["HS_DODATEK"] or "").upper()
            self.by_post[(r["POSTNI_OKOLIS_SIFRA"], r["HS_STEVILKA"], letter)].append(item)
            self.by_municipality[(r["OBCINA_SIFRA"], r["HS_STEVILKA"], letter)].append(item)
            acc = sums[(r["OBCINA_SIFRA"], item[1])]
            acc[0] += e
            acc[1] += n
            acc[2] += 1
        self.settlements = {k: (v[0] / v[2], v[1] / v[2]) for k, v in sums.items()}

    @classmethod
    def read(cls, path: Path) -> Addresses:
        with zipfile.ZipFile(path) as z:
            member = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            with z.open(member) as f:
                return cls(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))

    @staticmethod
    def _score(name: str, street: str, settlement: str) -> int:
        best = 0
        core = set(name.split()) - GENERIC
        for c in (street, settlement):
            if not c:
                continue
            if c == name:
                return 3
            if core and core == set(c.split()) - GENERIC:
                best = max(best, 2)
            elif len(name) >= 5 and (c.startswith(name) or name.startswith(c)):
                best = max(best, 1)
        return best

    def find(self, street: str, post: str, municipality: str | None) -> tuple[float, float, str] | None:
        """(E, N, geom_quality) of an address, None when not even its settlement is known."""
        parts = split_address(street)
        if parts:
            names, number, letter = parts
            for index, key in ((self.by_post, post[:4]), (self.by_municipality, municipality or "")):
                found = index.get((key, number, letter), [])
                cands = [(max(self._score(nm, s, t) for nm in names), e, n) for s, t, e, n in found]
                cands = [c for c in cands if c[0]]
                if cands:
                    _s, e, n = max(cands, key=lambda c: c[0])
                    return e, n, "exact"
        if municipality:
            # "NN" and "BŠ": without a house number
            place = (
                norm(re.sub(r"\s+(NN|BŠ|B\.\s*Š\.?)$", "", street.split(",")[0].strip().upper()))
                if not parts
                else parts[0][0]
            )
            for key in (place, norm(post[5:])):
                if (municipality, key) in self.settlements:
                    e, n = self.settlements[(municipality, key)]
                    return e, n, "settlement"
        return None


# ------------------------------------------------------------------ writing
_STAGE = """
CREATE TEMP TABLE _place (code text PRIMARY KEY, type text, name text, register jsonb, e double precision,
                          n double precision, quality text, municipality text, geom geometry, entity_id bigint,
                          parent_id bigint) ON COMMIT DROP
"""
_RESOLVE = f"""
UPDATE _place SET geom = ST_Transform(ST_SetSRID(ST_MakePoint(e, n), {SRID}), 4326) WHERE e IS NOT NULL;
UPDATE _place p SET entity_id = x.entity_id FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = p.code;
UPDATE _place p SET parent_id = x.entity_id FROM entity_xref x WHERE x.scheme = 'gurs_obcina' AND x.code = p.municipality
"""
_CREATE = f"""
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, parent_id, access_class, attrs)
  SELECT p.type, p.name, p.geom, p.quality, p.parent_id, %s,
         jsonb_build_object('origin', '{SOURCE}:' || p.code, 'register', p.register)
    FROM _place p WHERE p.entity_id IS NULL ORDER BY p.code
  RETURNING entity_id, substr(attrs->>'origin', {len(SOURCE) + 2}) AS code
)
UPDATE _place p SET entity_id = made.entity_id FROM made WHERE made.code = p.code
"""
_UPDATE = """
UPDATE entity e SET type = p.type, name = p.name, geom = p.geom, geom_quality = p.quality, parent_id = p.parent_id,
       access_class = %s, attrs = e.attrs || jsonb_build_object('register', p.register)
  FROM _place p
 WHERE e.entity_id = p.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.type <> p.type OR e.name <> p.name OR e.geom_quality <> p.quality OR e.access_class <> %s
        OR e.parent_id IS DISTINCT FROM p.parent_id OR e.attrs->'register' IS DISTINCT FROM p.register
        OR (e.geom IS NULL) <> (p.geom IS NULL) OR NOT ST_OrderingEquals(e.geom, p.geom))
"""
_XREF = f"""
INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{SCHEME}', code FROM _place
ON CONFLICT (scheme, code) DO NOTHING
"""
LOST = 0.1
_HELD = f"""
SELECT x.entity_id, {existing("e")}, EXISTS (SELECT 1 FROM _place p WHERE p.code = x.code)
  FROM entity_xref x JOIN entity e USING (entity_id) WHERE x.scheme = '{SCHEME}'
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def load(conn: Conn, register: Path, addresses: Path, again: bool = False) -> dict[str, Any]:
    """Write the entities of one register file, placed with one file of addresses. The caller's
    transaction decides when it is final. The pair the database holds is skipped unless ``again``."""
    pair = f"{register.name} + {addresses.name}"
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == pair and not again:
        return {"file": pair, "skipped": True}
    found = places(read_register(register))
    book = Addresses.read(addresses)
    staged: list[tuple[Any, ...]] = []
    quality: Counter[str] = Counter()
    for p in found:
        hit = book.find(p.row.street, p.row.post, p.row.municipality)
        quality[hit[2] if hit else "unknown"] += 1
        e, n, q = hit if hit else (None, None, "unknown")
        staged.append((p.code, p.type, p.name, Jsonb(p.register), e, n, q, p.row.municipality))
    access = ACCESS.get(SOURCE, ("restricted", ""))[0]
    conn.execute(_STAGE)
    db.copy_rows(conn, "_place", ["code", "type", "name", "register", "e", "n", "quality", "municipality"], staged)
    conn.execute(_RESOLVE)
    known = conn.execute(_HELD).fetchall()
    before, lost = sum(e for _, e, _ in known), {i for i, _, here in known if not here}
    now_lost = sum(e and not here for _, e, here in known)
    if now_lost > max(5, LOST * before):
        raise ValueError(f"{register.name} lacks {now_lost} of the {before} places held: not imported")
    created = conn.execute(_CREATE, [access]).rowcount
    updated = conn.execute(_UPDATE, [access, access]).rowcount  # an entity made just now is equal already
    conn.execute(_XREF)
    changes = settle(conn, log, day_of(register.name), {i for i, _, here in known if here}, lost)
    kinds = dict(conn.execute("SELECT type, count(*) FROM _place GROUP BY 1").fetchall())
    no_parent = conn.execute("SELECT count(*) FROM _place WHERE parent_id IS NULL").fetchone()
    conn.execute(_NOTE, [REGISTER, pair, len(staged)])
    conn.execute("DROP TABLE _place")
    return {"file": pair, **{t: kinds.get(t, 0) for t in ("hospital", "health_centre", "pharmacy", "care_home")},
            "placed": dict(quality), "without_municipality": no_parent[0] if no_parent else 0,
            "created": created, "updated": updated, "missing": len(lost), **changes}  # fmt: skip


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    """Import the newest files on disk."""
    register = newest(data_dir, SOURCE, "rizddz_*.zip")
    addresses = newest(data_dir, ADDRESSES, "addresses_*.zip")
    if register is None or addresses is None:
        missing = SOURCE if register is None else ADDRESSES
        raise FileNotFoundError(f"no file of {missing} on disk: run `python -m soca_fm.ingest {missing}` first")
    return load(conn, register, addresses, again)


def check(conn: Conn) -> dict[str, Any]:
    """The numbers of the acceptance check, from the database."""
    r = conn.execute(
        """SELECT (SELECT file FROM register_import WHERE register = %s),
                  count(*) FILTER (WHERE type = 'hospital'),
                  count(*) FILTER (WHERE type = 'hospital' AND (attrs->'register'->>'public')::boolean),
                  count(*) FILTER (WHERE type = 'health_centre'), count(*) FILTER (WHERE type = 'pharmacy'),
                  count(*) FILTER (WHERE type = 'care_home'), count(*) FILTER (WHERE geom_quality = 'exact'),
                  count(*) FILTER (WHERE geom IS NULL), count(*)
             FROM entity e WHERE attrs->'register'->>'source' = %s AND """
        + existing("e"),
        [REGISTER, SOURCE],
    ).fetchone()
    assert r is not None
    return {"file": r[0], "hospitals": r[1], "public_hospitals": r[2], "reference_public_hospitals": PUBLIC_HOSPITALS,
            "health_centres": r[3], "pharmacies": r[4], "care_homes": r[5], "placed_exactly": r[6],
            "without_point": r[7], "entities": r[8], "reference": REFERENCE}  # fmt: skip
