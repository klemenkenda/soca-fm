"""What lies in the hazard zones (plan 12, step 12), from ``exposure_static``: sums per municipality.

The table holds sums of buildings and of public entities only (``infra/exposure.py``), so its rows have no
class; the municipality's name comes from ``entity`` and is asked for with the caller's ``Access``.
"""

from __future__ import annotations

from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
# the connectors behind the numbers: zones, buildings, residents
_BEHIND = ("drsv_hidro", "gurs_kn", "census_grid")
SOURCES = {"flood": _BEHIND, "landslide": _BEHIND, "wildfire": ("zgs", *_BEHIND[1:])}
# hazard -> its scenarios; the first is the one answered when none is asked for
SCENARIOS = {
    "flood": ("Q100", "Q10", "Q500", "valid"),
    "landslide": ("high", "very_high", "medium", "valid"),
    "wildfire": ("high", "very_high", "medium", "low"),
}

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
    municipality: int | None = None,
    by: Literal["category", "municipality"] = "category",
) -> list[Row]:
    """By category: buildings by use and critical entities by type, in one municipality or in all. By municipality:
    the buildings of each municipality together."""
    params = {"hazard": hazard, "scenario": scenario, "municipality": municipality}
    where = "x.hazard = %(hazard)s AND x.scenario = %(scenario)s"
    if municipality is not None:
        where += " AND x.municipality_id = %(municipality)s"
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
