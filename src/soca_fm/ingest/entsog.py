"""ENTSOG Transparency Platform: daily natural-gas flows of the Slovenian TSO (Plinovodi).

API (open, no key): https://transparency.entsog.eu/api/v1/operationaldatas
  ?operatorKey=SI-TSO-0001&indicator=Physical%20Flow&periodType=day&from=YYYY-MM-DD&to=...&limit=-1
Points (entry and exit directions each):
  ITP-00079  Murfeld (AT) / Ceršak (SI)      interconnection with Austria
  ITP-00042  Rogatec                          interconnection with Croatia
  ITP-00049  Gorizia (IT) / Šempeter (SI)     interconnection with Italy
  DIS-00059  Distribution (SI)                exit to the distribution networks: in effect the
                                              daily gas consumption of Slovenian distribution
Values are energy per gas day (kWh/d); a gas day runs 06:00-06:00 local time and is stored
at its UTC start. flowStatus (Provisional / Confirmed) is kept as the quality_flag.

The live API serves only the last ~5 years (older data sits in ENTSOG's archive). Closed
years are saved once and never re-downloaded, so the local archive keeps growing past that
window; the last two yearly chunks are refreshed every run (provisional -> confirmed).
The API answers 503 "Too many exports are running" under load: we wait and retry.
"""

from __future__ import annotations

import datetime as dt
import logging
import time

import pandas as pd

from . import http
from .chunks import Chunk, plan_years, run_chunks
from .common import get_session, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta

NAME = "entsog"
DOMAIN = "energy"
DESCRIPTION = "ENTSOG: daily gas flows of Plinovodi (SI) at the AT/HR/IT borders and the exit to distribution"
AUTH = None
PROVENANCE = dict(
    publisher="ENTSOG (European Network of Transmission System Operators for Gas); Slovenian points operated by "
    "Plinovodi d.o.o.",
    landing="https://transparency.entsog.eu/",
    endpoints=["https://transparency.entsog.eu/api/v1/operationaldatas"],
    licence="ENTSOG Transparency Platform Terms and Conditions of Use",
    licence_short="ENTSOG terms of use",
    licence_url="https://transparency.entsog.eu/pdf/Terms_and_Conditions_of_Use.pdf",
    attribution="ENTSOG Transparency Platform, https://transparency.entsog.eu",
    notes="Terms document located but not yet read in full: check re-use conditions before redistribution.",
    watch=["ENTSOG terms of use: check before redistributing"],
    checked="2026-12-19",
)

API = "https://transparency.entsog.eu/api/v1/operationaldatas"
OPERATOR = "SI-TSO-0001"
WINDOW_YEARS = 5  # what the live API keeps
REFRESH_CHUNKS = 2
# approximate location of the border stations (town), for the map; distribution has none
COORDS = {"ITP-00079": (46.70, 15.68), "ITP-00042": (46.22, 15.70), "ITP-00049": (45.93, 13.64)}
log = logging.getLogger(__name__)


def fetch(sess, indicator: str, a: dt.date, b: dt.date) -> list[dict]:
    params = {
        "operatorKey": OPERATOR,
        "indicator": indicator,
        "periodType": "day",
        "from": a.isoformat(),
        "to": b.isoformat(),
        "limit": -1,
    }
    # 503 "Too many exports are running. Retry later.": eight tries, 15 s longer each time
    r = http.fetch(sess, API, params=params, timeout=300, attempts=8, backoff=lambda n: 15 * (n + 1), retry_on=(503,))
    if r.status_code == 503:
        raise RuntimeError(f"ENTSOG still busy after retries ({a}..{b})")
    if r.status_code == 404:  # no data in the window
        return []
    r.raise_for_status()
    return r.json().get("operationaldatas", [])


def parse(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"])
    df = pd.DataFrame(rows)
    return pd.DataFrame(
        {
            "series_id": "entsog:si:" + df["pointKey"] + ":" + df["directionKey"],
            "timestamp": pd.to_datetime(df["periodFrom"], utc=True),
            "value": pd.to_numeric(df["value"], errors="coerce"),
            "quality_flag": df["flowStatus"],
        }
    ).dropna(subset=["value"])


SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("flows", mode="periodic", every=dt.timedelta(minutes=1440), job="entsog", title="Gas flows")],
    aliases=[Alias("--loop-minutes", to="every")],
)
REFRESH_OPEN = dt.timedelta(hours=1)  # the open years are asked again on every run (the service runs daily)


def _start(opts: Options) -> dt.date:
    today = opts.today
    # the live API window: the same day WINDOW_YEARS years ago (from 29 February: 1 March), plus two days
    y = today.year - WINDOW_YEARS
    try:
        back = today.replace(year=y)
    except ValueError:
        back = dt.date(y, 3, 1)
    return opts.start or back + dt.timedelta(days=2)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per year, ``physical_flow_<year>``, up to today; the last two years are open
    (provisional values become confirmed)."""
    return plan_years(
        _start(opts),
        opts.end or opts.today,
        open_last=REFRESH_CHUNKS,
        today=opts.today,
        name=lambda a, b, is_open: f"physical_flow_{a.year}",
    )


def run(product: str, opts: Options) -> list[str]:
    if not opts.dry_run and opts.every:  # --loop-minutes: repeat, a failed round is logged and tried again
        while True:
            try:
                run_once(product, opts)
            except Exception as e:
                log.error("entsog failed: %s", e)
            log.info("entsog: next run in %.0f min", opts.every.total_seconds() / 60)
            time.sleep(opts.every.total_seconds())
    return run_once(product, opts)


def run_once(product: str, opts: Options) -> list[str]:
    sess = get_session()
    rows_of: dict[str, list[dict]] = {}
    meta: dict[str, SeriesMeta] = {}

    def fetch_one(c: Chunk):
        rows = fetch(sess, "Physical Flow", c.start, c.end)
        df = parse(rows)
        if df.empty:
            return None
        rows_of[c.name] = rows
        return df.drop_duplicates(["series_id", "timestamp"], keep="last")

    def after(c: Chunk, df):
        for r in rows_of.pop(c.name):
            sid = f"entsog:si:{r['pointKey']}:{r['directionKey']}"
            xy = COORDS.get(r["pointKey"])
            meta[sid] = SeriesMeta(
                sid,
                domain=DOMAIN,
                unit=r["unit"],
                variable=f"gas_flow_{r['directionKey']}",
                station_id=r["pointKey"],
                station_name=r["pointLabel"],
                period="1 day",
                time_label="period_start",
                time_source="feed",
                lat=xy[0] if xy else None,
                lon=xy[1] if xy else None,
                coord_source="approximate (town of the border station)" if xy else None,
                extra={
                    "freq": "1D",
                    "point_key": r["pointKey"],
                    "point_type": r.get("pointType"),
                    "direction": r["directionKey"],
                    "operator": r["operatorLabel"],
                    "dataset": "physical_flow",
                    "region": "SI",
                    "covariate_type": "past",
                    **({"coords_note": "approximate (town of the border station)"} if xy else {}),
                    "timestamp_note": "UTC start of the gas day (06:00 local)",
                    "provenance": "ENTSOG Transparency Platform (operationaldatas, Physical Flow)",
                },
            )

    try:
        return run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    finally:
        if meta:
            write_series_meta(NAME, meta.values())
