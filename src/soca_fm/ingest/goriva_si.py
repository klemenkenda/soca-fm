"""Slovenian retail fuel prices: per station (goriva.si) and national weekly (EU Oil Bulletin).

  history   Per-station DAILY prices since 2020-10-02 for ~550 stations and 10 fuels.
            goriva.si itself serves only current prices. The history comes from
            the community git-scraper https://github.com/stefanb/goriva-data
            (hourly snapshots since 2020-10-01, rebuilt as ``history/daily/<year>.csv``
            change events = price in effect at 03:00 Europe/Ljubljana). We forward-fill
            the events to one row per station/fuel/day until the station disappears,
            and add a national daily median per fuel. NB: that repo has NO licence file;
            fine for internal research, ask the author (stefanb) before redistributing.
  snapshot  Current prices straight from the goriva.si API (no auth), e.g. as a
            fallback if the git-scraper stops. Run on a schedule or with
            --loop-minutes to build our own archive. Series ids match ``history``.
  wob       EU Weekly Oil Bulletin, Slovenian national average consumer prices with
            and without taxes (Euro-super 95, diesel, heating oil, LPG), weekly
            (Mondays) since 2005-01-03. Source: European Commission DG ENER.

goriva.si API (https://goriva.si/api/v1/):
  search/?format=json&page=N  25 stations/page (page_size ignored), follow ``next``
  fuel/  franchise/           code lists
Fuel codes: 95, dizel, 98, 100, dizel-premium, avtoplin-lpg, KOEL (heating oil),
hvo, cng, lng (EUR/L; cng/lng EUR/kg). Source typos (0.001, 1020.0, ...) are kept
and flagged ``suspect``; they are excluded from the national median.

Context: 95 and diesel off motorways were price-capped by the government (weekly,
Tuesdays) for most of 2020-2026; deregulated on 2026-12-16.
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import logging
import time

import numpy as np
import pandas as pd

from .common import (cached_download, get_session, save_frame, save_raw,
                     write_series_meta)

NAME = "goriva"
DOMAIN = "energy"
DESCRIPTION = "Fuel prices: goriva.si per-station daily history since 2020 (via git-scraper), live snapshots, EU Oil Bulletin SI weekly since 2005"
AUTH = None
PROVENANCE = dict(
    publisher="goriva.si (Slovenian fuel price portal; the goriva-data README credits the Ministry for economic "
              "development); price history via the goriva-data git scraper (GitHub stefanb); EU Weekly Oil "
              "Bulletin (European Commission, DG ENER)",
    landing="https://goriva.si/",
    endpoints=["https://goriva.si/api/v1/", "https://raw.githubusercontent.com/stefanb/goriva-data/master/history",
               "https://energy.ec.europa.eu/document/download/906e60ca-8b6a-44e7-8589-652854d2fd3f_en"],
    licence="goriva.si: not stated; goriva-data repository: no licence file; Weekly Oil Bulletin: CC BY 4.0 "
            "(Commission re-use policy)",
    licence_short="not stated (prices); CC BY 4.0 (Oil Bulletin)",
    licence_url="https://commission.europa.eu/legal-notice_en",
    attribution="Cene naftnih derivatov, goriva.si; history: https://github.com/stefanb/goriva-data; "
                "Weekly Oil Bulletin, European Commission, "
                "https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en (CC BY 4.0)",
    notes="The per-station history is a third-party scrape of goriva.si (repository has no licence file): "
          "research use with attribution; the scraper's commit is not pinned (master branch).",
    watch=["no licence stated for goriva.si prices or the goriva-data repository"],
    checked="2026-12-19",
)

API = "https://goriva.si/api/v1"
HIST_RAW = "https://raw.githubusercontent.com/stefanb/goriva-data/master/history"
HIST_START_YEAR = 2020
WOB_URL = ("https://energy.ec.europa.eu/document/download/906e60ca-8b6a-44e7-8589-652854d2fd3f_en"
           "?filename=Weekly_Oil_Bulletin_Prices_History_maticni_4web.xlsx")
WOB_FUELS = {"euro95": "95", "diesel": "dizel", "heating_oil": "KOEL", "LPG": "avtoplin-lpg"}
PER_KG = {"cng", "lng"}
PLAUSIBLE = (0.3, 5.0)  # EUR/L (or /kg); outside = source typo
log = logging.getLogger(__name__)


def _unit(fuel: str) -> str:
    return "EUR/kg" if fuel in PER_KG else "EUR/L"


def _flag(values: pd.Series) -> pd.Series:
    ok = values.between(*PLAUSIBLE)
    return pd.Series(np.where(ok, None, "suspect"), index=values.index, dtype=object)


# --------------------------------------------------------------------------- #
# history (stefanb/goriva-data)
# --------------------------------------------------------------------------- #
def _hist_csv(sess, rel: str, max_age_days: float | None) -> pd.DataFrame:
    path = cached_download(f"{HIST_RAW}/{rel}", "goriva_" + rel.replace("/", "_"), sess,
                           max_age_days=max_age_days)
    return pd.read_csv(path, dtype={"fuel": str, "code": str})


def expand_daily(events: pd.DataFrame, end_dates: pd.Series) -> pd.DataFrame:
    """Change events (date, station_pk, fuel, price) -> one row per day.

    An event holds until the next event of the same (station, fuel); the last one
    until ``end_dates[station_pk]`` (inclusive). Empty price = fuel not offered:
    no rows for that interval.
    """
    ev = events.sort_values(["station_pk", "fuel", "date"]).reset_index(drop=True)
    nxt = ev.groupby(["station_pk", "fuel"])["date"].shift(-1)
    today = pd.Timestamp(dt.date.today())
    last = ev["station_pk"].map(end_dates).fillna(today) + pd.Timedelta(days=1)
    ev["until"] = nxt.fillna(last)  # exclusive
    ev = ev[ev["price"].notna() & (ev["until"] > ev["date"])]
    n = (ev["until"] - ev["date"]).dt.days.to_numpy()
    rep = ev.loc[ev.index.repeat(n)]
    offset = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
    return pd.DataFrame({
        "station_pk": rep["station_pk"].to_numpy(),
        "fuel": rep["fuel"].to_numpy(),
        "date": rep["date"].to_numpy() + pd.to_timedelta(offset, unit="D"),
        "price": rep["price"].to_numpy(),
    })


def run_history(sess, start_year: int):
    today = pd.Timestamp(dt.date.today())
    stations = _hist_csv(sess, "stations.csv", 0.5)
    franchises = _hist_csv(sess, "franchises.csv", 7).set_index("pk")["name"]
    fuels = _hist_csv(sess, "fuels.csv", 7).set_index("code")["long_name"]

    frames = []
    for y in range(HIST_START_YEAR, today.year + 1):
        # past years are append-only and never change; refresh only the current one
        frames.append(_hist_csv(sess, f"daily/{y}.csv", 0.5 if y >= today.year - 1 else None))
    events = pd.concat(frames, ignore_index=True)
    events["date"] = pd.to_datetime(events["date"])
    log.info("history: %d change events, %d stations", len(events), events["station_pk"].nunique())

    last_seen = pd.to_datetime(stations.set_index("pk")["last_seen"], utc=True)
    last_seen = last_seen.dt.tz_convert("Europe/Ljubljana").dt.tz_localize(None).dt.normalize()
    end_dates = last_seen.fillna(today)
    daily = expand_daily(events, end_dates)
    daily = daily[daily["date"].dt.year >= start_year]
    daily["quality_flag"] = _flag(daily["price"])
    log.info("history: %d station-days", len(daily))

    # national daily median per fuel (+ station count) over plausible prices
    ok = daily[daily["quality_flag"].isna()]
    nat = ok.groupby(["fuel", "date"])["price"].agg(["median", "count"]).reset_index()

    for y, part in daily.groupby(daily["date"].dt.year):
        out = pd.DataFrame({
            "series_id": "goriva:" + part["station_pk"].astype(str) + ":" + part["fuel"],
            "timestamp": part["date"], "value": part["price"],
            "quality_flag": part["quality_flag"]})
        save_frame(out, NAME, f"stations_daily_{y}")
    nat_long = pd.concat([
        pd.DataFrame({"series_id": "goriva:si:median:" + nat["fuel"], "timestamp": nat["date"],
                      "value": nat["median"]}),
        pd.DataFrame({"series_id": "goriva:si:n_stations:" + nat["fuel"], "timestamp": nat["date"],
                      "value": nat["count"]}),
    ])
    save_frame(nat_long, NAME, "national_daily")

    meta = []
    st = stations.set_index("pk")
    for (pk, fuel) in daily[["station_pk", "fuel"]].drop_duplicates().itertuples(index=False):
        s = st.loc[pk] if pk in st.index else None
        meta.append({
            "series_id": f"goriva:{pk}:{fuel}", "domain": DOMAIN, "freq": "1D",
            "unit": _unit(fuel), "variable": f"price_{fuel}", "fuel": fuel,
            "fuel_name": fuels.get(fuel), "station_pk": int(pk), "station_id": str(pk),
            "dataset": "stations",
            **({} if s is None else {
                "station_name": s["name"], "address": s["address"], "zip_code": s["zip_code"],
                "lat": s["lat"], "lon": s["lng"],
                "franchise": franchises.get(s["franchise_pk"]),
                "first_seen": s["first_seen"],
                "last_seen": None if pd.isna(s["last_seen"]) else s["last_seen"]}),
            "timestamp_note": "local date; price in effect at 03:00 Europe/Ljubljana",
            "provenance": "goriva.si via github.com/stefanb/goriva-data (no licence file)",
            "covariate_type": "past"})
    for fuel in nat["fuel"].unique():
        meta.append({"series_id": f"goriva:si:median:{fuel}", "domain": DOMAIN, "freq": "1D",
                     "unit": _unit(fuel), "variable": f"price_{fuel}", "fuel": fuel,
                     "fuel_name": fuels.get(fuel), "region": "SI", "aggregation": "median",
                     "dataset": "national",
                     "covariate_type": "past"})
        meta.append({"series_id": f"goriva:si:n_stations:{fuel}", "domain": DOMAIN, "freq": "1D",
                     "unit": "stations", "variable": f"n_stations_{fuel}", "fuel": fuel,
                     "dataset": "national",
                     "region": "SI", "covariate_type": "past"})
    write_series_meta(NAME, meta)


# --------------------------------------------------------------------------- #
# snapshot (goriva.si API)
# --------------------------------------------------------------------------- #
def fetch_snapshot(sess) -> dict:
    """All stations from the paginated search endpoint, deduplicated by pk."""
    url = f"{API}/search/?format=json&page=1"
    stations: dict[int, dict] = {}
    for _ in range(200):
        r = sess.get(url, timeout=60)
        r.raise_for_status()
        js = r.json()
        for s in js["results"]:
            stations.setdefault(s["pk"], s)
        url = js.get("next")
        if not url:
            break
    return {"count": len(stations), "results": sorted(stations.values(), key=lambda s: s["pk"])}


def parse_snapshot(js: dict, fetched: pd.Timestamp) -> pd.DataFrame:
    rows = [(f"goriva:{s['pk']}:{fuel}", fetched, price)
            for s in js["results"] for fuel, price in (s.get("prices") or {}).items()
            if price is not None]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    df["quality_flag"] = _flag(df["value"].astype(float))
    return df


def run_snapshot(sess):
    franchises = {f["pk"]: f["name"] for f in sess.get(f"{API}/franchise/", timeout=60).json()}
    fetched = pd.Timestamp.now(tz="UTC").floor("min")
    js = fetch_snapshot(sess)
    stamp = fetched.strftime("%Y%m%dT%H%M")
    save_raw(gzip.compress(json.dumps(js, ensure_ascii=False).encode()), NAME,
             f"snapshot/{fetched:%Y%m%d}/search_{stamp}.json.gz")
    save_frame(parse_snapshot(js, fetched), NAME, f"snapshot_{stamp}")
    write_series_meta(NAME, [
        {"series_id": f"goriva:{s['pk']}:{fuel}", "domain": DOMAIN, "unit": _unit(fuel),
         "variable": f"price_{fuel}", "fuel": fuel, "station_pk": s["pk"],
         "station_id": str(s["pk"]), "dataset": "stations",
         "station_name": s["name"], "address": s["address"], "zip_code": s["zip_code"],
         "lat": s["lat"], "lon": s["lng"], "franchise": franchises.get(s["franchise"]),
         "covariate_type": "past"}
        for s in js["results"] for fuel, p in (s.get("prices") or {}).items()
        if p is not None])


# --------------------------------------------------------------------------- #
# wob (EU Weekly Oil Bulletin)
# --------------------------------------------------------------------------- #
def parse_wob(xlsx: bytes | str) -> pd.DataFrame:
    """SI columns of the 'Prices with/wo taxes' sheets -> tidy EUR/L weekly rows."""
    src = io.BytesIO(xlsx) if isinstance(xlsx, bytes) else xlsx
    frames = []
    for sheet, tax in [("Prices with taxes", "with_tax"), ("Prices wo taxes", "wo_tax")]:
        df = pd.read_excel(src, sheet_name=sheet, header=0)
        first = df.iloc[:, 0]  # Excel dates, plus header/footnote text rows
        date = pd.to_datetime(first.where(first.map(lambda x: isinstance(x, dt.datetime))))
        for wob_name, fuel in WOB_FUELS.items():
            col = f"SI_price_{tax}_{wob_name}"
            v = pd.to_numeric(df[col], errors="coerce") / 1000.0  # EUR/1000 L -> EUR/L
            frames.append(pd.DataFrame({"series_id": f"wob:si:{fuel}:{tax}",
                                        "timestamp": date, "value": v}))
    out = pd.concat(frames).dropna(subset=["timestamp", "value"])
    return out.drop_duplicates(["series_id", "timestamp"])


def run_wob(sess):
    path = cached_download(WOB_URL, "weekly_oil_bulletin_history.xlsx", sess, max_age_days=1)
    df = parse_wob(str(path))
    save_frame(df, NAME, "wob_si_weekly")
    write_series_meta(NAME, [
        {"series_id": sid, "domain": DOMAIN, "freq": "1W", "unit": "EUR/L",
         "fuel": sid.split(":")[2], "variable": "price_" + sid.split(":")[3], "region": "SI",
         "dataset": "wob",
         "timestamp_note": "Monday of the reporting week",
         "provenance": "European Commission, Weekly Oil Bulletin (price history file)",
         "covariate_type": "past"}
        for sid in df["series_id"].unique()])


# --------------------------------------------------------------------------- #
def add_arguments(p):
    p.add_argument("--what", default="history,wob", help="comma list of history, snapshot, wob")
    p.add_argument("--start-year", type=int, default=HIST_START_YEAR,
                   help="history: first year to write (default 2020)")
    p.add_argument("--loop-minutes", type=float, default=None,
                   help="repeat the whole run every N minutes (e.g. 1440 = daily refresh)")


def run(args):
    sess = get_session()
    steps = {"history": lambda: run_history(sess, args.start_year),
             "snapshot": lambda: run_snapshot(sess),
             "wob": lambda: run_wob(sess)}
    while True:
        for what in args.what.split(","):
            try:
                steps[what.strip()]()
            except Exception as e:  # keep looping
                log.error("goriva %s failed: %s", what, e)
                if not args.loop_minutes:
                    raise
        if not args.loop_minutes:
            break
        log.info("goriva: next run in %.0f min", args.loop_minutes)
        time.sleep(args.loop_minutes * 60)
