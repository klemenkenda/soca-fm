"""The indicators at the command line: the list, or one with its values, as an admin sees it."""

from __future__ import annotations

import argparse
import json
import sys

from soca_fm.auth import Access
from soca_fm.store import db
from soca_fm.store.queries import indicators as queries

from . import load


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m soca_fm.indicators", description=__doc__)
    parser.add_argument("code", nargs="?", help="one indicator; without it the list")
    args = parser.parse_args()
    known = load()
    if args.code is None:
        for i in known.values():
            print(f"{i.code:26} {i.kind:7} {i.scope or '-':4} {i.title_en}")
        return 0
    if args.code not in known or known[args.code].kind != "query":
        print("not an indicator that is worked out here", file=sys.stderr)
        return 2
    with db.connect() as conn:
        print(json.dumps(queries.VALUES[args.code](conn, Access.system()), default=str, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
