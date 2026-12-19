"""Eurostat dissemination API (JSON-stat 2.0 "statistics" API), filtered to Slovenia.

  https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<ds>?geo=SI&geo=SI041&sinceTimePeriod=2000

Geo codes a dataset doesn't have are silently ignored, so national + NUTS2/3
codes are always requested. Observation status flags (p = provisional, e =
estimated, ...) go to quality_flag. License: Eurostat reuse policy (CC BY 4.0).

Note: prc_hicp_midx is frozen at 2025-12 → successor prc_hicp_minr.
NUTS3 (SI031..SI044) exists for some datasets (e.g. nrg_chddr2_m) but not for
weekly deaths.
"""
from __future__ import annotations

import logging

import pandas as pd

from .common import RateLimiter, already_done, get_session, jsonstat_frame, save_frame, write_series_meta

NAME = "eurostat"
DOMAIN = "socio"
DESCRIPTION = "Eurostat datasets for SI / SI NUTS3 (weekly deaths, degree days, energy incl. retail prices, STS, labour)"
AUTH = None
PROVENANCE = dict(
    publisher="Eurostat (European Commission)",
    landing="https://ec.europa.eu/eurostat/data/database",
    endpoints=["https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"],
    licence="CC BY 4.0",
    licence_url="https://ec.europa.eu/eurostat/help/copyright-notice",
    attribution="Source: Eurostat, dataset <code> (codes in series.jsonl)",
    checked="2026-12-19",
)

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
SI_GEOS = ["SI", "SI0", "SI03", "SI04", "SI031", "SI032", "SI033", "SI034", "SI035",
           "SI036", "SI037", "SI038", "SI041", "SI042", "SI043", "SI044"]

# dataset -> description
DEFAULT_DATASETS = {
    "demo_r_mwk_ts": "weekly deaths (2000→)",
    "nrg_chddr2_m": "monthly heating/cooling degree days, incl. NUTS3 (1980→)",
    "nrg_cb_em": "monthly electricity supply",
    "nrg_cb_gasm": "monthly natural gas supply",
    "sts_inpr_m": "industrial production, monthly",
    "sts_trtu_m": "retail trade turnover, monthly",
    "sts_copr_m": "construction production, monthly",
    "une_rt_m": "unemployment rate, monthly",
    "ei_bssi_m_r2": "business & consumer sentiment, monthly",
    "tour_occ_nim": "tourist nights, monthly",
    "prc_hicp_minr": "HICP index (ECOICOP 2), monthly",
    "nrg_pc_204": "household electricity prices by consumption band and tax level, semi-annual (2007S2→)",
    "nrg_pc_202": "household gas prices by consumption band and tax level, semi-annual (2007S2→)",
    "nrg_pc_205": "non-household electricity prices by consumption band and tax level, semi-annual (2007S2→)",
    "nrg_pc_203": "non-household gas prices by consumption band and tax level, semi-annual (2007S2→)",
}
log = logging.getLogger(__name__)


def fetch(sess, ds: str, since: str | None) -> dict:
    params = [("geo", g) for g in SI_GEOS]  # unknown geo codes are silently ignored
    if since:
        params.append(("sinceTimePeriod", since))
    r = sess.get(f"{API}/{ds}", params=params, timeout=600)
    r.raise_for_status()
    return r.json()


def add_arguments(p):
    p.add_argument("--datasets", default=",".join(DEFAULT_DATASETS))
    p.add_argument("--start", default=None, help="sinceTimePeriod, e.g. 2000, 2000-01, 2000-W01")
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(1.0)
    for ds in args.datasets.split(","):
        ds = ds.strip()
        if already_done(NAME, ds) and not args.force:
            continue
        with lim:
            try:
                js = fetch(sess, ds, args.start)
            except Exception as e:  # keep going with other datasets
                log.error("%s: %s", ds, e)
                continue
        df, dims = jsonstat_frame(js, f"eurostat:{ds}")
        save_frame(df, NAME, ds)
        write_series_meta(NAME, [
            {"series_id": sid, "domain": DOMAIN, "dataset": ds, "dataset_title": js.get("label"),
             "region": d.get("geo"), "dims": d}
            for sid, d in dims.items()])
