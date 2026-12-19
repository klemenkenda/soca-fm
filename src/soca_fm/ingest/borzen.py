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
import time

import pandas as pd

from .common import already_done, get_session, save_frame, write_series_meta

NAME = "borzen"
DOMAIN = "energy"
DESCRIPTION = "Borzen market operator: imbalance prices (2020->), balancing platform index, D+1 production/consumption forecast"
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
TZ = "Europe/Ljubljana"
START = {"imbalance": dt.date(2020, 9, 1), "bmi": dt.date(2020, 7, 31), "forecast": dt.date(2020, 1, 1)}
REFRESH_CHUNKS = {"imbalance": 2, "bmi": 1, "forecast": 1}   # trailing yearly chunks re-downloaded
IMBALANCE = {  # field -> (series suffix, label)
    "Cpoz_": ("imbalance_price_pos", "Positive imbalance price (final)"),
    "Cneg_": ("imbalance_price_neg", "Negative imbalance price (final)"),
    "Cpoz": ("imbalance_price_pos_basic", "Positive imbalance price, basic (before correction)"),
    "Cneg": ("imbalance_price_neg_basic", "Negative imbalance price, basic (before correction)"),
    "Sipx": ("sipx", "SIPX day-ahead price index (BSP SouthPool)"),
}
log = logging.getLogger(__name__)


def call(sess, method: str, data: dict) -> list[dict]:
    r = sess.post(WS + method, data=json.dumps({"data": data}),
                  headers={"Content-Type": "application/json; charset=utf-8", "Accept-Language": "sl-SI"},
                  timeout=300)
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
    ts = pd.to_datetime(df["UtcDate"]).dt.tz_localize("UTC")
    out = [pd.DataFrame({"series_id": f"borzen:si:{sfx}", "timestamp": ts,
                         "value": pd.to_numeric(df[f], errors="coerce"),
                         "quality_flag": None if f == "Sipx" else df["StatusBO"]})
           for f, (sfx, _) in IMBALANCE.items() if f in df.columns]
    return pd.concat(out, ignore_index=True).dropna(subset=["value"])


def parse_bmi(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value"])
    df = pd.DataFrame(rows)
    local = pd.DatetimeIndex(pd.to_datetime(df["Date"]))
    ts = local.tz_localize(TZ, ambiguous="NaT", nonexistent="NaT").tz_convert("UTC")
    out = [pd.DataFrame({"series_id": f"borzen:si:{sfx}", "timestamp": ts,
                         "value": pd.to_numeric(df[f], errors="coerce").to_numpy()})
           for f, sfx in [("IndexPrice", "balancing_index_price"), ("IndexQuantity", "balancing_index_quantity")]]
    return pd.concat(out, ignore_index=True).dropna(subset=["timestamp", "value"])


def parse_forecast(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["series_id", "timestamp", "value"])
    df = pd.DataFrame(rows)
    df["day"] = pd.to_datetime(df["Date"]).dt.normalize()
    n_day = df.groupby("day")["Hour"].transform("max")
    step_min = n_day.gt(25).map({True: 15, False: 60})
    midnight = pd.DatetimeIndex(df["day"]).tz_localize(TZ).tz_convert("UTC")
    ts = midnight + pd.to_timedelta((df["Hour"] - 1) * step_min, unit="min")
    to_mw = 60 / step_min
    out = [pd.DataFrame({"series_id": f"borzen:si:{sfx}", "timestamp": ts,
                         "value": (pd.to_numeric(df[f], errors="coerce") * to_mw).to_numpy()})
           for f, sfx in [("Production", "forecast_production"), ("Consumption", "forecast_consumption")]]
    return pd.concat(out, ignore_index=True).dropna(subset=["value"])


DATASETS = {  # what -> (method, extra request fields, parser, request window in days)
    "imbalance": ("GetPriceDeviation", {"Aggregation": "Interval", "Series": ["Cpoz_", "Cneg_", "Sipx"],
                                        "StatusBO": 1}, parse_imbalance, 366),
    "bmi": ("GetBalancingMarketIndex", {"Aggregation": "Hour", "Series": ["IndexPrice", "IndexQuantity"]},
            parse_bmi, 31),
    "forecast": ("GetProductionForecast", {"Aggregation": "Interval", "Series": []}, parse_forecast, 366),
}
META = {
    "imbalance": [(sfx, "EUR/MWh", "past", label) for sfx, label in IMBALANCE.values()],
    "bmi": [("balancing_index_price", "EUR/MWh", "past",
             "Balancing platform price index: mean price of trades concluded in the interval"),
            ("balancing_index_quantity", "MWh", "past",
             "Balancing platform: summed quantity of trades concluded in the interval")],
    "forecast": [("forecast_production", "MW", "known_future",
                  "D+1 production forecast of the balance scheme (closed contracts + operational forecasts)"),
                 ("forecast_consumption", "MW", "known_future",
                  "D+1 consumption forecast of the balance scheme (closed contracts + operational forecasts)")],
}


def run_dataset(sess, what: str, force: bool):
    method, extra, parser, days = DATASETS[what]
    end = dt.date.today() + dt.timedelta(days=1 if what == "forecast" else 0)
    years = list(range(START[what].year, end.year + 1))
    for i, y in enumerate(years):
        name = f"{what}_{y}"
        refresh = i >= len(years) - REFRESH_CHUNKS[what]
        if already_done(NAME, name) and not force and not refresh:
            continue
        a, b = max(START[what], dt.date(y, 1, 1)), min(end, dt.date(y, 12, 31))
        frames, cur = [], a
        while cur <= b:
            nxt = min(b, cur + dt.timedelta(days=days - 1))
            frames.append(parser(call(sess, method, {**_window(cur, nxt), **extra})))
            cur = nxt + dt.timedelta(days=1)
        df = pd.concat(frames, ignore_index=True)
        if df.empty:
            log.warning("borzen %s %d: no data", what, y)
            continue
        save_frame(df.drop_duplicates(["series_id", "timestamp"], keep="last"), NAME, name)
    write_series_meta(NAME, [
        {"series_id": f"borzen:si:{sfx}", "domain": DOMAIN, "unit": unit, "variable": sfx, "label": label,
         "region": "SI", "site_name": "Borzen market data (Slovenia)", "dataset": what,
         "covariate_type": cov, "provenance": "Borzen d.o.o., https://ot.borzen.si/Domov/Podatki-trga"}
        for sfx, unit, cov, label in META[what]])


def add_arguments(p):
    p.add_argument("--what", default="imbalance,bmi,forecast", help="comma list of imbalance, bmi, forecast")
    p.add_argument("--force", action="store_true", help="re-download closed years too")
    p.add_argument("--loop-minutes", type=float, default=None,
                   help="repeat every N minutes (e.g. 720 to pick up each day's D+1 forecast)")


def run(args):
    sess = get_session()
    while True:
        for what in args.what.split(","):
            try:
                run_dataset(sess, what.strip(), args.force)
            except Exception as e:
                log.error("borzen %s failed: %s", what, e)
                if not args.loop_minutes:
                    raise
        if not args.loop_minutes:
            break
        log.info("borzen: next run in %.0f min", args.loop_minutes)
        time.sleep(args.loop_minutes * 60)
