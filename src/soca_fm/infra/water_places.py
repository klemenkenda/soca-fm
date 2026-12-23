"""An approximate place for each supply area of drinking water (D-197).

No outlines of the areas are open. The point is that of the settlement or municipality SERVED, never of a tap, an
address or a water source. How it was found (``water_place.how``):

    source         the main settlement served, shown by the supplier or the municipality
    middle         the middle of the settlements served, where the source does not say which is the largest
    municipality   only the municipality is known
    name           the settlement whose name the area bears, not checked

``water_places.csv`` holds what was looked up by hand, by the number of the area. ``how`` = none there means that
nothing clear was found: such an area gets no place, not by its name either. All other areas go by their name, and
only where it is unique: names mislead, as many areas are called after a spring or a well field that supplies
another place ("BREST - 1" is Ljubljana's). Whatever stays without a row has no place.

Areas are joined by their number (``mpv_area``). Every run writes the table anew.
"""

from __future__ import annotations

import collections
import csv
import dataclasses
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.ingest import textutil

Conn = psycopg.Connection[Any]
TABLE = Path(__file__).with_name("water_places.csv")
SCHEME = "mpv_area"
LARGE = 2000  # users from which an area must bear the name of its municipality's seat to go by its name
# a name with one of these is that of a source, a plant or a house, or of a system that may serve other places
NOT_A_PLACE = re.compile(
    r"vodarna|vodovod|vodooskrb|sistem|omrežj|zajetj|vrtin|izvir|črpal|hotel|\bdom |čšod|tovarna|\bkamp\b", re.I
)
_NUMBERS = re.compile(r"\b(oo ?\d+|oo|javni|zasebni|[ivx]+|\d+)\b")
_SPLIT = re.compile(r"\s*[-\u2013,/+_]\s*|\s+in\s+", re.I)
_SHORT = {"spodnj": "sp", "zgornj": "zg", "dolenj": "dol", "dolnj": "dol", "gorenj": "gor", "gornj": "gor", "velik": "vel", "svet": "sv"}  # fmt: skip


@dataclasses.dataclass(frozen=True)
class Settlement:
    entity_id: int
    name: str
    municipality_id: int
    municipality: str


def key(name: str) -> str:
    """A name for comparing: without signs, and "Zgornja", "Zg." and "Zgornje" are one."""
    words = []
    for w in textutil.slug(name, sep=" ").split():
        for full, short in _SHORT.items():
            if w.startswith(full) and len(w) <= len(full) + 2:
                w = short
        words.append(w)
    return " ".join(words)


def _bare(name: str) -> str:
    return key(_NUMBERS.sub(" ", textutil.slug(name, sep=" ")))


def by_name(name: str, users: float | None, settlements: dict[str, list[Settlement]]) -> tuple[str, Settlement] | None:
    """("name", the settlement), ("municipality", any settlement of it), or None where the name does not say it."""
    if NOT_A_PLACE.search(name):
        return None
    base = re.sub(r"\([^)]*\)", " ", name)
    whole = _bare(base)
    parts = [whole] if whole in settlements else [p for p in map(_bare, _SPLIT.split(base)) if p]
    if not parts or not all(p in settlements for p in parts):
        return None
    found = [settlements[p] for p in parts]
    said = {_bare(p) for p in re.findall(r"\(([^)]*)\)", name)}
    where = [
        {s.municipality_id for s in f if key(s.municipality) in said} or {s.municipality_id for s in f} for f in found
    ]
    common = set.intersection(*where)
    if len(common) != 1:
        return None
    here = [[s for s in f if s.municipality_id in common] for f in found]
    if any(len(h) != 1 for h in here):
        return None
    first = here[0][0]
    if (users is None or users >= LARGE) and key(first.name) != key(first.municipality):
        return None
    return ("name" if len(parts) == 1 else "municipality"), first


def table(path: Path = TABLE) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    out = {r["area"]: r for r in rows}
    if len(out) != len(rows):
        raise ValueError(f"{path.name}: an area occurs twice")
    return out


