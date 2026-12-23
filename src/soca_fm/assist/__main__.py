"""python -m soca_fm.assist worker [--once]    the service: assesses what somebody asked about (D-203)
python -m soca_fm.assist key                 the limit and use of the key at OpenRouter; sends nothing of ours
python -m soca_fm.assist measure             the simple rule on the past cases; asks nobody
python -m soca_fm.assist compare --models maker/a maker/b [--cases 8] --most-usd 0.5 [--dry]
                                             models about the same past cases; --dry: the text and the highest cost only
"""

import argparse
import json
import logging
import sys

import psycopg

from soca_fm.config import get_settings, value

from . import ask, bundle, cases, model, replay, worker


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(prog="python -m soca_fm.assist", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("worker", help="answer what was asked")
    p.add_argument("--once", action="store_true", help="one pass, then exit")
    sub.add_parser("key", help="the limit and use of the key")
    sub.add_parser("measure", help="the simple rule on the past cases")
    p = sub.add_parser("compare", help="ask several models about the same past cases")
    p.add_argument("--models", nargs="+", required=True)
    p.add_argument("--cases", type=int, default=8)
    p.add_argument("--most-usd", type=float, required=True)
    p.add_argument("--dry", action="store_true", help="ask nobody; show the first text and the highest cost")
    args = ap.parse_args(argv)
    if args.cmd == "key":
        key = value("SOCA_FM_OPENROUTER_KEY")
        print(model.key_state(key) if key else "SOCA_FM_OPENROUTER_KEY is not set")
        return 0
    if args.cmd in ("measure", "compare"):
        with psycopg.connect(get_settings().database_url, autocommit=True, connect_timeout=10) as conn:
            cases.refresh(conn, ask.account_names(conn))
            if args.cmd == "measure":
                out = replay.measure(conn)
            else:
                out = replay.compare(conn, args.models, args.cases, args.most_usd, dry=args.dry)
        text = out.pop("first_request", None)
        print(json.dumps(out, indent=1))
        if text:
            print(f"--- the first request, exactly ---\n{bundle.RULES}\n\n{text}")
        return 0
    worker.run(passes=1 if args.once else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
