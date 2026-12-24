"""Command line of the registry.

    python -m soca_fm.registry sync [--source X ...] [--dry-run]   files -> tables
                                                                   and an end for fuel stations that are gone
    python -m soca_fm.registry fuel [--dry]                        only that; --dry: who would end, nothing written
    python -m soca_fm.registry review [--limit N]                  what a person should look at
    python -m soca_fm.registry lock KEY [--unlock]                 keep a series row as edited by hand
    python -m soca_fm.registry inventory [--out FILE]              what the store holds, per source -> docs/INVENTORY.md
    python -m soca_fm.registry quantities                          write quantities.csv anew from the
                                                                   semantic table (hand edits are kept)

``review`` is the to-do list for the semantic table, ``quantities.csv`` and ``overrides.csv``.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.config import get_settings
from soca_fm.store import db

from . import fuel, inventory, licences, normalise, quantities, removal, sync

log = logging.getLogger("soca_fm.registry")


def _table(rows: list[tuple[Any, ...]], header: tuple[str, ...]) -> str:
    cells = [tuple("" if v is None else str(v) for v in r) for r in rows]
    width = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h) for i, h in enumerate(header)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(header, width, strict=True))]
    lines += ["  ".join(v.ljust(w) for v, w in zip(r, width, strict=True)) for r in cells]
    return "\n".join(line.rstrip() for line in lines)


def review(conn: psycopg.Connection[Any], limit: int = 20) -> str:
    """The report of ``review``: counts per source, then the lists behind them."""
    out = []
    rows = conn.execute(
        """
        SELECT s.name, count(*), count(*) FILTER (WHERE r.needs_review),
               count(*) FILTER (WHERE r.quantity_id IS NULL), count(*) FILTER (WHERE r.entity_id IS NULL),
               count(*) FILTER (WHERE r.unit IS NULL), count(*) FILTER (WHERE (r.meta->>'locked')::boolean)
          FROM series r JOIN source s USING (source_id) GROUP BY 1 ORDER BY 1
        """
    ).fetchall()
    out.append(
        "Series per source\n"
        + _table(rows, ("source", "series", "review", "no quantity", "no entity", "no unit", "locked"))
    )
    total = sum(r[1] for r in rows)
    flagged = sum(r[2] for r in rows)
    out.append(f"{total:,} series, {flagged:,} to review ({100 * flagged / total:.2f} %)" if total else "no series")

    rows = conn.execute(
        """
        SELECT s.name, why, count(*), min(r.key)
          FROM series r JOIN source s USING (source_id), jsonb_array_elements_text(r.meta->'review') AS why
         WHERE r.needs_review GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2 LIMIT %s
        """,
        [limit],
    ).fetchall()
    out.append("Why series need a review\n" + _table(rows, ("source", "reason", "series", "for example")))

    rows = conn.execute(
        """
        SELECT s.name, r.variable, count(*), min(r.key)
          FROM series r JOIN source s USING (source_id)
         WHERE r.quantity_id IS NULL AND r.kind NOT IN ('statistic', 'metadata')
         GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2 LIMIT %s
        """,
        [limit],
    ).fetchall()
    out.append(
        "Variables without a quantity (add quantity_code in semantics.csv)\n"
        + _table(rows, ("source", "variable", "series", "for example"))
    )

    rows = conn.execute(
        "SELECT r.unit, count(*), min(r.key) FROM series r WHERE r.unit IS NOT NULL AND NOT (r.unit = ANY(%s)) "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT %s",
        [sorted(normalise.UNITS), limit],
    ).fetchall()
    out.append(
        "Units outside the vocabulary (registry/normalise.py)\n" + _table(rows, ("unit", "series", "for example"))
    )

    rows = conn.execute(
        """
        SELECT e.type, coalesce(e.attrs->>'kind', ''), count(*), count(*) FILTER (WHERE e.geom IS NULL),
               count(*) FILTER (WHERE e.geom_quality IN ('approximate', 'settlement')),
               count(*) FILTER (WHERE e.attrs ? 'merged_from'), count(*) FILTER (WHERE e.attrs ? 'merged_into')
          FROM entity e GROUP BY 1, 2 ORDER BY 1, 2
        """
    ).fetchall()
    out.append(
        "Entities\n"
        + _table(rows, ("type", "kind", "entities", "no geometry", "approximate", "merged from others", "merged away"))
    )

    rows = conn.execute(
        """
        SELECT e.entity_id, e.name, e.attrs->>'origin',
               (SELECT string_agg(m->>'scheme' || ':' || (m->>'code') || ' ' || coalesce(m->>'name', '') || ' ['
                                  || coalesce(m->>'rule', '') || coalesce(', ' || (m->>'distance_m') || ' m', '') || ']',
                                  '; ')
                  FROM jsonb_array_elements(e.attrs->'merged_from') m)
          FROM entity e WHERE e.attrs ? 'merged_from' ORDER BY 2 LIMIT %s
        """,
        [limit],
    ).fetchall()
    out.append(
        "Merged entities (undo one with a split row in overrides.csv)\n"
        + _table(rows, ("id", "name", "named by", "merged from"))
    )
    return "\n\n".join(out)


def lock(conn: psycopg.Connection[Any], key: str, locked: bool = True) -> bool:
    """Mark a series as edited by hand: a sync then leaves the whole row alone."""
    cur = conn.execute(
        "UPDATE series SET meta = CASE WHEN %s THEN meta || '{\"locked\": true}'::jsonb ELSE meta - 'locked' END "
        "WHERE key = %s",
        [locked, key],
    )
    return cur.rowcount == 1


def fuel_stations(dry: bool) -> int:
    try:
        with db.connect() as conn, conn.transaction():
            got = fuel.settle(conn, get_settings().data_dir / "raw", dry)
    except fuel.Refused as why:
        log.error("%s", why)
        return 1
    if dry or any(got.values()):
        log.info("fuel stations: %d ended, %d exist again%s", got["ended"], got["back"], " (dry run)" if dry else "")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.registry", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("sync", help="bring the tables in line with the files")
    p.add_argument("--source", action="append", help="only the series of this source (may be repeated)")
    p.add_argument("--dry-run", action="store_true", help="do everything, then roll back")
    p.add_argument("--force", action="store_true", help="also sources whose metadata file did not change")
    p = sub.add_parser("fuel", help="end the fuel stations that are no longer on the provider's list")
    p.add_argument("--dry", action="store_true", help="only name them")
    p = sub.add_parser("review", help="what a person should look at")
    p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("lock", help="keep a series row as edited by hand")
    p.add_argument("key")
    p.add_argument("--unlock", action="store_true")
    sub.add_parser("quantities", help="write quantities.csv anew from the semantic table")
    p = sub.add_parser("inventory", help="write docs/INVENTORY.md from the database")
    p.add_argument("--out", type=Path, default=inventory.OUT)
    p = sub.add_parser("licences", help="write docs/LICENCES.md anew from the connectors")
    p.add_argument("--check", action="store_true", help="only say whether the file is current")
    p = sub.add_parser("remove", help="delete a source for admins only and all that was collected of it")
    p.add_argument("source")
    p.add_argument("--yes", action="store_true", help="delete; without it the command only shows what there is")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if a.command == "quantities":
        log.info("wrote %s", quantities.write())
        return 0
    if a.command == "licences":
        if a.check:
            if not licences.current():
                log.error("docs/LICENCES.md is not current: run `python -m soca_fm.registry licences`")
                return 1
            return 0
        log.info("wrote %s", licences.write())
        return 0
    if not get_settings().database_url:  # this installation has no database (as jobs.supervisor reads it)
        log.info("SOCA_FM_DATABASE_URL is not set: nothing to do")
        return 0
    try:
        if a.command == "fuel":
            return fuel_stations(a.dry)
        if a.command == "sync":
            with db.connect() as conn:
                may = conn.execute("SELECT has_database_privilege(current_database(), 'TEMPORARY')").fetchone()
            if not (may and may[0]):
                log.error(
                    "this role may not create temporary tables in the database: run "
                    "`python -m soca_fm.store.admin bootstrap` once (DEPLOYMENT.md, Database)"
                )
                return 1
            res = sync(get_settings().data_dir / "raw", only=a.source, dry_run=a.dry_run, force=a.force)
            if res.get("unchanged"):
                log.info("no metadata file and no rule changed: nothing to do (%s s)", res["seconds"])
                return fuel_stations(a.dry_run)
            e = res["entities"]
            log.info(
                "%s%d sources, %d quantities, %d entity types changed; entities: %d in all, %d new, %d changed, "
                "%d codes written, %d merged; %d region outlines, %d road sections placed",
                "DRY RUN, nothing kept: " if a.dry_run else "",
                res["sources"],
                res["quantities"],
                res["entity_types"],
                e["entities"],
                e["created"],
                e["updated"],
                e["xrefs"],
                e["merged"],
                res["regions"],
                res["sections"],
            )
            for name, n in res["series"].items():
                if n:
                    log.info("  %-18s %7d of %7d series written or changed", name, n, res["read"][name])
            log.info("%d series written or changed in %s s", sum(res["series"].values()), res["seconds"])
            return fuel_stations(a.dry_run)
        with db.connect() as conn:
            if a.command == "review":
                print(review(conn, a.limit))
                return 0
            if a.command == "remove":
                try:
                    act = removal.remove if a.yes else removal.plan
                    print(removal.said(act(conn, a.source, get_settings().data_dir), a.yes))
                except removal.Refused as why:
                    log.error("nothing was deleted: %s", why)
                    return 1
                return 0
            if a.command == "inventory":
                log.info("wrote %s", inventory.write(conn, a.out))
                return 0
            if not lock(conn, a.key, not a.unlock):
                log.error("no series with the key %s", a.key)
                return 1
            return 0
    finally:
        db.close()
