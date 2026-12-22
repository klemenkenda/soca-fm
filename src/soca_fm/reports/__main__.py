"""``python -m soca_fm.reports daily [--to ADDRESS ...] [--lang sl|en]``"""

from __future__ import annotations

import argparse
import logging
import sys

from . import REPORTS, Failed, make


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m soca_fm.reports", description="Make a report and mail it.")
    parser.add_argument("report", choices=sorted(REPORTS))
    parser.add_argument("--to", action="append", default=[], metavar="ADDRESS", help="mail it there; may be repeated")
    parser.add_argument("--lang", choices=("sl", "en"), default="sl")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        path = make(args.report, args.to, args.lang)
    except Failed as e:
        print(f"not made: {e}", file=sys.stderr)
        return 1
    print(f"{path}, {path.stat().st_size // 1024} KB, mails: {len(args.to)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
