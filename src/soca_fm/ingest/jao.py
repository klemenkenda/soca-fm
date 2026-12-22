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

import dataclasses
import datetime as dt
import logging

import pandas as pd

from .chunks import Chunk, plan_months, run_chunks
from .common import RateLimiter, chunk_dates, get_session, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta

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
START = dt.date(2022, 6, 8)
DATASETS = {  # name -> (unit, covariate type, label)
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


SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "datasets",
            mode="periodic",
            every=dt.timedelta(minutes=720),
            job="jao",
            title="Cross-border capacity auctions",
        )
    ],
    aliases=[Alias("--datasets", to="only")],  # comma list of the datasets above
)
OPEN_DAYS = 5  # a month stays open until its last day is this old
REFRESH_OPEN = dt.timedelta(hours=1)  # an open month is asked again on every run (the service runs twice a day)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per dataset and month (``<dataset>_<year>_<month>``) from the first Core day to ``--end``.
    A month is open until five days after its end."""
    end, start = opts.end_or_yesterday(), max(opts.start or START, START)
    out = []
    for ds in opts.items(DATASETS):
        if ds not in DATASETS:
            raise SystemExit(f"jao: unknown dataset {ds!r} (known: {', '.join(DATASETS)})")
        for c in plan_months(
            start,
            end,
            open_last=0,
            today=opts.today,
            item=ds,
            name=lambda a, b, is_open, d=ds: f"{d}_{a.year}_{a.month:02d}",
        ):
            out.append(dataclasses.replace(c, open=c.end > end - dt.timedelta(days=OPEN_DAYS)))
    return out


def run(product: str, opts: Options) -> list[str]:
    sess, lim = get_session(), RateLimiter(0.5)

    def fetch_one(c: Chunk):
        rows = []
        for x, y in chunk_dates(c.start, c.end, 2):
            with lim:
                r = sess.get(
                    API + c.item,
                    timeout=90,
                    params={
                        "Filter": "{}",
                        "Skip": 0,
                        "Take": 1000,
                        "FromUtc": f"{x}T00:00:00.000Z",
                        "ToUtc": f"{y + dt.timedelta(days=1)}T00:00:00.000Z",
                    },
                )
            r.raise_for_status()
            rows += r.json().get("data") or []
        return tidy_rows(rows, c.item)

    def after(c: Chunk, df):
        unit, cov, _ = DATASETS[c.item]
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    variable=f"{c.item}_{sid.split(':')[-1]}",
                    unit=unit,
                    time_source="feed",
                    extra={
                        "dataset": c.item,
                        "label": _label(c.item, sid.split(":")[-1]),
                        "covariate_type": cov,
                        "region": "SI",
                        "provenance": "JAO Publication Tool, Core region",
                    },
                )
                for sid in df["series_id"].unique()
            ],
        )

    return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
