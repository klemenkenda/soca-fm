"""Command line of the infrastructure importers.

    python -m soca_fm.infra units [--layer municipalities ...]   the GURS spatial units -> entity
    python -m soca_fm.infra check                                the numbers of plan 12's checks

The raw files come from their connectors first (``python -m soca_fm.ingest gurs_rpe``).
"""

from __future__ import annotations

import argparse
import json
import logging

from soca_fm.config import get_settings
from soca_fm.registry import entities
from soca_fm.store import db

from . import units

log = logging.getLogger("soca_fm.infra")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.infra", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("units", help="municipalities, administrative units and settlements of the GURS register")
    p.add_argument(
        "--layer", action="append", choices=list(units.LAYERS), help="may be given several times; default: all"
    )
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
        else:
            print(json.dumps(units.check(conn)))
    return 0
