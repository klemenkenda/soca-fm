"""Borzen (Slovenian electricity market operator): imbalance prices, balancing index, D+1 forecast.

Data behind the public "Podatki trga" pages of https://ot.borzen.si (Angular app). The
pages call JSON web services without a login:
  POST /DesktopModules/Borzen/WebService/MarketData/MarketDataService.asmx/<Method>
  body {"data": {"DateFrom": "...T00:00:00", "DateTo": "...T23:59:00", ...}}  -> {"d": "<json>"}

  imbalance  GetPriceDeviation ("Cene odstopanj"), from 2020-09-01, hourly until the
             switch to 15-min settlement, then 15-min. Per interval:
               Cpoz_ / Cneg_   final positive / negative imbalance price (EUR/MWh)
               Cpoz / Cneg     "basic" prices before correction (Cpoz/Cneg osnovna)
               Sipx            SIPX, the Slovenian day-ahead price index (BSP), for reference
             StatusBO (BO1 = first, BO2 = second balance settlement) is kept as the
             quality_flag; the request asks for the latest settlement available. Because BO2
             arrives months later, the last two yearly chunks are re-downloaded every run.
  bmi        GetBalancingMarketIndex ("Indeks izravnalnega trga"), from 2020-07-31, 15-min:
             average price (EUR/MWh) and summed quantity of all trades concluded on the
             balancing platform in the interval. Times are local interval starts; the
             doubled hour on the autumn DST day cannot be told apart and is dropped.
  forecast   GetProductionForecast ("Napoved proizvodnje in odjema"), from 2020-01-01:
             D+1 production and consumption forecast of the balance scheme, made daily
             from the members' closed contracts and operational forecasts (known future;
             tomorrow is available). Rows are numbered positions within the local day
             (hourly early on, 15-min later). Source values are energy per interval (MWh);
             stored as mean power in MW (x4 for 15-min intervals).
"""

from __future__ import annotations

import datetime as dt
import json
import logging

import pandas as pd

from . import timeutil
from .chunks import Chunk, plan_years, run_chunks
from .common import write_series_meta
from .contract import Alias, Connector, Options, Product
from .http import calm_session
from .meta import SeriesMeta

NAME = "borzen"
DOMAIN = "energy"
DESCRIPTION = (
    "Borzen market operator: imbalance prices (2020->), balancing platform index, D+1 production/consumption forecast"
)
AUTH = None
PROVENANCE = dict(
    publisher="Borzen, d.o.o. (Slovenian electricity market operator)",
    landing="https://ot.borzen.si/Domov/Podatki-trga",
    endpoints=["https://ot.borzen.si/DesktopModules/Borzen/WebService/MarketData/MarketDataService.asmx/"],
    licence="not stated by the publisher",
    licence_url="https://ot.borzen.si/Domov/Podatki-trga",
    attribution="Vir: Borzen, d.o.o., https://www.borzen.si",
    notes="No licence or re-use terms found on borzen.si. Treated as research use with attribution; ask Borzen "
    "before redistributing the data.",
    watch=["no licence stated: research use with attribution; ask Borzen before redistributing"],
    checked="2026-12-19",
)

WS = "https://ot.borzen.si/DesktopModules/Borzen/WebService/MarketData/MarketDataService.asmx/"
START = {"imbalance": dt.date(2020, 9, 1), "bmi": dt.date(2020, 7, 31), "forecast": dt.date(2020, 1, 1)}
REFRESH_CHUNKS = {"imbalance": 2, "bmi": 1, "forecast": 1}  # trailing yearly chunks re-downloaded
REFRESH_OPEN = dt.timedelta(hours=11)  # the service runs every 12 hours: the open years are asked again each time
STATION = "Borzen market data (Slovenia)"
IMBALANCE = {  # field -> (series suffix, label)
    "Cpoz_": ("imbalance_price_pos", "Positive imbalance price (final)"),
    "Cneg_": ("imbalance_price_neg", "Negative imbalance price (final)"),
    "Cpoz": ("imbalance_price_pos_basic", "Positive imbalance price, basic (before correction)"),
    "Cneg": ("imbalance_price_neg_basic", "Negative imbalance price, basic (before correction)"),
    "Sipx": ("sipx", "SIPX day-ahead price index (BSP SouthPool)"),
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "market",
            mode="periodic",
            every=dt.timedelta(minutes=720),
            job="borzen",
            title="Borzen imbalances and prices",
            timeout=dt.timedelta(minutes=360),
        )
    ],
    aliases=[
        Alias("--what", to="only"),  # imbalance, bmi, forecast
        Alias("--loop-minutes", to="every"),
    ],
)


