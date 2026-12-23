"""python -m soca_fm.chat worker [--once]    the service: answers what people asked on the pages (D-205)"""

import argparse
import logging

from . import worker


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m soca_fm.chat", description=__doc__)
    parser.add_argument("what", choices=["worker"])
    parser.add_argument("--once", action="store_true", help="answer what waits, then end")
    args = parser.parse_args(argv)
    worker.run(passes=1 if args.once else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
