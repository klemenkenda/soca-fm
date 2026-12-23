"""Command line of the forecasts.

    python -m soca_fm.forecast targets                     the groups and how many series each selects now
    python -m soca_fm.forecast run --group power           forecast a group for its newest issue time and store it
    python -m soca_fm.forecast run --due                   ... every enabled group, at once and by hand
    python -m soca_fm.forecast worker                      the service: asks the queue "forecast" for what is due, and does it
    python -m soca_fm.forecast worker --once               ... one pass, then exit
    python -m soca_fm.forecast thin [--dry]                thin the runs older than the retention of targets.yaml
    python -m soca_fm.forecast due                         what the service would ask for now (nothing is queued)
    python -m soca_fm.forecast run --group power --dry     ... nothing is stored; the forecast is summarised
    python -m soca_fm.forecast score [--group G] [--days N]   score the stored forecasts of the last N issue days
    python -m soca_fm.forecast measured [--group G]        mean and spread of the measured values, for scores kept without them
    python -m soca_fm.forecast backtest --group power --start 2026-11-01 --end 2026-12-01 [--every 24h] [--out DIR] [--forecasts]

``run`` is idempotent: a group is stored once for a model and an issue time. ``backtest`` reads the
database and writes files only (default: ``data/forecast/backtest/<group>/<start>_<end>``); with
``--keep-scores`` its scores, never its forecasts, also go to ``forecast_score`` as origin 'backtest'.
``backtest --oracle`` gives the models the weather that came (later runs of the provider) and says so.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from soca_fm.config import get_settings
from soca_fm.store import db

from . import backtest, dataset, retain, run, runoff, score, targets, trial, weather, wells, worker

log = logging.getLogger("soca_fm.forecast")


def _groups(t: targets.Targets, name: str | None, due: bool) -> list[targets.Group]:
    if name:
        return [t.group(name)]
    if due:
        return [g for g in t.groups.values() if g.enabled]
    raise SystemExit("name a group with --group, or say --due for every enabled one")


def cmd_targets(args: argparse.Namespace) -> int:
    t = targets.load()
    with db.connect() as conn:
        for g in t.groups.values():
            series = targets.resolve(g, conn)
            by_source: dict[str, int] = {}
            for s in series:
                by_source[s.source] = by_source.get(s.source, 0) + 1
            print(json.dumps({"group": g.name, "enabled": g.enabled, "series": len(series), "by_source": by_source,
                              "with_history": sum(1 for s in series if s.history), "step": str(g.step),
                              "horizon": g.horizon, "every": str(g.every), "models": list(g.models)}))  # fmt: skip
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    t = targets.load()
    failed = 0
    for g in _groups(t, args.group, args.due):
        try:
            if args.dry:
                print(json.dumps(_dry(g, t, args.issue)))
            else:
                print(json.dumps(run.issue(g, t, args.issue)))
        except Exception:  # one group must not stop the others; the scheduler counts the error
            log.exception("group %s failed", g.name)
            failed += 1
    return 1 if failed else 0


def _dry(g: targets.Group, t: targets.Targets, issue: str | None) -> dict[str, object]:
    now = pd.Timestamp(dt.datetime.now(dt.UTC))
    at = dataset.utc(issue) if issue else g.slot(now)
    with db.connect() as conn:
        series = targets.resolve(g, conn)
        lags = t if now - at > g.every else None
        w = weather.from_store(g.covariates, g.step, conn) if g.covariates and run.reads_weather(g.models) else None
        r = runoff.from_store(g.step * g.horizon, conn, at) if g.runoff and run.reads_runoff(g.models) else None
        n = wells.from_store(conn, at) if g.wells and run.reads_wells(g.models) else None
        predictions = run.predict(g, series, at, reader=dataset.store_reader(conn), lags=lags, targets=t, weather=w,
                                  runoff=r, wells=n)  # fmt: skip
    out: dict[str, object] = {"group": g.name, "issue_time": at.isoformat(), "series": len(series), "stored": False}
    for p in predictions:
        v = p.forecast.values
        out[p.model.name] = {
            "series": len(p.forecast.series_ids),
            "cells": int(np.isfinite(v[:, :, 0]).sum()),
            "of": int(v.shape[0] * v.shape[1]),
            "seconds": round(p.seconds, 3),
        }
    return out


def cmd_score(args: argparse.Namespace) -> int:
    t = targets.load()
    today = pd.Timestamp(dt.datetime.now(dt.UTC)).floor("D")
    with db.connect() as conn:
        for g in _groups(t, args.group, True):
            table = score.stored(g, t, today - pd.Timedelta(days=args.days), today, conn)
            print(
                json.dumps({"group": g.name, "rows": len(table), "cells": int(table["n"].sum()) if len(table) else 0})
            )
            if len(table):
                print(score.skill(table).to_string(index=False))
    return 0


def cmd_measured(args: argparse.Namespace) -> int:
    t = targets.load()
    with db.connect() as conn:
        conn.autocommit = True  # each part is kept as it is done, and holds no locks for the next
        for g in _groups(t, args.group, True):
            print(json.dumps({"group": g.name, "rows": score.measured(g, conn)}), flush=True)
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    worker.run(passes=1 if args.once else None)
    return 0


def cmd_thin(args: argparse.Namespace) -> int:
    with db.connect() as conn:
        print(json.dumps(retain.thin(conn, targets.load(), dry=args.dry)))
    return 0


def cmd_due(args: argparse.Namespace) -> int:
    with db.connect() as conn, conn.transaction(force_rollback=True):
        print(json.dumps({"would_ask": worker.due(targets.load(), conn)}))
    return 0


def cmd_trial(args: argparse.Namespace) -> int:
    report = trial.issue(targets.load())
    print(json.dumps(report))
    return 1 if report["failed"] else 0


def cmd_backtest(args: argparse.Namespace) -> int:
    t = targets.load()
    g = t.group(args.group)
    with db.connect() as conn:
        result = backtest.run_backtest(
            g,
            t,
            args.start,
            args.end,
            every=args.every,
            conn=conn,
            models=args.models or None,
            keep_forecasts=args.forecasts,
            oracle=args.oracle,
        )
    name = f"{pd.Timestamp(args.start):%Y%m%d}_{pd.Timestamp(args.end):%Y%m%d}"
    out = Path(args.out) if args.out else get_settings().data_dir / "forecast" / "backtest" / g.name / name
    backtest.save(result, out)
    if args.keep_scores and args.oracle:
        raise SystemExit("the scores of an oracle are never kept")
    if args.keep_scores:
        with db.connect() as conn:
            print(json.dumps({"scores_kept": backtest.keep_scores(conn, result)}))
    print(json.dumps(result.summary))
    print(backtest.markdown(result))
    print(f"written to {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m soca_fm.forecast", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("targets", help="the groups and the series they select").set_defaults(f=cmd_targets)
    p = sub.add_parser("run", help="forecast and store")
    p.add_argument("--group")
    p.add_argument("--due", action="store_true", help="every enabled group")
    p.add_argument("--issue", help="an issue time (UTC) instead of the newest scheduled one")
    p.add_argument("--dry", action="store_true", help="store nothing")
    p.set_defaults(f=cmd_run)
    sub.add_parser("trial", help="the models on trial, after the scheduled runs").set_defaults(f=cmd_trial)
    p = sub.add_parser("score", help="score the stored forecasts")
    p.add_argument("--group")
    p.add_argument("--days", type=int, default=10, help="issue days to score again, counted back from today")
    p.set_defaults(f=cmd_score)
    p = sub.add_parser("measured", help="fill the mean and spread of the measured values into scores without them")
    p.add_argument("--group")
    p.set_defaults(f=cmd_measured)
    p = sub.add_parser("worker", help="the service of the queue forecast")
    p.add_argument("--once", action="store_true", help="one pass, then exit")
    p.set_defaults(f=cmd_worker)
    p = sub.add_parser("thin", help="old runs keep only what the retention names")
    p.add_argument("--dry", action="store_true", help="count the rows, delete nothing")
    p.set_defaults(f=cmd_thin)
    sub.add_parser("due", help="what the service would ask for now").set_defaults(f=cmd_due)
    p = sub.add_parser("backtest", help="forecasts for past issue times, scored, into files")
    p.add_argument("--group", required=True)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--every", default="24h")
    p.add_argument("--models", nargs="*")
    p.add_argument("--out")
    p.add_argument("--forecasts", action="store_true", help="keep every forecast value in a file too (large)")
    p.add_argument("--oracle", action="store_true",
                   help="give the models the weather forecasts of later runs: how much a perfect one would be worth")  # fmt: skip
    p.add_argument("--keep-scores", action="store_true", help="write the scores to forecast_score as origin 'backtest'")
    p.set_defaults(f=cmd_backtest)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    try:
        return int(args.f(args))
    finally:
        db.close()