def call(sess, method: str, data: dict) -> list[dict]:
    r = sess.post(
        WS + method,
        data=json.dumps({"data": data}),
        headers={"Content-Type": "application/json; charset=utf-8", "Accept-Language": "sl-SI"},
        timeout=300,
    )
    r.raise_for_status()
    d = r.json()["d"]
    return json.loads(d) if isinstance(d, str) else (d or [])


def _window(a: dt.date, b: dt.date) -> dict:
    return {"DateFrom": f"{a:%Y-%m-%d}T00:00:00", "DateTo": f"{b:%Y-%m-%d}T23:59:00"}


# --------------------------------------------------------------------------- #
def parse_imbalance(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"])
    df = pd.DataFrame(rows)
    ts = timeutil.as_utc(pd.to_datetime(df["UtcDate"]))
    out = [
        pd.DataFrame(
            {
                "series_id": f"borzen:si:{sfx}",
                "timestamp": ts,
                "value": pd.to_numeric(df[f], errors="coerce"),
                "quality_flag": None if f == "Sipx" else df["StatusBO"],
            }
        )
        for f, (sfx, _) in IMBALANCE.items()
        if f in df.columns
    ]
    return pd.concat(out, ignore_index=True).dropna(subset=["value"])


def parse_bmi(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value"])
    df = pd.DataFrame(rows)
    local = pd.DatetimeIndex(pd.to_datetime(df["Date"]))
    # the repeated hour of the autumn change cannot be told apart and is dropped, as is the skipped one
    ts = timeutil.local_to_utc(local, ambiguous="NaT", nonexistent="NaT")
    out = [
        pd.DataFrame(
            {
                "series_id": f"borzen:si:{sfx}",
                "timestamp": ts,
                "value": pd.to_numeric(df[f], errors="coerce").to_numpy(),
            }
        )
        for f, sfx in [("IndexPrice", "balancing_index_price"), ("IndexQuantity", "balancing_index_quantity")]
    ]
    return pd.concat(out, ignore_index=True).dropna(subset=["timestamp", "value"])


def parse_forecast(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value"])
    df = pd.DataFrame(rows)
    df["day"] = pd.to_datetime(df["Date"]).dt.normalize()
    n_day = df.groupby("day")["Hour"].transform("max")
    step_min = n_day.gt(25).map({True: 15, False: 60})
    midnight = timeutil.local_to_utc(pd.DatetimeIndex(df["day"]))  # 00:00 is never repeated or skipped
    ts = midnight + pd.to_timedelta((df["Hour"] - 1) * step_min, unit="min")
    to_mw = 60 / step_min
    out = [
        pd.DataFrame(
            {
                "series_id": f"borzen:si:{sfx}",
                "timestamp": ts,
                "value": (pd.to_numeric(df[f], errors="coerce") * to_mw).to_numpy(),
            }
        )
        for f, sfx in [("Production", "forecast_production"), ("Consumption", "forecast_consumption")]
    ]
    return pd.concat(out, ignore_index=True).dropna(subset=["value"])


DATASETS = {  # what -> (method, extra request fields, parser, request window in days)
    "imbalance": (
        "GetPriceDeviation",
        {"Aggregation": "Interval", "Series": ["Cpoz_", "Cneg_", "Sipx"], "StatusBO": 1},
        parse_imbalance,
        366,
    ),
    "bmi": (
        "GetBalancingMarketIndex",
        {"Aggregation": "Hour", "Series": ["IndexPrice", "IndexQuantity"]},
        parse_bmi,
        31,
    ),
    "forecast": ("GetProductionForecast", {"Aggregation": "Interval", "Series": []}, parse_forecast, 366),
}
META = {  # dataset -> (series suffix, unit, covariate type, label, statistic, time label)
    "imbalance": [(sfx, "EUR/MWh", "past", label, None, None) for sfx, label in IMBALANCE.values()],
    "bmi": [
        (
            "balancing_index_price",
            "EUR/MWh",
            "past",
            "Balancing platform price index: mean price of trades concluded in the interval",
            "mean",
            "period_start",
        ),
        (
            "balancing_index_quantity",
            "MWh",
            "past",
            "Balancing platform: summed quantity of trades concluded in the interval",
            "sum",
            "period_start",
        ),
    ],
    "forecast": [
        (
            "forecast_production",
            "MW",
            "known_future",
            "D+1 production forecast of the balance scheme (closed contracts + operational forecasts)",
            "mean",
            "period_start",
        ),
        (
            "forecast_consumption",
            "MW",
            "known_future",
            "D+1 consumption forecast of the balance scheme (closed contracts + operational forecasts)",
            "mean",
            "period_start",
        ),
    ],
}


def meta(what: str) -> list[SeriesMeta]:
    return [
        SeriesMeta(
            f"borzen:si:{sfx}",
            domain=DOMAIN,
            station_name=STATION,
            variable=sfx,
            unit=unit,
            statistic=stat,
            time_label=label_t,
            time_source="feed",
            aliases={"site_name": "station_name"},
            extra={
                "label": label,
                "region": "SI",
                "dataset": what,
                "covariate_type": cov,
                "provenance": "Borzen d.o.o., https://ot.borzen.si/Domov/Podatki-trga",
            },
        )
        for sfx, unit, cov, label, stat, label_t in META[what]
    ]


def _datasets(opts: Options) -> list[str]:
    items = opts.items(DATASETS)
    unknown = [x for x in items if x not in DATASETS]
    if unknown:
        raise SystemExit(f"borzen: unknown dataset {unknown} (known: {', '.join(DATASETS)})")
    return items


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per dataset and year, from the first day the provider has data to today (the forecast:
    to tomorrow). The last REFRESH_CHUNKS[dataset] years are open: they are asked again on every run
    (the final settlement of the imbalance prices comes months later)."""
    out = []
    for what in _datasets(opts):
        end = opts.end or opts.today + dt.timedelta(days=1 if what == "forecast" else 0)
        out += plan_years(
            opts.start or START[what],
            end,
            name=lambda a, b, is_open, w=what: f"{w}_{a.year}",
            open_last=REFRESH_CHUNKS[what],
            today=opts.today,
            item=what,
        )
    return out


def run(product: str, opts: Options) -> list[str]:
    sess = calm_session()

    def fetch_one(c: Chunk):
        method, extra, parser, days = DATASETS[c.item]
        frames, cur = [], c.start
        while cur <= c.end:
            nxt = min(c.end, cur + dt.timedelta(days=days - 1))
            frames.append(parser(call(sess, method, {**_window(cur, nxt), **extra})))
            cur = nxt + dt.timedelta(days=1)
        df = pd.concat(frames, ignore_index=True)
        if df.empty:
            log.warning("borzen %s %d: no data", c.item, c.start.year)
            return None
        return df.drop_duplicates(["series_id", "timestamp"], keep="last")

    names = run_chunks(NAME, plan(product, opts), fetch_one, opts, refresh_open_after=REFRESH_OPEN)
    if not opts.dry_run:
        for what in _datasets(opts):
            write_series_meta(NAME, meta(what))
    return names
