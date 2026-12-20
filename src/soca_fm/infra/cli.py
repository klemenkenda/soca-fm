"""Command line of the infrastructure importers.

    python -m soca_fm.infra units [--layer municipalities ...]   the GURS spatial units -> entity
    python -m soca_fm.infra rivers [--again] [--open]            the DRSV river network -> river_edge,
                                                                 watercourses, gauges on them
    python -m soca_fm.infra downstream NAME                      the gauges below a gauge, in order
    python -m soca_fm.infra check                                the numbers of plan 12's checks

The raw files come from their connectors first (``python -m soca_fm.ingest gurs_rpe``,
``python -m soca_fm.ingest drsv_hidro --layers lines``).
"""

from __future__ import annotations

import argparse
import json
import logging

from soca_fm.config import get_settings
from soca_fm.registry import entities
from soca_fm.store import db

from . import rivers, units

log = logging.getLogger("soca_fm.infra")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.infra", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("units", help="municipalities, administrative units and settlements of the GURS register")
    p.add_argument(
        "--layer", action="append", choices=list(units.LAYERS), help="may be given several times; default: all"
    )
    p = sub.add_parser("rivers", help="the river network of the DRSV hydrography, and the gauges on it")
    p.add_argument("--again", action="store_true", help="import the file even if the table holds it already")
    p.add_argument("--open", action="store_true", help="list the gauges that could not be placed")
    p = sub.add_parser("downstream", help="the gauges below a gauge, with river kilometres")
    p.add_argument("name", help="the gauge's name as in the registry, e.g. 'Radovljica I'")
    sub.add_parser("check", help="the numbers of the acceptance checks")
    a = ap.parse_args(argv)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    with db.connect() as conn:
        if a.cmd == "units":
            entities.sync_types(conn)
            res = units.run(conn, get_settings().data_dir, a.layer)
            log.info("[units] %s", res)
            print(json.dumps(res))
        elif a.cmd == "rivers":
            entities.sync_types(conn)
            got = rivers.run(conn, get_settings().data_dir, a.again)
            open_ = got.pop("open")
            log.info("[rivers] %s", got)
            print(json.dumps(got))
            if a.open:
                for g in open_:
                    print(json.dumps(g, ensure_ascii=False))
        elif a.cmd == "downstream":
            found = conn.execute(
                "SELECT entity_id FROM entity WHERE type = 'monitoring_station' AND attrs->>'kind' = 'hydro' "
                "AND name = %s ORDER BY entity_id",
                [a.name],
            ).fetchall()
            if not found:
                raise SystemExit(f"no river gauge is called {a.name!r}")
            for (gauge,) in found:
                print(" -> ".join(f"{name} ({km:.1f} km)" for _i, name, km in rivers.downstream(conn, gauge)))
        else:
            print(json.dumps({**units.check(conn), "rivers": rivers.check(conn)}))
    return 0
