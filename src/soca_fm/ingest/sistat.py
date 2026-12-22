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

from .chunks import Chunk, run_chunks
from .common import RateLimiter, get_session, jsonstat_frame, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta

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


SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("tables", mode="backfill")],
    options=[
        Opt("--list", action="store_true", help="print all table ids and titles (optionally filtered by --grep)"),
        Opt("--grep"),
        Opt("--lang", default="en", choices=("en", "sl")),
    ],
    aliases=[Alias("--tables", to="only")],  # comma-separated SiStat table ids (e.g. 1701111S),
    # the commands of the scheduler's download queue
    downloads=[
        Download("", queue="noauth:stats_energy"),
    ],
)


def _tables(opts: Options) -> list[str]:
    return [t.strip().replace(".px", "") for t in opts.items(DEFAULT_TABLES)]


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per table, named by the table id. A table on disk is not asked again (``--force`` does)."""
    return [Chunk(t, item=t) for t in _tables(opts)]


def run(product: str, opts: Options) -> list[str] | None:
    sess, lim = get_session(), RateLimiter(0.2)
    api = API.replace("/en/", f"/{opts.get('lang', 'en')}/")
    if opts.get("list"):
        for t in sess.get(api, timeout=60).json():
            if not opts.get("grep") or opts.grep.lower() in t["text"].lower():
                print(t["id"].replace(".px", ""), "|", t["text"], "|", t.get("updated"))
        return None
    found: dict[str, tuple] = {}

    def fetch_one(c: Chunk):
        with lim:
            r = sess.post(f"{api}/{c.item}.px", json={"query": [], "response": {"format": "json-stat2"}}, timeout=300)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} {r.text[:200]}")
        js = r.json()
        df, dims = jsonstat_frame(js, f"sistat:{c.item}", day_dim=DAY_DIM)
        found[c.name] = (js, dims)
        return df

    def after(c: Chunk, df):
        js, dims = found.pop(c.name)
        daily = DAY_DIM in js["id"]
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    period="1 day" if daily else None,
                    time_label="local_day" if daily else "period_start",
                    time_source="feed",
                    extra={"table": c.item, "table_title": js.get("label"), "freq": "1D" if daily else None, "dims": d},
                )
                for sid, d in dims.items()
            ],
        )

    return run_chunks(NAME, plan(product, opts), fetch_one, opts, after=after)
