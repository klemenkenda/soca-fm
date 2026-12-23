"""The plants and lines that ENTSO-E's outages name by their EIC code (plan 12, step 15).

``events/eic.csv`` is a table kept by hand from ENTSO-E's public lists of EIC codes (kinds W and T, read on
2026-12-21), for the codes of Slovenia:

plant   a power plant that no register here holds: made as an entity in its municipality, **without a position**
        (no open register gives one), so no hazard layer counts it
known   a plant that is here already; ``target`` is its ``attrs.origin``
unit    a unit of a plant; ``target`` is the plant's EIC
line    a line; ``target`` its name in the cadastre of public infrastructure, ``kv`` the voltage. Without a target the
        code only has a name: the cadastre has no such line, or today's grid is another

Each code is written to ``entity_xref`` (scheme ``eic``). The importer of the outages then links its events
(``events.links``). Run it after ``infra utilities``; a line not found is counted.
"""

from __future__ import annotations

from typing import Any

import psycopg

from soca_fm.events import outages

SCHEME = "eic"
Conn = psycopg.Connection[Any]
_PLANT = """
INSERT INTO entity (type, name, parent_id, access_class, attrs)
SELECT 'power_plant', %(name)s, (SELECT entity_id FROM entity WHERE type = 'municipality' AND name = %(place)s ORDER BY 1 LIMIT 1),
       'public', jsonb_build_object('origin', 'eic:' || %(eic)s::text)
 WHERE NOT EXISTS (SELECT 1 FROM entity WHERE type = 'power_plant' AND attrs->>'origin' = 'eic:' || %(eic)s::text)
"""
_LINE = """
SELECT min(entity_id) FROM entity WHERE type = 'power_line' AND name = %s AND attrs->'register'->>'voltage_kv' = %s
"""
_XREF = """
INSERT INTO entity_xref (entity_id, scheme, code) VALUES (%s, 'eic', %s)
ON CONFLICT (scheme, code) DO UPDATE SET entity_id = EXCLUDED.entity_id WHERE entity_xref.entity_id <> EXCLUDED.entity_id
"""


def run(conn: Conn) -> dict[str, Any]:
    found: dict[str, int] = {}
    created, missing = 0, []
    with conn.transaction():
        for r in outages.codes().values():  # plants stand before their units in the table
            entity = None
            if r["kind"] == "plant":
                created += conn.execute(_PLANT, {"name": r["name"], "place": r["target"], "eic": r["eic"]}).rowcount
            if r["kind"] in ("plant", "known"):
                origin = "eic:" + r["eic"] if r["kind"] == "plant" else r["target"]
                entity = conn.execute(
                    "SELECT min(entity_id) FROM entity WHERE type = 'power_plant' AND attrs->>'origin' = %s", [origin]
                ).fetchone()
            elif r["kind"] == "unit":
                entity = (found.get(r["target"]),)
            elif r["target"]:
                entity = conn.execute(_LINE, [r["target"], r["kv"]]).fetchone()
            else:
                continue
            if entity is None or entity[0] is None:
                missing.append(r["eic"])
                continue
            found[r["eic"]] = entity[0]
            conn.execute(_XREF, [entity[0], r["eic"]])
    return {"codes": len(found), "plants_created": created, "missing": missing}


def check(conn: Conn) -> dict[str, Any]:
    row = conn.execute(
        """SELECT count(*), count(*) FILTER (WHERE entity_id IS NOT NULL) FROM event
            WHERE type LIKE 'grid_outage%%' AND attrs->>'eic' = ANY(%s)""",
        [list(outages.codes())],
    ).fetchone()
    assert row is not None
    return {"outages_of_known_codes": row[0], "linked": row[1]}
