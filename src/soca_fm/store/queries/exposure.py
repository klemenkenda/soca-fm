"""What lies in the hazard zones (plan 12, step 12), from ``exposure_static``: sums per municipality.

The table holds sums of buildings and of public entities only (``infra/exposure.py``), so its rows have no
class; the municipality's name comes from ``entity`` and is asked for with the caller's ``Access``.

``buildings`` gives single buildings, and only to a caller who sees everything (an admin): plan 12 allows no
single building in a public view (D-088).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
# the connectors behind the numbers: zones, buildings, residents, fire and police stations (their licence asks for it)
_BEHIND = ("drsv_hidro", "gurs_kn", "census_grid", "osm")
SOURCES = {"flood": _BEHIND, "landslide": _BEHIND, "wildfire": ("zgs", *_BEHIND[1:])}
# hazard -> its scenarios; the first is the one answered when none is asked for
SCENARIOS = {
    "flood": ("Q100", "Q10", "Q500", "valid"),
    "landslide": ("high", "very_high", "medium", "valid"),
    "wildfire": ("high", "very_high", "medium", "low"),
}

# what a single building can be in, the worst first; each holds those before it. Floods by zone, the others by the
# least grade of ``hazard_at`` (as ``infra.landslides`` and ``infra.wildfire`` have them; a test compares)
FLOODS = ("Q10", "Q100", "Q500")
GRADES = {
    "landslide": {"very_high": 5, "high": 4, "medium": 3},
    "wildfire": {"very_high": 4, "high": 3, "medium": 2, "low": 1},
}

# hazard -> the layer of its map, as ``register_import`` names it after its source (a flood map is one file a scenario)
_MAPS = {"landslide": "drsv_hidro:landslide", "wildfire": "zgs:fire_risk"}
# sources whose service gives no date: the date in the file's name is the day we fetched it
_FETCHED = {"zgs"}

_SUMS = """
sum(x.n)::bigint AS n, sum(x.n_all)::bigint AS n_all,
round(sum(x.people)::numeric)::bigint AS people, round(sum(x.people_all)::numeric)::bigint AS people_all,
round(sum(x.area_m2)::numeric)::bigint AS area_m2, round(sum(x.area_all_m2)::numeric)::bigint AS area_all_m2
"""


def exposure(
    conn: Conn,
    access: Access,
    *,
    hazard: str,
    scenario: str,
    municipality: int | list[int] | None = None,
    by: Literal["category", "municipality"] = "category",
) -> list[Row]:
    """By category: buildings by use and critical entities by type, in one municipality, in several together or in all. By municipality:
    the buildings of each municipality together."""
    towns = [municipality] if isinstance(municipality, int) else municipality
    params = {"hazard": hazard, "scenario": scenario, "towns": towns}
    where = "x.hazard = %(hazard)s AND x.scenario = %(scenario)s"
    if towns is not None:
        where += " AND x.municipality_id = ANY(%(towns)s)"
    if by == "category":
        query = f"""SELECT x.subject, x.category, {_SUMS} FROM exposure_static x JOIN entity m ON m.entity_id = x.municipality_id
                     WHERE {where} AND {access.clause("m.access_class")} GROUP BY 1, 2 ORDER BY 1, n DESC, 2"""
    else:
        query = f"""SELECT x.municipality_id, m.name AS municipality, {_SUMS}
                      FROM exposure_static x JOIN entity m ON m.entity_id = x.municipality_id
                     WHERE {where} AND x.subject = 'building' AND {access.clause("m.access_class")}
                     GROUP BY 1, 2 ORDER BY people DESC, 1"""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def source_ids(conn: Conn, access: Access, hazard: str) -> list[int]:
    """The sources behind a hazard's numbers, to credit them."""
    rows = conn.execute(
        f"SELECT so.source_id FROM source so WHERE so.name = ANY(%s) AND {access.clause('so.access_class', 'so.source_id')}",
        [list(SOURCES.get(hazard, ()))],
    ).fetchall()
    return [int(r[0]) for r in rows]


