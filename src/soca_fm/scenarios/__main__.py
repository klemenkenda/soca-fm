"""python -m soca_fm.scenarios worker [--once]      the service: runs what the queue "scenario" holds
python -m soca_fm.scenarios breaks [--force]     the state roads on which one break does the most, when a register changed
"""

import argparse
import logging
import sys

from soca_fm.jobs.common import low_priority

from . import breaks, worker


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m soca_fm.scenarios", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("worker", help="run the scenarios that were asked for")
    p.add_argument("--once", action="store_true", help="one pass, then exit")
    p = sub.add_parser("breaks", help="rank the state roads by what a single break does")
    p.add_argument("--force", action="store_true", help="also when nothing behind it changed")
    args = ap.parse_args(argv)
    if args.cmd == "breaks":
        low_priority()
        logging.getLogger("soca_fm.scenarios.breaks").info(breaks.run(force=args.force))
        return 0
    worker.run(passes=1 if args.once else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
