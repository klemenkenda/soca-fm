"""Command line of the rules.

    python -m soca_fm.rules sync                 rules.csv -> table rule
    python -m soca_fm.rules check [--now T]      what one pass over everything would open: nothing is kept
    python -m soca_fm.rules run [--quiet]        the service: a pass after every load (started by the scheduler);
                                                 --quiet writes alerts and tells nobody
    python -m soca_fm.rules status               open alerts per rule
    python -m soca_fm.rules replay --start A --end B [--step 30min] [--rules a,b] [--out report.md]
                                                 the rules over a stretch of the past; the real tables stay as they are

``check`` writes the rules of the file and the alerts of one pass inside a transaction and takes it
back at the end: it shows what a change of rules.csv would do before anything does it.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

import pandas as pd
import psycopg

from soca_fm.config import get_settings
from soca_fm.store import db

from . import engine, replay, table

log = logging.getLogger("soca_fm.rules")

_STATUS = """
SELECT r.code, r.class, r.level, r.enabled, count(a.alert_id) FILTER (WHERE a.state <> 'closed') AS open,
       count(a.alert_id) AS ever, max(a.opened_at) AS newest
  FROM rule r LEFT JOIN alert a USING (rule_id) GROUP BY r.rule_id ORDER BY r.rule_id
"""
_WOULD = """
SELECT r.code, a.level, a.state, a.title, a.opened_at, a.closed_at, a.last_value, a.peak_value,
       a.evidence->>'threshold' AS threshold, a.evidence->>'closed_reason' AS reason
  FROM alert a JOIN rule r USING (rule_id) ORDER BY r.rule_id, a.state DESC, a.opened_at
"""


def check(now: str | None, examples: int) -> int:
    """One pass over everything, as of ``now``; printed, then taken back."""
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    with psycopg.connect(url, connect_timeout=10, application_name="soca_fm.rules check") as conn:
        try:
            before = conn.execute("SELECT count(*) FROM alert").fetchone()
            if before and before[0]:
                print(f"note: {before[0]} alerts are in the table; only what is new is shown as opened")
            table.sync(conn)
            stats = engine.run_pass(conn, now=pd.Timestamp(now, tz="UTC") if now else None, notify=False)
            print(json.dumps({"now": stats.now.isoformat(), **dict(sorted(stats.n.items()))}))
            shown: dict[tuple[str, str], int] = {}
            for code, level, state, title, opened, closed, last, peak, threshold, reason in conn.execute(_WOULD):
                k = (code, state)
                shown[k] = shown.get(k, 0) + 1
                if shown[k] <= examples:
                    print(json.dumps({"rule": code, "level": level, "state": state, "title": title,
                                      "opened_at": opened, "closed_at": closed, "last": last, "peak": peak,
                                      "threshold": threshold, "reason": reason}, default=str, ensure_ascii=False))  # fmt: skip
            for (code, state), n in shown.items():
                if n > examples:
                    print(f"... {code}, {state}: {n - examples} more")
        finally:
            conn.rollback()
    return 0


def replayed(start: str, end: str, step: str, rules: str | None, out: str | None, daily_means: bool) -> int:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    span = table.span(step)
    if span is None:
        raise ValueError("the step is a time: 30min, 1h")
    a, b = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    seen = {"at": time.monotonic()}

    def progress(now: pd.Timestamp) -> None:
        if time.monotonic() - seen["at"] > 30:
            seen["at"] = time.monotonic()
            log.info("replay at %s", now.strftime("%Y-%m-%d %H:%M"))

    with psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.rules replay") as conn:
        res = replay.replay(conn, a, b, pd.Timedelta(span), rules.split(",") if rules else None, progress, daily_means)
    text = replay.report(res)
    if out:
        Path(out).write_text(text, encoding="utf-8", newline="\n")
        print(f"{len(res.alerts)} alerts in {res.passes} passes; report in {out}")
    else:
        sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.rules", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="write rules.csv into the database")
    p = sub.add_parser("check", help="what one pass would open; nothing is kept")
    p.add_argument("--now", help="judge as of this time (UTC), not the present")
    p.add_argument("--examples", type=int, default=5, help="alerts to print per rule and state")
    p = sub.add_parser("run", help="the service")
    p.add_argument("--quiet", action="store_true", help="write alerts, tell nobody (no jobs for the queue notify)")
    p = sub.add_parser("replay", help="the rules over a stretch of the past, into tables that vanish")
    p.add_argument("--start", required=True, help="UTC, e.g. 2023-08-03 or 2023-08-03T12:00")
    p.add_argument("--end", required=True)
    p.add_argument("--step", default="30min", help="time between two passes (default 30min)")
    p.add_argument("--rules", help="codes of rules, comma-separated (default: all thresholds and flatline)")
    p.add_argument("--out", help="write the report here instead of printing it")
    p.add_argument(
        "--daily-means", action="store_true", help="judge daily means as readings (years with daily values only)"
    )
    sub.add_parser("status", help="open alerts per rule")
    a = ap.parse_args(argv)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    if a.cmd == "check":
        return check(a.now, a.examples)
    if a.cmd == "replay":
        return replayed(a.start, a.end, a.step, a.rules, a.out, a.daily_means)
    if a.cmd == "run":
        engine.run(notify=not a.quiet)
        return 0
    try:
        with db.connect() as conn:
            if a.cmd == "sync":
                print(json.dumps(table.sync(conn)))
                return 0
            for row in conn.execute(_STATUS):
                print(json.dumps(dict(zip(("rule", "class", "level", "enabled", "open", "ever", "newest"), row, strict=True)), default=str))  # fmt: skip
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
