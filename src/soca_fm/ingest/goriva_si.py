"""Slovenian retail fuel prices: per station (goriva.si) and national weekly (EU Oil Bulletin).

  history   Per-station DAILY prices since 2020-10-02 for ~550 stations and 10 fuels.
            goriva.si itself serves only current prices. The history comes from
            the community git-scraper https://github.com/stefanb/goriva-data
            (hourly snapshots since 2020-10-01, rebuilt as ``history/daily/<year>.csv``
            change events = price in effect at 03:00 local time). We forward-fill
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

Before 2020-10: the IJS crawl of the goriva.si price-change table, 2019-01-29 →
2020-09-16, imported by ``atena --what goriva`` into files/legacy/ (stations matched
to goriva.si ids by address and name; unmatched ones get ``legacy-<hash>`` ids).
``history`` merges it in when present. Prices in force when that crawl started
begin on its first day; days between its end and the git-scraper's first
snapshot (2020-09-17 → 2020-10-01) carry the last price, flagged ``gap_filled``.

Context: 95 and diesel off motorways were price-capped by the government (weekly,
Tuesdays) for most of 2020-2026; deregulated on 2026-12-16.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging

import numpy as np
import pandas as pd

from . import timeutil
from .chunks import Chunk, todo
from .common import cached_download, save_frame, source_dir, write_series_meta
from .contract import Alias, Connector, Options, Product
from .http import calm_session
from .meta import SeriesMeta, period
from .poller import FeedSpec, Poller

NAME = "goriva"
DOMAIN = "energy"
DESCRIPTION = "Fuel prices: goriva.si per-station daily history since 2020 (via git-scraper), live snapshots, EU Oil Bulletin SI weekly since 2005"
AUTH = None
PROVENANCE = dict(
    publisher="goriva.si (Slovenian fuel price portal; the goriva-data README credits the Ministry for economic "
    "development); price history via the goriva-data git scraper (GitHub stefanb); EU Weekly Oil "
    "Bulletin (European Commission, DG ENER)",
    landing="https://goriva.si/",
    endpoints=[
        "https://goriva.si/api/v1/",
        "https://raw.githubusercontent.com/stefanb/goriva-data/master/history",
        "https://energy.ec.europa.eu/document/download/906e60ca-8b6a-44e7-8589-652854d2fd3f_en",
    ],
    licence="stated per dataset: none by goriva.si and the goriva-data repository, CC BY 4.0 for the Weekly Oil Bulletin "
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
# IJS crawl 2019-01-29 .. 2020-09-16, written by the ``atena`` module (files/<name>)
LEGACY_EVENTS = "legacy/goriva_changes_2019_2020.csv.gz"
LEGACY_STATIONS = "legacy/stations_2019_2020.csv"
LEGACY_STATS = "legacy/extract_stats.json"
LEGACY_START_YEAR = 2019
WOB_URL = (
    "https://energy.ec.europa.eu/document/download/906e60ca-8b6a-44e7-8589-652854d2fd3f_en"
    "?filename=Weekly_Oil_Bulletin_Prices_History_maticni_4web.xlsx"
)
WOB_FUELS = {"euro95": "95", "diesel": "dizel", "heating_oil": "KOEL", "LPG": "avtoplin-lpg"}
PER_KG = {"cng", "lng"}
PLAUSIBLE = (0.3, 5.0)  # EUR/L (or /kg); outside = source typo
DAY = dt.timedelta(days=1)
REFRESH_OPEN = dt.timedelta(hours=1)
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        # the scheduler's one job ``goriva`` runs the three products together (history, wob, snapshot)
        Product("history", mode="periodic", every=DAY),
        Product("wob", mode="periodic", every=DAY),
        Product(
            "snapshot",
            mode="periodic",
            every=DAY,
            job="goriva",
            args="--what history,wob,snapshot",
            title="Fuel prices",
            timeout=dt.timedelta(minutes=360),
            chunked=False,
        ),
    ],
    default=("history", "wob"),
    aliases=[
        Alias("--what", to="product"),
        Alias("--start-year", to="start", year=True),  # history: first year to write (default 2019)
        Alias("--loop-minutes", to="--repeat-minutes"),
    ],  # repeat the whole run every N minutes
)


def _unit(fuel: str) -> str:
    return "EUR/kg" if fuel in PER_KG else "EUR/L"


def _flag(values: pd.Series) -> pd.Series:
    ok = values.between(*PLAUSIBLE)
    return pd.Series(np.where(ok, None, "suspect"), index=values.index, dtype=object)


TIMESTAMP_NOTE = f"local date; price in effect at 03:00 {timeutil.LOCAL}"
_FIXED = ("series_id", "domain", "station_id", "station_name", "variable", "unit", "lat", "lon")


def _number(x):
    return None if x is None or pd.isna(x) else float(x)


def _series_meta(rec: dict, **fixed) -> SeriesMeta:
    """A record as the module always wrote it -> SeriesMeta: names that are fixed fields go there, every other
    name (``freq`` in its old spelling too) is written as before. ``fixed``: what else the module knows."""
    main = {k: rec[k] for k in _FIXED if k in rec}
    for c in ("lat", "lon"):
        if c in main:
            main[c] = _number(main[c])
    return SeriesMeta(**main, **fixed, extra={k: v for k, v in rec.items() if k not in main})


def _daily(rec: dict) -> SeriesMeta:
    """A daily series of the history: the label is the local date (D-004), the date comes from the data."""
    return _series_meta(rec, period=period(rec["freq"]), time_label="local_day", time_source="feed")


# --------------------------------------------------------------------------- #
# history (stefanb/goriva-data)
# --------------------------------------------------------------------------- #
def _hist_csv(sess, rel: str, max_age_days: float | None) -> pd.DataFrame:
    path = cached_download(f"{HIST_RAW}/{rel}", "goriva_" + rel.replace("/", "_"), sess, max_age_days=max_age_days)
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
    return pd.DataFrame(
        {
            "station_pk": rep["station_pk"].to_numpy(),
            "fuel": rep["fuel"].to_numpy(),
            "date": rep["date"].to_numpy() + pd.to_timedelta(offset, unit="D"),
            "price": rep["price"].to_numpy(),
        }
    )


def load_legacy() -> tuple[pd.DataFrame, pd.DataFrame, dict] | None:
    """The 2019-20 crawl prepared by ``atena --what goriva``: (events, stations, stats) or None."""
    d = source_dir(NAME) / "files"
    if not (d / LEGACY_EVENTS).exists():
        return None
    ev = pd.read_csv(d / LEGACY_EVENTS, dtype={"station_pk": str, "fuel": str}, parse_dates=["date"])
    st = pd.read_csv(d / LEGACY_STATIONS, dtype={"station_pk": str})
    stats = json.loads((d / LEGACY_STATS).read_text(encoding="utf-8"))
    return ev, st, stats


def merge_legacy(
    events: pd.DataFrame, end_dates: pd.Series, legacy: pd.DataFrame, crawl_start: pd.Timestamp, crawl_end: pd.Timestamp
):
    """Prepend the 2019-20 change events to the git-scraper's.

    * Prices in force when the crawl started (some set in 2017) begin at ``crawl_start``:
      earlier days were not observed by anyone we know of.
    * A (station, fuel) the crawl saw but the git-scraper's first snapshot lacks ends
      the day after ``crawl_end`` (when it stopped in the gap is unknown).
    * Stations only in the crawl end at ``crawl_end``.
    Returns (events, end_dates, first git-scraper date).
    """
    hist_start = events["date"].min()
    leg = legacy[legacy["date"] < hist_start][["date", "station_pk", "fuel", "price"]].copy()
    leg["date"] = leg["date"].clip(lower=crawl_start)
    leg = leg.sort_values("date").drop_duplicates(["station_pk", "fuel", "date"], keep="last")
    first = set(map(tuple, events.loc[events["date"] == hist_start, ["station_pk", "fuel"]].to_numpy()))
    gone = leg[["station_pk", "fuel"]].drop_duplicates()
    gone = gone[[(s, f) not in first for s, f in gone.itertuples(index=False)]]
    stop = gone.assign(date=crawl_end + pd.Timedelta(days=1), price=np.nan)
    only = sorted(set(leg["station_pk"]) - set(end_dates.index))
    end_dates = pd.concat([end_dates, pd.Series(crawl_end, index=only)])
    out = pd.concat([leg, stop, events], ignore_index=True)
    log.info(
        "history: + %d events from the 2019-20 crawl (%d station/fuel pairs end in the gap, "
        "%d stations only in the crawl)",
        len(leg),
        len(stop),
        len(only),
    )
    return out, end_dates, hist_start


def run_history(sess, start_year: int) -> list[str]:
    """Writes ``stations_daily_<year>`` for each year, ``national_daily`` and the metadata; returns the names written."""
    written: list[str] = []
    today = pd.Timestamp(dt.date.today())
    stations = _hist_csv(sess, "stations.csv", 0.5)
    stations["pk"] = stations["pk"].astype(str)
    franchises = _hist_csv(sess, "franchises.csv", 7).set_index("pk")["name"]
    fuels = _hist_csv(sess, "fuels.csv", 7).set_index("code")["long_name"]

    frames = []
    for y in range(HIST_START_YEAR, today.year + 1):
        # past years are append-only and never change; refresh only the current one
        frames.append(_hist_csv(sess, f"daily/{y}.csv", 0.5 if y >= today.year - 1 else None))
    events = pd.concat(frames, ignore_index=True)
    events["date"] = pd.to_datetime(events["date"])
    events["station_pk"] = events["station_pk"].astype(str)
    log.info("history: %d change events, %d stations", len(events), events["station_pk"].nunique())

    last_seen = pd.to_datetime(stations.set_index("pk")["last_seen"], utc=True)
    last_seen = timeutil.utc_to_local(last_seen).dt.normalize()
    end_dates = last_seen.fillna(today)

    legacy = load_legacy()
    gap = None
    if legacy is not None:
        lev, lst, lstats = legacy
        crawl_start, crawl_end = pd.Timestamp(lstats["crawl_start"]), pd.Timestamp(lstats["crawl_end"])
        events, end_dates, hist_start = merge_legacy(events, end_dates, lev, crawl_start, crawl_end)
        gap = (crawl_end, hist_start)
    daily = expand_daily(events, end_dates)
    daily = daily[daily["date"].dt.year >= start_year]
    daily["quality_flag"] = _flag(daily["price"])
    if gap is not None:  # carried over the days neither crawl saw
        in_gap = (daily["date"] > gap[0]) & (daily["date"] < gap[1]) & daily["quality_flag"].isna()
        daily.loc[in_gap, "quality_flag"] = "gap_filled"
    log.info("history: %d station-days", len(daily))

    # national daily median per fuel (+ station count) over plausible prices
    ok = daily[daily["quality_flag"].ne("suspect")]
    nat = ok.groupby(["fuel", "date"])["price"].agg(["median", "count"]).reset_index()
    if gap is not None:
        # the 2019 crawl sees a station only once its price changes: start the national
        # series when a fuel reaches 80 % of its usual 2019-20 station count
        ref = nat[nat["date"] < gap[0]].groupby("fuel")["count"].median()
        dense = nat[nat["count"] >= 0.8 * nat["fuel"].map(ref).fillna(0)].groupby("fuel")["date"].min()
        nat = nat[nat["date"] >= nat["fuel"].map(dense)]

    for y, part in daily.groupby(daily["date"].dt.year):
        out = pd.DataFrame(
            {
                "series_id": "goriva:" + part["station_pk"].astype(str) + ":" + part["fuel"],
                "timestamp": part["date"],
                "value": part["price"],
                "quality_flag": part["quality_flag"],
            }
        )
        if save_frame(out, NAME, f"stations_daily_{y}") is not None:
            written.append(f"stations_daily_{y}")
    nat_long = pd.concat(
        [
            pd.DataFrame(
                {"series_id": "goriva:si:median:" + nat["fuel"], "timestamp": nat["date"], "value": nat["median"]}
            ),
            pd.DataFrame(
                {"series_id": "goriva:si:n_stations:" + nat["fuel"], "timestamp": nat["date"], "value": nat["count"]}
            ),
        ]
    )
    if save_frame(nat_long, NAME, "national_daily") is not None:
        written.append("national_daily")

    meta = []
    st = stations.set_index("pk")
    leg_st = pd.DataFrame() if legacy is None else legacy[1].drop_duplicates("station_pk").set_index("station_pk")
    in_legacy = set() if legacy is None else set(legacy[0]["station_pk"])
    for pk, fuel in daily[["station_pk", "fuel"]].drop_duplicates().itertuples(index=False):
        s = st.loc[pk] if pk in st.index else None
        ls = leg_st.loc[pk] if s is None and pk in leg_st.index else None
        meta.append(
            _daily(
                {
                    "series_id": f"goriva:{pk}:{fuel}",
                    "domain": DOMAIN,
                    "freq": "1D",
                    "unit": _unit(fuel),
                    "variable": f"price_{fuel}",
                    "fuel": fuel,
                    "fuel_name": fuels.get(fuel),
                    "station_pk": int(pk) if str(pk).isdigit() else pk,
                    "station_id": str(pk),
                    "dataset": "stations",
                    **(
                        {}
                        if s is None
                        else {
                            "station_name": s["name"],
                            "address": s["address"],
                            "zip_code": s["zip_code"],
                            "lat": s["lat"],
                            "lon": s["lng"],
                            "franchise": franchises.get(s["franchise_pk"]),
                            "first_seen": s["first_seen"],
                            "last_seen": None if pd.isna(s["last_seen"]) else s["last_seen"],
                        }
                    ),
                    **(
                        {}
                        if ls is None
                        else {  # only in the 2019-20 crawl (closed or renamed before 2020-10)
                            "station_name": ls["place_name"],
                            "address": ls["place_address"],
                            "zip_code": str(ls["address"]).split(" ")[0],
                            "franchise": ls["franchise"],
                            "last_seen": str(gap[0].date()),
                        }
                    ),
                    "timestamp_note": TIMESTAMP_NOTE,
                    "provenance": (
                        "goriva.si: IJS crawl 2019-01-29..2020-09-16 (atena) + "
                        "github.com/stefanb/goriva-data (no licence file)"
                        if pk in in_legacy
                        else "goriva.si via github.com/stefanb/goriva-data (no licence file)"
                    ),
                    "covariate_type": "past",
                }
            )
        )
    for fuel in nat["fuel"].unique():
        meta.append(
            _daily(
                {
                    "series_id": f"goriva:si:median:{fuel}",
                    "domain": DOMAIN,
                    "freq": "1D",
                    "unit": _unit(fuel),
                    "variable": f"price_{fuel}",
                    "fuel": fuel,
                    "fuel_name": fuels.get(fuel),
                    "region": "SI",
                    "aggregation": "median",
                    "dataset": "national",
                    "covariate_type": "past",
                }
            )
        )
        meta.append(
            _daily(
                {
                    "series_id": f"goriva:si:n_stations:{fuel}",
                    "domain": DOMAIN,
                    "freq": "1D",
                    "unit": "stations",
                    "variable": f"n_stations_{fuel}",
                    "fuel": fuel,
                    "dataset": "national",
                    "region": "SI",
                    "covariate_type": "past",
                }
            )
        )
    write_series_meta(NAME, meta)
    return written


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


def snapshot_id(pk, fuel: str) -> str:
    """The price as read at one moment of the day. A key of its own: ``goriva:<pk>:<fuel>`` is the
    daily history, one value per local day (files written before 2026-12-21 share that key)."""
    return f"goriva:{pk}:{fuel}:snapshot"


def parse_snapshot(js: dict, fetched: pd.Timestamp) -> pd.DataFrame:
    rows = [
        (snapshot_id(s["pk"], fuel), fetched, price)
        for s in js["results"]
        for fuel, price in (s.get("prices") or {}).items()
        if price is not None
    ]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    df["quality_flag"] = _flag(df["value"].astype(float))
    return df


class Snapshot(Poller):
    """Today's prices of every station. Each poll is staged under ``_polls/<UTC day>/`` and a finished
    day becomes ``snapshot_<day>``; the raw answer is kept. (The older code wrote one table per
    poll, ``snapshot_<day>T<HHMM>``; those stay.)"""

    source = NAME
    feeds = {"snapshot": FeedSpec(every=DAY, time="fetch", raw_every=1)}  # the answer carries no time

    def __init__(self, session=None):
        self.session = session
        self.franchises: dict = {}

    def fetch(self, feed: str) -> bytes:
        session = self.session or calm_session()
        self.franchises = {f["pk"]: f["name"] for f in session.get(f"{API}/franchise/", timeout=60).json()}
        return json.dumps(fetch_snapshot(session), ensure_ascii=False).encode()

    def now(self) -> pd.Timestamp:
        return pd.Timestamp.now(tz="UTC").floor("min")

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp):
        js = json.loads(payload)
        meta = [
            {
                "series_id": snapshot_id(s["pk"], fuel),
                "domain": DOMAIN,
                "unit": _unit(fuel),
                "variable": f"price_{fuel}",
                "fuel": fuel,
                "station_pk": s["pk"],
                "station_id": str(s["pk"]),
                "dataset": "snapshot",
                "daily_series": f"goriva:{s['pk']}:{fuel}",
                "station_name": s["name"],
                "address": s["address"],
                "zip_code": s["zip_code"],
                "lat": s["lat"],
                "lon": s["lng"],
                "franchise": self.franchises.get(s["franchise"]),
                "covariate_type": "past",
            }
            for s in js["results"]
            for fuel, p in (s.get("prices") or {}).items()
            if p is not None
        ]
        return parse_snapshot(js, fetched_at), meta

    def raw_name(self, feed: str, fetched_at: pd.Timestamp) -> str:  # where the raw answers always went
        return f"snapshot/{fetched_at:%Y%m%d}/search_{fetched_at:%Y%m%dT%H%M}.json.gz"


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
            frames.append(pd.DataFrame({"series_id": f"wob:si:{fuel}:{tax}", "timestamp": date, "value": v}))
    out = pd.concat(frames).dropna(subset=["timestamp", "value"])
    return out.drop_duplicates(["series_id", "timestamp"])


def run_wob(sess) -> list[str]:
    path = cached_download(WOB_URL, "weekly_oil_bulletin_history.xlsx", sess, max_age_days=1)
    df = parse_wob(str(path))
    written = ["wob_si_weekly"] if save_frame(df, NAME, "wob_si_weekly") is not None else []
    write_series_meta(
        NAME,
        [
            SeriesMeta(
                sid,
                domain=DOMAIN,
                variable="price_" + sid.split(":")[3],
                unit="EUR/L",
                period=period("1W"),
                time_source="feed",
                extra={
                    "freq": "1W",
                    "fuel": sid.split(":")[2],
                    "region": "SI",
                    "dataset": "wob",
                    "timestamp_note": "Monday of the reporting week",
                    "provenance": "European Commission, Weekly Oil Bulletin (price history file)",
                    "covariate_type": "past",
                },
            )
            for sid in df["series_id"].unique()
        ],
    )
    return written


# --------------------------------------------------------------------------- #
def _start_year(opts: Options) -> int:
    return opts.start.year if opts.start else LEGACY_START_YEAR


def plan(product: str, opts: Options) -> list[Chunk]:
    """What a run writes. Both products write their files again every time (the history is rebuilt from the
    change events up to today), so all of it counts as open."""
    if product == "wob":
        return [Chunk("wob_si_weekly", open=True)]
    # the 2019-20 crawl of ``atena --what goriva`` adds 2019 when it is on disk
    legacy = (source_dir(NAME) / "files" / LEGACY_EVENTS).exists()
    first = max(_start_year(opts), LEGACY_START_YEAR if legacy else HIST_START_YEAR)
    return [
        Chunk(f"stations_daily_{y}", dt.date(y, 1, 1), dt.date(y, 12, 31), True)
        for y in range(first, opts.today.year + 1)
    ] + [Chunk("national_daily", open=True)]


def run(product: str, opts: Options) -> list[str] | None:
    if product == "snapshot":
        if opts.dry_run:
            return []
        if Snapshot().run(once=True).get("snapshot", 0) < 0:
            raise RuntimeError("the snapshot of the prices could not be read")
        return None
    # history and wob are rebuilt whole: the files go through the rule for open chunks (read again when older
    # than REFRESH_OPEN; the job runs once a day), and one stale file means one rebuild of all
    left = todo(NAME, plan(product, opts), force=opts.force, refresh_open_after=REFRESH_OPEN)
    if opts.dry_run:
        return [c.name for c in left]
    if not left:
        return []
    sess = calm_session()
    return run_history(sess, _start_year(opts)) if product == "history" else run_wob(sess)
