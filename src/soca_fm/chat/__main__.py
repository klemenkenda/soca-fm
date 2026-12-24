"""python -m soca_fm.chat worker [--once]              the service: answers what people asked on the pages (D-205)
python -m soca_fm.chat trial [--send] [--most-usd X]  the 15 questions of the trial; without --send nothing leaves.
                                                      Answers go to data/jobs/chat_trial.jsonl as they come
"""

import argparse
import io
import json
import logging
import sys
import time
from typing import Any

import psycopg

from soca_fm.config import get_settings, value
from soca_fm.jobs import common as C

from . import setup, trial, worker


def _trial(send: bool, most_usd: float) -> int:
    limits = setup()
    with psycopg.connect(get_settings().database_url, autocommit=True, application_name="soca_fm.chat trial") as conn:
        conn.execute("SET statement_timeout = '20s'")
        if not send:
            for c in trial.cases(conn):
                print(f"{c.no:>4}  {c.question}  [{c.wanted}]")
            print(f"model {limits.model or 'not set'}, at most {most_usd} USD; nothing was sent. To ask: --send")
            return 0
        if not limits.model or not value("SOCA_FM_OPENROUTER_KEY"):
            print("SOCA_FM_ASSIST_MODEL (or SOCA_FM_CHAT_MODEL) and the key are needed.")
            return 2
        bad = spent = 0.0
        with (C.JOBS / "chat_trial.jsonl").open("a", encoding="utf-8") as f:  # opened before anything is paid for

            def keep(answer: dict[str, Any]) -> None:
                f.write(
                    json.dumps({"at": round(time.time()), "model": limits.model, **answer}, ensure_ascii=False) + "\n"
                )
                f.flush()

            for a in trial.run(conn, limits, most_usd, keep):
                spent += a.get("cost", 0.0)
                bad += len(a.get("leaked", ()))
                said = (
                    a.get("stopped") or f"{a.get('outcome')}, written by {a.get('written_by')}, {a.get('why') or '-'}"
                )
                print(f"{a['no']:>4}  {said}, {a.get('cost', 0):.4f} USD, {a.get('seconds', 0)} s")
    print(f"{spent:.4f} USD. Values of closed sources in what was sent: {int(bad)}. File: {f.name}")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(
        prog="python -m soca_fm.chat", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("what", choices=["worker", "trial"])
    parser.add_argument("--once", action="store_true", help="worker: answer what waits, then end")
    parser.add_argument("--send", action="store_true", help="trial: ask the model; only with the owner's yes")
    parser.add_argument(
        "--most-usd", type=float, default=trial.MOST_USD, help="trial: ends before this could be passed"
    )
    args = parser.parse_args(argv)
    if args.what == "trial":
        if isinstance(sys.stdout, io.TextIOWrapper):
            sys.stdout.reconfigure(encoding="utf-8")
        return _trial(args.send, min(args.most_usd, trial.MOST_USD))
    worker.run(passes=1 if args.once else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
