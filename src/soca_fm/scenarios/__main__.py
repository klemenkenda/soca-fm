"""python -m soca_fm.scenarios worker [--once]      the service: runs what the queue "scenario" holds"""

import argparse
import logging
import sys

from . import worker


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m soca_fm.scenarios", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("worker", help="run the scenarios that were asked for")
    p.add_argument("--once", action="store_true", help="one pass, then exit")
    args = ap.parse_args(argv)
    worker.run(passes=1 if args.once else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
