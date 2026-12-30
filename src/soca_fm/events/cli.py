"""Command line of the events.

    python -m soca_fm.events types                              event_types.csv -> event_type
    python -m soca_fm.events backfill --kind accidents [...]    raw files -> event, what is not in yet
    python -m soca_fm.events backfill --kind road --again       every file again (the importer changed)
    python -m soca_fm.events reconcile                          the kinds already started: what the notices missed
    python -m soca_fm.events status                             events per source and type
    python -m soca_fm.events counts                             events per day and municipality -> series (nightly job)
    python -m soca_fm.events ill [--apply]                      live 112 rows of ill people: take away the place
    python -m soca_fm.events link [--source police_accidents]   old events to their municipality and road (D-073)

New files reach the store through the loader (``soca_fm.store.loader``); this is for the history
and for repairs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys

from soca_fm.store import db

from . import counts, files, interventions, links, store

log = logging.getLogger("soca_fm.events")

_STATUS = """
SELECT s.name, e.type, count(*), min(e.t_start), max(e.t_start), count(e.geom), max(e.last_seen)
  FROM event e JOIN source s USING (source_id) GROUP BY 1, 2 ORDER BY 1, 2
"""


def _ill(apply: bool) -> dict[str, int | bool | str]:
    """The live 112 rows that turned out to be help with ill people. Told are only counts, and kept are only the ids of
    the events: a copy of the places would keep what is to go."""
    from soca_fm.store import loader

    with db.connect() as conn, conn.transaction():
        found = interventions.left_over(conn)
        out: dict[str, int | bool | str] = {
            "rows": len(found),
            "with_place": sum(p for _, p, _ in found),
            "with_name": sum(n for _, _, n in found),
            "applied": apply,
        }
        if apply and found:
            path = loader.data_dir() / "repair" / "ill-places" / f"{dt.datetime.now(dt.UTC):%Y%m%dT%H%M%S}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"event_ids": [i for i, _, _ in found]}), encoding="utf-8")
            out |= {"changed": interventions.no_place(conn), "ids": path.name}
            conn.execute("SELECT pg_notify('obs_loaded', 'sos112')")  # the answers kept by the API are out of date
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.events", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("types", help="write the event types into the database")
    p = sub.add_parser("backfill", help="read the raw files of a kind that are not in the store")
    p.add_argument("--kind", required=True, action="append", choices=[*files.NAMES, "all"],
                   help="may be given several times")  # fmt: skip
    p.add_argument("--limit", type=int, help="stop after this many files (to measure)")
    p.add_argument("--again", action="store_true", help="every file, whatever the ledger says")
    sub.add_parser("reconcile", help="for the kinds already started: files the notices did not bring")
    sub.add_parser("counts", help="count the events per day, for the country and every municipality, into series")
    sub.add_parser("status", help="events per source and type")
    p = sub.add_parser("ill", help="live 112 rows that the report calls help with ill people: how many have a place")
    p.add_argument("--apply", action="store_true", help="take it away; without this nothing is written")
    p = sub.add_parser(
        "link", help="events written before to their municipality and, accidents and road events, their road"
    )
    p.add_argument("--source", action="append", help="only this source; may be given several times")
    a = ap.parse_args(argv)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    try:
        if a.cmd == "types":
            with db.connect() as conn:
                print(f"{store.sync_types(conn)} event types written or changed")
            return 0
        if a.cmd == "backfill":
            failed = 0
            for name in files.NAMES if "all" in a.kind else a.kind:
                res = files.backfill(name, a.limit, a.again)
                log.info("[%s] backfill: %s", name, res)
                print(json.dumps(res))
                failed += res["failed"]
            return 1 if failed else 0
        if a.cmd == "link":
            with db.connect() as conn:
                print(json.dumps(links.backfill(conn, a.source)))
                print(json.dumps(links.check(conn)))
            return 0
        if a.cmd == "ill":
            print(json.dumps(_ill(a.apply)))
            return 0
        if a.cmd == "counts":
            with db.connect() as conn:
                print(json.dumps(counts.run(conn)))
            return 0
        if a.cmd == "reconcile":
            rec = files.reconcile()
            print(json.dumps(rec, default=str))
            return 1 if any(r["failed"] for r in rec.values()) else 0
        with db.connect() as conn:
            for row in conn.execute(_STATUS):
                print(json.dumps(dict(zip(("source", "type", "events", "first", "last", "with_place", "last_seen"), row, strict=True)), default=str))  # fmt: skip
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
