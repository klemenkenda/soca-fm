"""JAO Publication Tool: flow-based market coupling in the Core region, Slovenian hub and borders.

  maxNetPos            lowest / highest possible net position of Slovenia (hourly; published before the auction)
  maxExchanges         largest possible bilateral exchange per direction (hourly; before the auction)
  lta                  long-term allocated capacity on AT/HR/HU borders (hourly; before the auction)
  d2cf                 two-days-ahead forecast of load, generation and net position (hourly)
  netPos               net position from day-ahead coupling, Core only, export positive (hourly, 15 min since 2025-10)
  scheduledExchanges   day-ahead scheduled exchanges per border
  congestionIncome     congestion income of the Slovenian hub, gross and net

Public API without a key; at most 2 days per request. Data start with Core flow-based coupling,
delivery day 2022-06-09. Monthly files per dataset; the current month is refreshed on every run.
Docs: https://publicationtool.jao.eu/core/
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from .common import (RateLimiter, already_done, chunk_dates, get_session, mark_empty, parse_date,
                     save_frame, write_series_meta, yesterday)

NAME = "jao"
DOMAIN = "energy"
DESCRIPTION = "JAO Core flow-based coupling: limits, net positions and exchanges of the Slovenian hub (2022-06→)"
AUTH = None
PROVENANCE = dict(
    publisher="JAO, Joint Allocation Office S.A. (Luxembourg), Core flow-based market coupling",
    landing="https://publicationtool.jao.eu/core/",
    endpoints=["https://publicationtool.jao.eu/core/api/data/"],
    docs="https://publicationtool.jao.eu/core/",
    licence="JAO General Terms and Conditions for the use of the information systems: 'Legitimate Use' includes "
            "educational, academic or research purposes; all rights of reproduction are reserved to JAO",
    licence_short="JAO terms of use",
    licence_url="https://www.jao.eu/terms-conditions",
    attribution="Source: JAO Publication Tool (Core), https://publicationtool.jao.eu/core/",
    notes="Research use is permitted; redistribution of the data needs JAO's permission (reproduction rights "
          "reserved). Check the terms before publishing derived datasets.",
    watch=["JAO terms: research use allowed, reproduction rights reserved; ask before redistributing"],
    checked="2026-12-19",
)

API = "https://publicationtool.jao.eu/core/api/data/"
START = "2022-06-08"
DATASETS = {   # name -> (unit, covariate type, label)
    "maxNetPos": ("MW", "known_future", "Net position limit"),
    "maxExchanges": ("MW", "known_future", "Maximum bilateral exchange"),
    "lta": ("MW", "known_future", "Long-term allocated capacity"),
    "d2cf": ("MW", "known_future", "Two-days-ahead forecast"),
    "netPos": ("MW", "past", "Core day-ahead net position"),
    "scheduledExchanges": ("MW", "past", "Core scheduled exchange"),
    "congestionIncome": ("EUR", "past", "Congestion income"),
}
log = logging.getLogger(__name__)


def is_si(col: str) -> bool:
    return col in ("minSI", "maxSI") or "SI" in col.split("_")


def tidy_rows(rows: list[dict], dataset: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    cols = [c for c in df.columns if is_si(c)] if len(df) else []
    if not cols:
        return pd.DataFrame()
    df = df.melt("dateTimeUtc", cols, "col", "value").dropna(subset=["value"])
    df["series_id"] = f"jao:core:{dataset}:" + df["col"]
    df["timestamp"] = pd.to_datetime(df["dateTimeUtc"], utc=True)
    return df[["series_id", "timestamp", "value"]].drop_duplicates(["series_id", "timestamp"], keep="last")


def _label(dataset: str, col: str) -> str:
    base = DATASETS[dataset][2]
    p = col.split("_")
    if p[0] == "border":
        return f"{base} {p[1]}→{p[2]}"
    return f"{base}: " + {"minSI": "lowest", "maxSI": "highest", "hub_SI": "Slovenia"}.get(col, p[0])


def add_arguments(p):
    p.add_argument("--datasets", default=",".join(DATASETS), help=f"comma list of {', '.join(DATASETS)}")
    p.add_argument("--start", default=START)
    p.add_argument("--end", default=None)
    p.add_argument("--force", action="store_true")


def _plan(args):
    end = parse_date(args.end, yesterday())
    start = max(parse_date(args.start), parse_date(START))
    for ds in args.datasets.split(","):
        for m in pd.period_range(start, end, freq="M"):
            a, b = max(start, m.start_time.date()), min(end, m.end_time.date())
            yield ds, f"{ds}_{m.year}_{m.month:02d}", a, b, m.end_time.date() > end - dt.timedelta(days=5)


def run(args):
    sess, lim = get_session(), RateLimiter(0.5)
    for ds, name, a, b, is_open in _plan(args):
        if already_done(NAME, name) and not args.force and not is_open:
            continue
        rows = []
        for x, y in chunk_dates(a, b, 2):
            with lim:
                r = sess.get(API + ds, timeout=90, params={
                    "Filter": "{}", "Skip": 0, "Take": 1000,
                    "FromUtc": f"{x}T00:00:00.000Z", "ToUtc": f"{y + dt.timedelta(days=1)}T00:00:00.000Z"})
            r.raise_for_status()
            rows += r.json().get("data") or []
        df = tidy_rows(rows, ds)
        if df.empty:
            if not is_open:
                mark_empty(NAME, name)
            continue
        save_frame(df, NAME, name)
        unit, cov, _ = DATASETS[ds]
        write_series_meta(NAME, [
            {"series_id": sid, "domain": DOMAIN, "dataset": ds, "variable": f"{ds}_{sid.split(':')[-1]}",
             "label": _label(ds, sid.split(":")[-1]), "unit": unit, "covariate_type": cov, "region": "SI",
             "provenance": "JAO Publication Tool, Core region"} for sid in df["series_id"].unique()])


def progress(args) -> tuple[int, int]:
    plan = [name for _, name, *_ in _plan(args)]
    return sum(already_done(NAME, n) for n in plan), len(plan)
