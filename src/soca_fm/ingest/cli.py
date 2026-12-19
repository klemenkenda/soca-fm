"""Command-line entry point: ``python -m soca_fm.ingest <source> [options]``.

``python -m soca_fm.ingest list`` shows all sources, domains and auth requirements.
"""
from __future__ import annotations

import argparse
import importlib
import pkgutil
import logging
import sys
import time

from .common import setup_logging


def discover() -> dict:
    mods = {}
    pkg = importlib.import_module(__package__)
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_") or info.name in {"cli", "common", "geo"}:
            continue
        try:
            m = importlib.import_module(f"{__package__}.{info.name}")
        except Exception as e:      # one broken source must not stop the others (live pollers!)
            logging.getLogger("soca_fm.ingest").warning("source %s not available: %s: %s", info.name, type(e).__name__, e)
            continue
        if hasattr(m, "NAME") and hasattr(m, "run"):
            mods[m.NAME] = m
    return dict(sorted(mods.items()))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):      # a Windows console in a legacy code page: "→" must not end the run
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    mods = discover()
    p = argparse.ArgumentParser(prog="python -m soca_fm.ingest", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="source", required=True)
    sub.add_parser("list", help="list available sources")
    for name, m in mods.items():
        sp = sub.add_parser(name, help=m.DESCRIPTION, description=m.DESCRIPTION)
        m.add_arguments(sp)
        sp.add_argument("--repeat-minutes", type=float, default=None,
                        help="run again every N minutes, forever (generic refresh loop for any source)")
    args = p.parse_args(argv)
    setup_logging(args.verbose)
    if args.source == "list":
        w = max(map(len, mods), default=4)
        for name, m in sorted(mods.items(), key=lambda kv: (kv[1].DOMAIN, kv[0])):
            print(f"{m.DOMAIN:<9} {name:<{w}}  auth: {m.AUTH or 'none'}")
            print(f"{'':<9} {'':<{w}}  {m.DESCRIPTION}")
        return 0
    if not args.repeat_minutes:
        mods[args.source].run(args)
        return 0
    log = logging.getLogger("soca_fm.ingest")
    while True:   # generic refresh loop: a failed round is logged and retried next round
        try:
            mods[args.source].run(args)
        except Exception as e:
            log.error("%s failed: %s", args.source, e)
        log.info("%s: next run in %.0f min", args.source, args.repeat_minutes)
        time.sleep(args.repeat_minutes * 60)


if __name__ == "__main__":
    sys.exit(main())