def _index(rows: Iterable[Settlement]) -> dict[str, list[Settlement]]:
    out: dict[str, list[Settlement]] = collections.defaultdict(list)
    for s in rows:
        out[key(s.name)].append(s)
    return dict(out)


_AREAS = """
SELECT x.code, e.entity_id, e.name,
       (SELECT max((s.meta->'raw'->>'users')::float) FROM series s WHERE s.entity_id = e.entity_id)
  FROM entity e JOIN entity_xref x USING (entity_id) WHERE x.scheme = %s ORDER BY e.entity_id
"""
_POINT = "SELECT ST_PointOnSurface(geom) FROM entity WHERE entity_id = %(place)s"
_MIDDLE = "SELECT ST_Centroid(ST_Collect(ST_PointOnSurface(geom))) FROM entity WHERE entity_id = ANY(%(places)s)"


def run(conn: Conn) -> dict[str, int]:
    every = [
        Settlement(*r)
        for r in conn.execute(
            """SELECT s.entity_id, s.name, m.entity_id, m.name FROM entity s JOIN entity m ON m.entity_id = s.parent_id
                WHERE s.type = 'settlement' AND m.type = 'municipality' AND s.geom IS NOT NULL AND m.geom IS NOT NULL"""
        )
    ]
    if not every:
        raise ValueError("no settlements in the database: run `python -m soca_fm.infra units` first")
    settlements = _index(every)
    towns = {textutil.slug(s.municipality): s.municipality_id for s in every}
    exact = {(textutil.slug(s.name), s.municipality_id): s.entity_id for s in every}
    byhand = table()
    counts = collections.Counter({k: 0 for k in ("source", "middle", "municipality", "name", "none")})
    with conn.transaction():
        areas = conn.execute(_AREAS, [SCHEME]).fetchall()
        if areas and all(users is None for *_, users in areas):  # the rule for large areas would be off without a word
            raise ValueError("no area has a number of users: has the registry changed where it keeps it?")
        conn.execute("DELETE FROM water_place")
        for code, entity, name, users in areas:
            row = byhand.get(str(code))
            place: int | None = None
            town: int | None
            places: list[int] = []
            if row is None:
                found = by_name(name, users, settlements)
                if found is None:
                    counts["none"] += 1
                    continue
                how, s = found
                town, url, day = s.municipality_id, None, None
                place = s.entity_id if how == "name" else town
            elif row["how"] == "none":
                counts["none"] += 1
                continue
            else:  # a name the register does not know is a fault of the table: KeyError
                how, url, day = row["how"], row["source_url"], row["checked"]
                in_ = [towns[textutil.slug(m)] for m in row["municipality"].split("|")]
                town = in_[0] if len(in_) == 1 else None
                if how == "municipality":
                    place = in_[0]
                elif how == "source":
                    place = exact[textutil.slug(row["settlement"]), in_[0]]
                else:
                    for n in row["settlement"].split("|"):
                        (one,) = [exact[textutil.slug(n), m] for m in in_ if (textutil.slug(n), m) in exact]
                        places.append(one)
            conn.execute(
                f"""INSERT INTO water_place (entity_id, how, by_source, place_id, municipality_id, geom, source_url, source_day)
                    VALUES (%(entity)s, %(how)s, %(by)s, %(place)s, %(town)s, ({_POINT if place else _MIDDLE}), %(url)s, %(day)s)""",
                {
                    "entity": entity, "how": how, "by": url is not None, "place": place, "places": places,
                    "town": town, "url": url, "day": day,
                },
            )  # fmt: skip
            counts[how] += 1
    return dict(counts)


def check(conn: Conn) -> dict[str, int]:
    """How many areas have a place, by how it was found."""
    rows = conn.execute(
        "SELECT how || CASE WHEN by_source THEN '' ELSE ' (by name)' END, count(*) FROM water_place GROUP BY 1 ORDER BY 1"
    )
    return {str(k): int(n) for k, n in rows}
