"""python -m soca_fm.chat worker [--once]              the service: answers what people asked on the pages (D-205)
python -m soca_fm.chat trial [--send] [--most-usd X]  the questions of the trial; without --send nothing leaves.
                                                      Answers go to data/jobs/chat_trial.jsonl as they come; those over
                                                      closed data whole only to data/chat_closed/: never copy
                                                      these to another machine; they go after 7 days
python -m soca_fm.chat tool NAME JSON [--admin]       what a tool tells the model when somebody without an account asks, or
                                                      an admin; of closed data no value is in it; sends nothing
"""

import argparse
import io
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.auth.access import CLASSES, SCOPES, Access
from soca_fm.config import get_settings, value
from soca_fm.jobs import common as C

from . import kept, setup, trial, worker
from .tools import Desk


def _trial(send: bool, most_usd: float, file: Path | None = None, only: frozenset[str] = frozenset()) -> int:
    limits = setup()
    more = trial.read(file) if file else []
    with psycopg.connect(get_settings().database_url, autocommit=True, application_name="soca_fm.chat trial") as conn:
        conn.execute("SET statement_timeout = '20s'")
        if not send:
            for c in [*trial.cases(conn), *more]:
                if only and c.no not in only:
                    continue
                print(f"{c.no:>4}  {c.question}  [{c.wanted}]")
            print(f"model {limits.model or 'not set'}, at most {most_usd} USD; nothing was sent. To ask: --send")
            return 0
        if not limits.model or not value("SOCA_FM_OPENROUTER_KEY"):
            print("SOCA_FM_ASSIST_MODEL (or SOCA_FM_CHAT_MODEL) and the key are needed.")
            return 2
        bad = spent = 0.0
        here = kept.file()
        closed: dict[str, bool] = {}  # was a closed value read where one was asked for? else the check proves nothing
        with (C.JOBS / "chat_trial.jsonl").open("a", encoding="utf-8") as f:  # opened before anything is paid for

            def keep(answer: dict[str, Any]) -> None:
                f.write(
                    json.dumps({"at": round(time.time()), "model": limits.model, **answer}, ensure_ascii=False) + "\n"
                )
                f.flush()

            for a in trial.run(
                conn, limits, most_usd, keep, more=more, only=only, keep_here=lambda a: kept.write(here, a)
            ):
                if a["no"] in ("14a", "14c"):
                    closed[a["no"]] = bool(a.get("hidden"))
                spent += a.get("cost", 0.0)
                bad += len(a.get("leaked", ()))
                said = (
                    a.get("stopped") or f"{a.get('outcome')}, written by {a.get('written_by')}, {a.get('why') or '-'}"
                )
                print(f"{a['no']:>4}  {said}, {a.get('cost', 0):.4f} USD, {a.get('seconds', 0)} s")
    print(f"{spent:.4f} USD. Values of closed sources in what was sent: {int(bad)}. File: {f.name}")
    if here.exists():
        print(f"Whole answers over closed data, for somebody with the rights to read here and nowhere else: {here}")
    untried = [no for no, read in closed.items() if not read]
    if untried:
        print(f"NOT TESTED: no closed value was read in {', '.join(untried)}, so the 0 above proves nothing there.")
    return 1 if bad or untried else 0


def _tool(name: str, args: str, admin: bool = False) -> int:
    everything = Access(
        role="admin", via="session", scopes=frozenset(SCOPES), classes=frozenset(CLASSES), everything=True
    )
    with psycopg.connect(get_settings().database_url, autocommit=True, application_name="soca_fm.chat tool") as conn:
        conn.execute("SET statement_timeout = '20s'")
        began = time.monotonic()
        told = Desk(conn, everything if admin else Access.anonymous(), "en").run(name, json.loads(args))
    print(json.dumps(told, ensure_ascii=False, indent=1))
    print(f"{time.monotonic() - began:.1f} s, {len(json.dumps(told, ensure_ascii=False))} characters")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(
        prog="python -m soca_fm.chat", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("what", choices=["worker", "trial", "tool"])
    parser.add_argument("tool", nargs="*", metavar="NAME JSON", help="tool: which, and its arguments")
    parser.add_argument("--once", action="store_true", help="worker: answer what waits, then end")
    parser.add_argument("--send", action="store_true", help="trial: ask the model; only with the owner's yes")
    parser.add_argument(
        "--most-usd", type=float, default=trial.MOST_USD, help="trial: ends before this could be passed"
    )
    parser.add_argument("--admin", action="store_true", help="tool: as a person who may see everything")
    parser.add_argument("--file", type=Path, help="trial: a JSON file with more questions")
    parser.add_argument("--only", default="", help="trial: only these numbers, as 5,7,10")
    args = parser.parse_args(argv)
    if args.what != "worker" and isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.what == "tool":
        if len(args.tool) != 2:
            parser.error("tool needs a name and its arguments as JSON")
        return _tool(*args.tool, admin=args.admin)
    if args.what == "trial":
        return _trial(
            args.send, min(args.most_usd, trial.MOST_USD), args.file, frozenset(x for x in args.only.split(",") if x)
        )
    worker.run(passes=1 if args.once else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
