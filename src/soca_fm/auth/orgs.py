"""Portals of organisations (D-233): an admin writes them from a file that is not in the repository.

    python -m soca_fm.auth org set example.json

    {"slug": "example", "title_en": "Example", "title_sl": "Primer",
     "group": "Example",                          whose members may open it; made when there is none
     "municipality": "Example", "neighbours": ["Next", 1234],        names or entity ids
     "dashboards": ["rivers"], "modules": ["situation", "sensors"],  in the order to show
     "boards": ["floods", "air-noise"],           dashboards made for portals (BOARDS), in the order to show
     "emblem": {"file": "example.svg", "alt_en": "...", "alt_sl": "..."},
     "grants": ["some_source"]}                   sources that are not public, opened to members in this area only

The file is the whole definition: what it leaves out is gone, the emblem and the grants too. A grant of a portal holds
at places in its municipality and the neighbours and nowhere else (D-236); it never opens a source for the country.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm import admins_only

from . import audit, groups
from .access import Access
from .errors import Forbidden

Conn = psycopg.Connection[Any]

MODULES = ("situation", "forecasts", "dashboards", "sensors", "map", "objects", "scenarios")
# the dashboards made for portals, as web/src/org/boards has them; what a municipality has no data for is not shown
BOARDS = ("air-noise", "traffic", "safety", "floods", "river-water", "city-traffic", "city-water")
SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?")
KEYS = frozenset(
    {
        "slug",
        "title_en",
        "title_sl",
        "group",
        "municipality",
        "neighbours",
        "dashboards",
        "boards",
        "modules",
        "emblem",
        "grants",
    }
)
NEIGHBOURS = 29  # with its own municipality as many as a filter of the API takes
EMBLEM_MOST = 256 * 1024  # bytes
PNG = b"\x89PNG\r\n\x1a\n"
# what an SVG may consist of: shapes, their colours and descriptions. Nothing that runs, links or loads
_SHAPES = frozenset(
    [
        "svg",
        "g",
        "defs",
        "symbol",
        "use",
        "title",
        "desc",
        "metadata",
        "path",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "style",
        "linearGradient",
        "radialGradient",
        "stop",
        "clipPath",
        "mask",
        "pattern",
    ]
)
_OUTSIDE = re.compile(r"@import|javascript:|expression\s*\(|url\(\s*['\"]?\s*(?!#)[^\s'\")]", re.I)


def _admin(by: Access) -> None:
    if not by.has_role("admin"):
        raise Forbidden("Only an admin may change portals.")


def picture(raw: bytes) -> str:
    """The type of an emblem. Raises ValueError for one that is too large, no SVG or PNG, or an SVG with more than a
    drawing in it. The answer that carries it lets nothing run either; this keeps such a file out in the first place."""
    if not raw or len(raw) > EMBLEM_MOST:
        raise ValueError(f"the emblem has {len(raw)} bytes; at most {EMBLEM_MOST} are taken")
    if raw.startswith(PNG):
        return "image/png"
    from soca_fm.ingest.xmlsafe import fromstring

    try:
        root = fromstring(raw)
    except (SyntaxError, ValueError) as exc:  # no XML, or one that declares entities
        raise ValueError("the emblem is neither a PNG nor an SVG that can be read") from exc
    svg = "{http://www.w3.org/2000/svg}"
    if root.tag != f"{svg}svg":
        raise ValueError("the emblem is not an SVG")
    for node in root.iter():
        tag = str(node.tag)
        if not tag.startswith(svg):  # notes of a drawing program: no browser draws them
            if tag.startswith("{http://www.w3.org/1999/xhtml}") or not tag.startswith("{"):
                raise ValueError(f"the emblem holds {tag}")
        elif tag.removeprefix(svg) not in _SHAPES:
            raise ValueError(f"the emblem holds <{tag.removeprefix(svg)}>, which is no shape")
        if _OUTSIDE.search(node.text or "") and tag == f"{svg}style":
            raise ValueError("the emblem's style loads something from elsewhere")
        for name, value in node.attrib.items():
            word = name.rpartition("}")[2].lower()
            if word.startswith("on") or (word == "href" and not value.startswith("#")) or _OUTSIDE.search(value):
                raise ValueError(f"the emblem's attribute {word} runs or loads something")
    return "image/svg+xml"


def _town(conn: Conn, given: Any) -> int:
    """The entity id of a municipality, by its id or by its name."""
    column = "entity_id" if isinstance(given, int) else "name"
    found = conn.execute(
        f"SELECT entity_id FROM entity WHERE type = 'municipality' AND {column} = %s", [given]
    ).fetchall()
    if len(found) != 1:
        raise LookupError(f"{len(found)} municipalities are called {given!r}; one is needed")
    return int(found[0][0])


def _texts(what: dict[str, Any], key: str) -> list[str]:
    value = what.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value) or len(set(value)) < len(value):
        raise ValueError(f"{key} is a list of different names")
    return value


def _sources(conn: Conn, names: list[str]) -> dict[str, int]:
    """{name: id} of the sources a portal may open: known, neither for admins only nor internal."""
    if shut := [n for n in names if admins_only.named(n)]:
        raise ValueError(f"{len(shut)} of the grants cannot be given: a source for admins only")
    found = conn.execute("SELECT name, source_id, access_class FROM source WHERE name = ANY(%s)", [names]).fetchall()
    if gone := sorted(set(names) - {str(r[0]) for r in found}):
        raise LookupError(f"no such source: {', '.join(gone)}")
    if inside := sorted(str(r[0]) for r in found if r[2] == "internal"):
        raise ValueError(f"internal, not to be opened: {', '.join(inside)}")
    return {str(r[0]): int(r[1]) for r in found}


def put(conn: Conn, by: Access, what: dict[str, Any], emblem: bytes | None = None) -> str:
    """Write a portal as ``what`` describes it, in place of the one of that slug. Returns the slug."""
    _admin(by)
    if unknown := set(what) - KEYS:
        raise ValueError(f"unknown: {', '.join(sorted(unknown))}")
    for key in ("slug", "title_en", "title_sl", "group"):
        if not isinstance(what.get(key), str) or not what[key].strip():
            raise ValueError(f"{key} is missing")
    slug = what["slug"]
    if not SLUG.fullmatch(slug):
        raise ValueError("the slug has small letters, digits and hyphens")
    modules = _texts(what, "modules")
    if wrong := [m for m in modules if m not in MODULES]:
        raise ValueError(f"no such module: {', '.join(wrong)}; there are {', '.join(MODULES)}")
    dashboards = _texts(what, "dashboards")
    there = {r[0] for r in conn.execute("SELECT slug FROM dashboard WHERE slug = ANY(%s)", [dashboards]).fetchall()}
    if gone := [d for d in dashboards if d not in there]:
        raise LookupError(f"no such dashboard: {', '.join(gone)}")
    boards = _texts(what, "boards")
    if wrong := [b for b in boards if b not in BOARDS]:
        raise ValueError(f"no such board: {', '.join(wrong)}; there are {', '.join(BOARDS)}")
    if both := sorted(set(boards) & set(dashboards)):
        raise ValueError(f"both a board and a dashboard, which have one address: {', '.join(both)}")
    own = _town(conn, what.get("municipality"))
    around = [_town(conn, n) for n in what.get("neighbours", [])]
    if own in around or len(set(around)) < len(around) or len(around) > NEIGHBOURS:
        raise ValueError(f"neighbours are at most {NEIGHBOURS} different municipalities besides its own")
    grants = _sources(conn, _texts(what, "grants"))
    drawn = [None] * 4
    if emblem is not None:
        alts = [str((what.get("emblem") or {}).get(k) or "").strip() for k in ("alt_en", "alt_sl")]
        if not all(alts):
            raise ValueError("the emblem needs alt_en and alt_sl: what it shows, in words")
        drawn = [emblem, picture(emblem), *alts]  # type: ignore[list-item]
    name = what["group"].strip()
    row = conn.execute("SELECT group_id FROM user_group WHERE name = %s", [name]).fetchone()
    group = int(row[0]) if row else groups.create(conn, by, name, f"Members of the portal {slug}")
    values = [
        slug,
        what["title_en"].strip(),
        what["title_sl"].strip(),
        group,
        own,
        around,
        dashboards,
        boards,
        modules,
        *drawn,
    ]
    conn.execute(
        """INSERT INTO org (slug, title_en, title_sl, group_id, municipality_id, neighbour_ids, dashboards, boards, modules,
                            emblem, emblem_type, emblem_alt_en, emblem_alt_sl)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (slug) DO UPDATE SET title_en = excluded.title_en, title_sl = excluded.title_sl,
             group_id = excluded.group_id, municipality_id = excluded.municipality_id,
             neighbour_ids = excluded.neighbour_ids, dashboards = excluded.dashboards, boards = excluded.boards, modules = excluded.modules,
             emblem = excluded.emblem, emblem_type = excluded.emblem_type, emblem_alt_en = excluded.emblem_alt_en,
             emblem_alt_sl = excluded.emblem_alt_sl, updated_at = now()""",
        values,
    )
    conn.execute("DELETE FROM org_grant g USING org o WHERE g.org_id = o.org_id AND o.slug = %s", [slug])
    conn.execute(
        "INSERT INTO org_grant (org_id, source_id) SELECT o.org_id, unnest(%s::int[]) FROM org o WHERE o.slug = %s",
        [list(grants.values()), slug],
    )
    said = {"group": group, "emblem": emblem is not None, "grants": sorted(grants), "municipalities": [own, *around]}
    audit.write(conn, by, "org.set", f"org:{slug}", said)
    return str(slug)


def put_file(conn: Conn, by: Access, path: Path) -> str:
    """As ``put``, from a JSON file; the emblem's file is named from the folder of that file."""
    what = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(what, dict):
        raise ValueError("the file holds one portal, as an object")
    drawn = what.get("emblem")
    if drawn is not None and (not isinstance(drawn, dict) or not isinstance(drawn.get("file"), str)):
        raise ValueError("emblem has file, alt_en and alt_sl")
    return put(conn, by, what, (path.parent / drawn["file"]).read_bytes() if drawn else None)


def remove(conn: Conn, by: Access, slug: str) -> bool:
    """The portal goes; its group, the people and their grants stay."""
    _admin(by)
    gone = conn.execute("DELETE FROM org WHERE slug = %s", [slug]).rowcount > 0
    if gone:
        audit.write(conn, by, "org.remove", f"org:{slug}")
    return gone


def list_all(conn: Conn, by: Access) -> list[dict[str, Any]]:
    _admin(by)
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            """SELECT o.slug, o.title_en, g.name AS "group", e.name AS municipality, cardinality(o.neighbour_ids) AS neighbours,
                      (SELECT count(*) FROM user_group_member m WHERE m.group_id = o.group_id) AS members,
                      ARRAY(SELECT s.name FROM org_grant x JOIN source s USING (source_id) WHERE x.org_id = o.org_id ORDER BY 1) AS grants,
                      o.emblem IS NOT NULL AS emblem, o.updated_at
                 FROM org o JOIN entity e ON e.entity_id = o.municipality_id AND e.type = 'municipality' LEFT JOIN user_group g USING (group_id)
                ORDER BY o.slug"""
        ).fetchall()
