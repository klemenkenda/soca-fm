"""Eurostat dissemination API (JSON-stat 2.0 "statistics" API), filtered to Slovenia.

  https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<ds>?geo=SI&geo=SI041&sinceTimePeriod=2000

Geo codes a dataset doesn't have are silently ignored, so national + NUTS2/3
codes are always requested. Observation status flags (p = provisional, e =
estimated, ...) go to quality_flag. License: Eurostat reuse policy (CC BY 4.0).

Note: prc_hicp_midx is frozen at 2025-12 → successor prc_hicp_minr.
NUTS3 (SI031..SI044) exists for some datasets (e.g. nrg_chddr2_m) but not for
weekly deaths.

  datasets   one file per dataset; a dataset on disk is not asked again
  refresh    the job eurostat_refresh, once a week: the table of contents gives the day of the last update of
             every dataset, and only those updated since our copy are fetched, each whole (D-162)
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import io
import logging

import pandas as pd

from . import updates
from .chunks import Chunk, run_chunks
from .common import RateLimiter, get_session, jsonstat_frame, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta

NAME = "eurostat"
DOMAIN = "socio"
DESCRIPTION = (
    "Eurostat datasets for SI / SI NUTS3 (weekly deaths, degree days, energy incl. retail prices, STS, labour)"
)
AUTH = None
PROVENANCE = dict(
    publisher="Eurostat (European Commission)",
    landing="https://ec.europa.eu/eurostat/data/database",
    endpoints=[
        "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data",
        "https://ec.europa.eu/eurostat/api/dissemination/catalogue/toc/txt?lang=en",
    ],
    licence="CC BY 4.0",
    licence_url="https://ec.europa.eu/eurostat/help/copyright-notice",
    attribution="Source: Eurostat[, datasets <tables>]",
    credit="Source: Eurostat",
    checked="2026-12-19",
)

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
CONTENTS = "https://ec.europa.eu/eurostat/api/dissemination/catalogue/toc/txt"
LOCAL = "Europe/Luxembourg"  # the clock of the days in the table of contents
SI_GEOS = [
    "SI",
    "SI0",
    "SI03",
    "SI04",
    "SI031",
    "SI032",
    "SI033",
    "SI034",
    "SI035",
    "SI036",
    "SI037",
    "SI038",
    "SI041",
    "SI042",
    "SI043",
    "SI044",
]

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
    "nrg_pc_204_c": "household electricity price split into energy, network and levies, annual (2017→)",
    "nrg_pc_202": "household gas prices by consumption band and tax level, semi-annual (2007S2→)",
    "nrg_pc_205": "non-household electricity prices by consumption band and tax level, semi-annual (2007S2→)",
    "nrg_pc_203": "non-household gas prices by consumption band and tax level, semi-annual (2007S2→)",
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product("datasets", mode="backfill"),
        Product(
            "refresh",
            mode="periodic",
            every=dt.timedelta(days=7),
            job="eurostat_refresh",
            args="refresh",
            title="Eurostat: datasets updated since our copy",
            timeout=dt.timedelta(hours=2),
            chunked=False,
        ),
    ],
    default=("datasets",),
    options=[Opt("--since", help="sinceTimePeriod of the API: 2000, 2000-01 or 2000-W01 (the old meaning of --start)")],
    aliases=[Alias("--datasets", to="only")],  # comma-separated dataset codes,
    # the commands of the scheduler's download queue
    downloads=[
        Download("", queue="noauth:stats_energy"),
    ],
)


def fetch(sess, ds: str, since: str | None) -> dict:
    params = [("geo", g) for g in SI_GEOS]  # unknown geo codes are silently ignored
    if since:
        params.append(("sinceTimePeriod", since))
    r = sess.get(f"{API}/{ds}", params=params, timeout=600)
    r.raise_for_status()
    return r.json()


def since_of(opts: Options) -> str | None:
    """``--since`` as given; else the year of ``--start`` (a year is valid for every frequency)."""
    return opts.get("since") or (str(opts.start.year) if opts.start else None)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per dataset, named by its code. A dataset on disk is not asked again (``--force`` does)."""
    if product == "refresh":  # what is due is in the list of the provider: told by ``updates.refresh``
        return []
    return [Chunk(ds, item=ds) for ds in opts.items(DEFAULT_DATASETS)]


def contents(text: str) -> dict[str, str | None]:
    """The table of contents (tab-separated): dataset -> day of its last update, 2026-12-22. A dataset stands
    in it once for every theme it belongs to."""
    out: dict[str, str | None] = {}
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter="\t"):
        if row["type"] == "dataset":
            day = (row["last update of data"] or "").strip()
            out[row["code"].strip()] = dt.datetime.strptime(day, "%d.%m.%Y").date().isoformat() if day else None
    return out


def _day_after(day: str) -> pd.Timestamp:
    return pd.Timestamp(day, tz=LOCAL) + pd.DateOffset(days=1)


def _refresh(opts: Options) -> list[str]:
    """The list has days without an hour, and a dataset can be updated twice in a day: a copy has all of an
    update only if it was fetched after that day; one fetched on the day itself is fetched once more."""
    sess, lim = get_session(), RateLimiter(1.0)

    def listed() -> dict[str, str | None]:
        with lim:
            r = sess.get(CONTENTS, params={"lang": "en"}, timeout=120)
        r.raise_for_status()
        return contents(r.content.decode("utf-8"))

    return updates.refresh(
        NAME,
        opts.items(DEFAULT_DATASETS),
        opts,
        listed=listed,
        older=lambda ds, day: updates.fetched_before(NAME, ds, _day_after(day)),
        fetch=lambda ds: _fetch_datasets([Chunk(ds, item=ds)], sess, lim, None, opts, replace=True),
        final=lambda day: opts.today.isoformat() > day,
    )


def run(product: str, opts: Options) -> list[str]:
    if product == "refresh":
        return _refresh(opts)
    return _fetch_datasets(plan(product, opts), get_session(), RateLimiter(1.0), since_of(opts), opts)


def _fetch_datasets(
    chunks: list[Chunk], sess, lim, since: str | None, opts: Options, replace: bool = False
) -> list[str]:
    """Fetch and store datasets. ``replace``: also those on disk, if what comes is whole."""
    found: dict[str, tuple] = {}

    def fetch_one(c: Chunk):
        with lim:
            js = fetch(sess, c.item, since)
        df, dims = jsonstat_frame(js, f"eurostat:{c.item}")
        if replace and not opts.force:
            updates.check_whole(NAME, c.item, df)
        found[c.name] = (js, dims)
        return df

    def after(c: Chunk, df):
        js, dims = found.pop(c.name)
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    extra={"dataset": c.item, "dataset_title": js.get("label"), "region": d.get("geo"), "dims": d},
                )
                for sid, d in dims.items()
            ],
        )

    how = dataclasses.replace(opts, force=True) if replace else opts
    return run_chunks(NAME, chunks, fetch_one, how, after=after)