def origins(conn: Conn, access: Access, hazard: str, scenario: str) -> list[Row]:
    """Where the numbers come from: the hazard's map, the buildings and the residents, each with the source and the
    date of the file that the tables hold now (``register_import``), not of the newest one on disk."""
    registers = {
        _MAPS.get(hazard, f"drsv_hidro:flood_{scenario.lower()}"): "map",
        "gurs_kn:buildings": "buildings",
        "census_grid:population_2021": "residents",
    }
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            f"""SELECT r.register, r.file, r.imported_at, so.name AS source, so.publisher, so.landing_url, so.licence,
                       so.licence_url
                  FROM register_import r JOIN source so ON so.name = split_part(r.register, ':', 1)
                 WHERE r.register = ANY(%s) AND {access.clause("so.access_class", "so.source_id")}""",
            [list(registers)],
        ).fetchall()
    for row in rows:
        row["part"] = registers[row.pop("register")]
        dated = re.search(r"_(\d{8})\.", row.pop("file"))
        row["file_date"] = dt.datetime.strptime(dated[1], "%Y%m%d").date() if dated else None
        row["file_date_is"] = "fetched" if row["source"] in _FETCHED else "published"
    return sorted(rows, key=lambda r: list(registers.values()).index(r["part"]))


def refreshed_at(conn: Conn, hazard: str) -> dt.datetime | None:
    """When the sums were counted: they are a snapshot, made after an import."""
    row = conn.execute("SELECT max(refreshed_at) FROM exposure_static WHERE hazard = %s", [hazard]).fetchone()
    return row[0] if row else None


def single_scenarios(hazard: str) -> tuple[str, ...]:
    """The scenarios a single building can be asked for in, the worst first."""
    return FLOODS if hazard == "flood" else tuple(GRADES[hazard])


def buildings(
    conn: Conn,
    access: Access,
    *,
    hazard: str,
    scenario: str,
    municipality: int,
    use: str | None = None,
    limit: int = 1000,
) -> tuple[list[Row], int] | None:
    """The buildings of a municipality in a hazard, the worst and then the largest first, and how many there are.
    None when there is no such municipality. Residents are left out: they are an estimate that holds for a
    municipality, not for a house."""
    if not access.everything:
        raise PermissionError("single buildings are for admins")
    names = single_scenarios(hazard)
    asked = names[: names.index(scenario) + 1]
    params: dict[str, Any] = {"hazard": hazard, "municipality": municipality, "use": use, "limit": limit}
    if hazard == "flood":
        params["asked"] = list(asked)
        hit = """SELECT b.building_id, min(array_position(%(asked)s::text[], h.scenario)) AS worst
                   FROM building b JOIN hazard_zone h ON ST_Intersects(h.geom, b.geom)
                  WHERE b.municipality_id = %(municipality)s AND h.hazard = 'flood' AND h.scenario = ANY(%(asked)s)
                  GROUP BY 1"""
    else:
        grades = GRADES[hazard]
        params["least"] = grades[scenario]
        params["top"] = max(grades.values())
        hit = """SELECT b.building_id, (%(top)s - a.grade + 1) AS worst
                   FROM building b JOIN hazard_at a ON a.ref_id = b.building_id
                  WHERE b.municipality_id = %(municipality)s AND a.hazard = %(hazard)s AND a.subject = 'building'
                    AND a.grade >= %(least)s"""
    with conn.cursor(row_factory=dict_row) as cur:
        known = cur.execute(
            f"SELECT 1 FROM entity m WHERE m.entity_id = %s AND m.type = 'municipality' AND {access.clause('m.access_class')}",
            [municipality],
        ).fetchone()
        if known is None:
            return None
        rows = cur.execute(
            f"""WITH hit AS ({hit})
                SELECT b.building_id, ST_X(b.geom) AS lon, ST_Y(b.geom) AS lat, b.use, round(b.area_m2)::int AS area_m2,
                       b.floors, b.dwellings, b.built, hit.worst, count(*) OVER () AS total
                  FROM hit JOIN building b USING (building_id)
                 WHERE %(use)s::text IS NULL OR b.use = %(use)s
                 ORDER BY hit.worst, b.area_m2 DESC NULLS LAST, b.building_id LIMIT %(limit)s""",
            params,
        ).fetchall()
    total = int(rows[0]["total"]) if rows else 0
    return [
        {**{k: v for k, v in r.items() if k not in ("total", "worst")}, "worst": names[r["worst"] - 1]} for r in rows
    ], total
