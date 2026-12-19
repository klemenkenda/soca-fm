"""Statistical Office of Slovenia (SURS) — SiStat PX-Web API v1, no auth.

  GET  https://pxweb.stat.si/SiStatData/api/v1/en/Data            flat list of ~4.9k tables
  GET  .../Data/<TABLE>.px                                        metadata (variables/values)
  POST .../Data/<TABLE>.px  {"query":[],"response":{"format":"json-stat2"}}  full table

Limits: 50M cells per query, 500 calls / 10 s. License: free reuse with attribution.
Tables with a "DAN V MESECU" (day of month) dimension are expanded to daily series.

Default table set targets the environmental DT (covariates: traffic, tourism,
energy, mortality) plus a few macro indicators for pretraining diversity.
"""
from __future__ import annotations

import logging

import pandas as pd

from .common import (RateLimiter, already_done, get_session, jsonstat_frame, save_frame,
                     write_series_meta)

NAME = "sistat"
DOMAIN = "socio"
DESCRIPTION = "SURS SiStat tables (traffic counts, tourism, energy, daily deaths/births, macro)"
AUTH = None
PROVENANCE = dict(
    publisher="Statistični urad Republike Slovenije (SURS, Statistical Office of the Republic of Slovenia)",
    landing="https://pxweb.stat.si/SiStat/en",
    endpoints=["https://pxweb.stat.si/SiStatData/api/v1/en/Data"],
    licence="CC BY 4.0 (SURS tables on OPSI: 'Priznanje avtorstva', no restrictions, cite the source)",
    licence_url="https://podatki.gov.si/dataset/surs1817601s",
    attribution="Vir: SURS, SiStat table <code> (each table is also listed at "
                "https://podatki.gov.si/dataset/surs<code>)",
    checked="2026-12-19",
)

API = "https://pxweb.stat.si/SiStatData/api/v1/en/Data"
DEFAULT_TABLES = {
    # mobility / traffic (monthly per motorway counting place)
    "2284803S": "motorway traffic, passenger vehicles, by counting place",
    "2284804S": "motorway traffic, goods vehicles, by counting place",
    # mortality / natality (daily)
    "05L1018S": "deaths by day",
    "05J1031S": "live births by day",
    # tourism (monthly, national / regional / municipal)
    "2164430S": "tourist arrivals and overnight stays",
    "2164445S": "tourism by statistical region",
    "2164466S": "tourism by municipality",
    # energy
    "1817601S": "electricity balance, monthly",
    "1818001S": "petroleum products, monthly",
    # macro
    "1701111S": "industrial production index",
    "0400608S": "consumer price index",
    "0700915S": "persons in employment",
    "2001303S": "retail trade turnover",
    "1957407S": "construction",
}
DAY_DIM = "DAN V MESECU"
log = logging.getLogger(__name__)


def add_arguments(p):
    p.add_argument("--tables", default=",".join(DEFAULT_TABLES),
                   help="comma-separated SiStat table ids (e.g. 1701111S)")
    p.add_argument("--list", action="store_true",
                   help="print all table ids and titles (optionally filtered by --grep)")
    p.add_argument("--grep", default=None)
    p.add_argument("--lang", default="en", choices=["en", "sl"])
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(0.2)
    api = API.replace("/en/", f"/{args.lang}/")
    if args.list:
        for t in sess.get(api, timeout=60).json():
            if not args.grep or args.grep.lower() in t["text"].lower():
                print(t["id"].replace(".px", ""), "|", t["text"], "|", t.get("updated"))
        return
    for table in args.tables.split(","):
        table = table.strip().replace(".px", "")
        if already_done(NAME, table) and not args.force:
            continue
        with lim:
            r = sess.post(f"{api}/{table}.px",
                          json={"query": [], "response": {"format": "json-stat2"}}, timeout=300)
        if r.status_code != 200:
            log.error("%s: HTTP %s %s", table, r.status_code, r.text[:200])
            continue
        js = r.json()
        df, dims = jsonstat_frame(js, f"sistat:{table}", day_dim=DAY_DIM)
        save_frame(df, NAME, table)
        write_series_meta(NAME, [
            {"series_id": sid, "domain": DOMAIN, "table": table, "table_title": js.get("label"),
             "freq": "1D" if DAY_DIM in js["id"] else None, "dims": d}
            for sid, d in dims.items()])
