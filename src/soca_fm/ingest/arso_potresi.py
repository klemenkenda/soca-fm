"""ARSO earthquakes (potresi): events located by the Slovenian seismic network.

Feed: https://potresi.arso.gov.si/sc/potresi/public (JSON, no auth), newest first.
  A rolling window of the last ~30 days (by time, not count: Wayback copies hold
  40–82 events), Slovenia and the border region, down to about M0.2. Query
  parameters are ignored. Unlike EMSC/OGS, it did not list the midday Anhovo
  events (probably quarry blasts) in Dec 2026, but a 2023 copy does list some.
  Fields: OBJECTID (event id), TIME (local time with offset), LAT, LON, DEPTH (km),
  MAG1 (local magnitude), NSTA (stations used), VPIS (when ARSO last wrote the entry),
  GEOLOC (place, in Slovenian), ZAZNALI (felt reports), FELT, INTENZITETA/EMS_NUM
  (EMS-98 intensity, when assessed), REVISION, URL_SEIZMOGRAM/URL_INTENZITETA.

ARSO serves no history here, so this source builds its own archive and must run
more often than every ~4 weeks (the scheduler runs it daily). Each run:
  1. stores the raw JSON under files/feed/<yyyymmdd>/public_<stamp>.json.gz;
  2. merges the events into files/events.csv keyed by event_id. The latest feed
     wins, so ARSO's revisions of magnitude or location replace older values.
     An event that drops out of the feed while still inside its time span is kept
     with ``withdrawn_at`` set and left out of the series;
  3. records which UTC days the feed fully covered (files/coverage.json) and
     rebuilds the daily series from the whole archive.

Series (UTC days, like ``seismic``): arso:potresi:event_count and
arso:potresi:felt_count are 0 on covered days without events and missing on
days the archive does not cover; arso:potresi:max_magnitude exists only on days
with events. For the years before the archive started use ``seismic`` (EMSC),
which misses most events below ~M1.5 outside western Slovenia and includes blasts.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import logging
from urllib.parse import urljoin

import pandas as pd

from . import timeutil
from ._arso_net import arso_session as get_session, turn
from .common import save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Opt, Options, Product
from .meta import SeriesMeta, period

NAME = "arso_potresi"
DOMAIN = "geo"
DESCRIPTION = "ARSO earthquake feed (last ~30 days) → event archive + daily count / max magnitude"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO), Urad za seizmologijo",
    landing="https://www.arso.gov.si/potresi/",
    endpoints=["https://potresi.arso.gov.si/sc/potresi/public"],
    docs="https://potresi.arso.gov.si/",
    licence="not stated for the event feed. ARSO lists its seismic station network on OPSI as CC BY 4.0 "
    "('Priznanje avtorstva'), as it does its other monitoring data, but that listing covers station "
    "locations only",
    licence_short="not stated (feed); ARSO data on OPSI: CC BY 4.0",
    licence_url="https://podatki.gov.si/dataset/drzavna-mreza-potresnih-opazovalnic",
    attribution="Vir: ARSO, Urad za seizmologijo (https://potresi.arso.gov.si)",
    notes="Rolling ~30-day feed without history: the archive exists only through our daily runs, and the raw "
    "JSON of every run is kept in files/feed/. Earlier years: `seismic` (EMSC).",
    watch=[
        "no licence stated for the earthquake feed: research use with 'Vir: ARSO'; confirm with ARSO before "
        "redistributing"
    ],
    checked="2026-12-19",
)

URL = "https://potresi.arso.gov.si/sc/potresi/public"
WINDOW_DAYS = 28  # the feed spans ~30 days; count only days well inside it as covered
EVENT_COLS = [
    "event_id",
    "time",
    "lat",
    "lon",
    "depth_km",
    "magnitude",
    "n_stations",
    "location",
    "felt",
    "felt_reports",
    "intensity",
    "ems",
    "revision",
    "updated",
    "orid",
    "url_seismogram",
    "url_intensity",
    "first_seen",
    "last_seen",
    "withdrawn_at",
]
TIME_COLS = ["time", "updated", "first_seen", "last_seen", "withdrawn_at"]
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "feed",
            mode="periodic",
            every=dt.timedelta(days=1),
            job="arso_potresi",
            title="ARSO earthquakes (last 30 days)",
            timeout=dt.timedelta(minutes=60),
            chunked=False,
        )
    ],
    options=[
        Opt(
            "--window-days",
            type=int,
            default=WINDOW_DAYS,
            help="days before each fetch counted as fully covered by the feed",
        )
    ],
)


def parse_time(s: pd.Series, naive_tz: str) -> pd.Series:
    """Feed times -> UTC. Since 2025 they carry an offset; the 2023–2024 feed wrote
    TIME as 'dd.mm.yyyy HH:MM:SS' in UTC (checked against EMSC) and VPIS as
    'yyyy-mm-dd HH:MM:SS' local time, so naive values are read in ``naive_tz``."""
    s = s.astype("string").str.strip()
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns, UTC]")
    aware = s.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", na=False)
    if aware.any():
        out[aware] = pd.to_datetime(s[aware], utc=True, format="ISO8601")
    naive = ~aware & s.notna()
    if naive.any():
        v = s[naive]
        dmy = v.str.match(r"\d{2}\.\d{2}\.\d{4}")
        t = pd.to_datetime(v.where(~dmy), format="ISO8601", errors="coerce")
        t = t.fillna(pd.to_datetime(v.where(dmy), format="%d.%m.%Y %H:%M:%S", errors="coerce"))
        # the repeated autumn hour and the skipped spring hour of a local zone give no time
        out[naive] = timeutil.local_to_utc(t, ambiguous="NaT", nonexistent="NaT", tz=naive_tz)
    return out


def parse_feed(js: list[dict], fetched: pd.Timestamp) -> pd.DataFrame:
    """ARSO feed records -> one row per event (UTC times, absolute URLs)."""
    df = pd.DataFrame(js)
    if df.empty:
        return pd.DataFrame(columns=EVENT_COLS)
    na = pd.Series(pd.NA, index=df.index)
    col = lambda *names: next((df[n] for n in names if n in df), na)
    num = lambda *names: pd.to_numeric(col(*names), errors="coerce")
    count = lambda *names: num(*names).round().astype("Int64")
    url = lambda s: urljoin(URL, s) if isinstance(s, str) and s else None
    out = pd.DataFrame(
        {
            "event_id": count("OBJECTID"),
            "time": parse_time(df["TIME"], "UTC"),
            "lat": num("LAT"),
            "lon": num("LON"),
            "depth_km": num("DEPTH"),
            "magnitude": num("MAG1"),
            "n_stations": count("NSTA"),
            "location": col("GEOLOC"),
            "felt": count("FELT"),
            "felt_reports": count("ZAZNALI", "ODZIVI"),  # ODZIVI until 2024
            "intensity": col("INTENZITETA"),
            "ems": num("EMS_NUM"),
            "revision": count("REVISION"),
            "updated": parse_time(col("VPIS"), timeutil.LOCAL),
            "orid": count("ORID"),
            "url_seismogram": col("URL_SEIZMOGRAM").map(url),
            "url_intensity": col("URL_INTENZITETA").map(url),
        }
    )
    out["first_seen"] = out["last_seen"] = fetched
    out["withdrawn_at"] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns, UTC]")
    return out[EVENT_COLS]


def merge_events(old: pd.DataFrame, new: pd.DataFrame, fetched: pd.Timestamp) -> pd.DataFrame:
    """Latest feed wins; keep first_seen; flag events that vanished inside the feed's span."""
    if old.empty:
        return new.sort_values("time", ascending=False).reset_index(drop=True)
    old = old.copy()
    first = old.set_index("event_id")["first_seen"]
    new = new.copy()
    new["first_seen"] = new["event_id"].map(first).fillna(new["first_seen"])
    kept = old[~old["event_id"].isin(new["event_id"])]
    if not new.empty:  # gone from the feed although newer than its oldest event
        gone = (kept["time"] >= new["time"].min()) & kept["withdrawn_at"].isna()
        if gone.any():
            log.warning(
                "[%s] %d event(s) withdrawn from the feed: %s",
                NAME,
                int(gone.sum()),
                kept.loc[gone, "event_id"].tolist(),
            )
        kept.loc[gone, "withdrawn_at"] = fetched
    merged = pd.concat([kept, new], ignore_index=True)
    return merged.sort_values("time", ascending=False).reset_index(drop=True)[EVENT_COLS]


def covered_days(fetched: pd.Timestamp, window_days: int = WINDOW_DAYS) -> tuple[str, str] | None:
    """Full UTC days inside [fetched - window, fetched] as an inclusive (first, last) pair."""
    first = (fetched - pd.Timedelta(days=window_days)).ceil("D")
    last = fetched.floor("D") - pd.Timedelta(days=1)
    return (str(first.date()), str(last.date())) if first <= last else None


def merge_intervals(iv: list[list[str]]) -> list[list[str]]:
    out: list[list[dt.date]] = []
    for a, b in sorted((dt.date.fromisoformat(a), dt.date.fromisoformat(b)) for a, b in iv):
        if out and a <= out[-1][1] + dt.timedelta(days=1):
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[str(a), str(b)] for a, b in out]


def daily_series(ev: pd.DataFrame, coverage: list[list[str]]) -> pd.DataFrame:
    ev = ev[ev["withdrawn_at"].isna()]
    day = ev["time"].dt.floor("D")
    days = pd.DatetimeIndex([], tz="UTC")
    for a, b in coverage:
        days = days.union(pd.date_range(a, b, freq="D", tz="UTC"))
    count = day.value_counts().reindex(days, fill_value=0)
    felt = day[ev["felt"].fillna(0) > 0].value_counts().reindex(days, fill_value=0)
    maxmag = ev.groupby(day)["magnitude"].max()
    maxmag = maxmag[maxmag.index.isin(days)]
    mk = lambda sid, s: pd.DataFrame({"series_id": sid, "timestamp": s.index, "value": s.values})
    return pd.concat(
        [
            mk("arso:potresi:event_count", count),
            mk("arso:potresi:felt_count", felt),
            mk("arso:potresi:max_magnitude", maxmag),
        ],
        ignore_index=True,
    )


def read_events() -> pd.DataFrame:
    p = source_dir(NAME) / "files" / "events.csv"
    if not p.exists():
        return pd.DataFrame(columns=EVENT_COLS)
    df = pd.read_csv(p)
    for c in TIME_COLS:
        df[c] = pd.to_datetime(df[c], utc=True, format="ISO8601")
    for c in ["event_id", "n_stations", "felt", "felt_reports", "revision", "orid"]:
        df[c] = df[c].astype("Int64")
    return df[EVENT_COLS]


def read_coverage() -> list[list[str]]:
    p = source_dir(NAME) / "files" / "coverage.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def _meta() -> list[SeriesMeta]:
    def one(var, unit, statistic, text):
        return SeriesMeta(
            f"arso:potresi:{var}",
            domain=DOMAIN,
            variable=var,
            unit=unit,
            period=period("1D"),
            statistic=statistic,
            time_label="period_start",
            time_source="feed",
            extra={"freq": "1D", "description": text, "covariate_type": "past"},
        )

    return [
        one(
            "event_count",
            "events",
            "sum",
            "earthquakes located by ARSO per UTC day; 0 = covered day without "
            "events, missing = day not covered by the archive",
        ),
        one("felt_count", "events", "sum", "ARSO earthquakes marked as felt per UTC day"),
        one("max_magnitude", "ML", "max", "largest ARSO local magnitude per UTC day (days with events only)"),
    ]


def run(product: str, opts: Options) -> list[str]:
    """Fetch the feed, merge it into the archive, rebuild the daily series. Returns the file it writes.
    Not made of chunks: every run rewrites ``daily`` from the whole archive (the feed has no history)."""
    if opts.dry_run:
        return ["daily"]
    window_days = opts.get("window_days", WINDOW_DAYS)
    sess = get_session()
    fetched = pd.Timestamp.now(tz="UTC").floor("s")
    with turn(NAME):
        r = sess.get(URL, timeout=60)
    r.raise_for_status()
    js = r.json()
    stamp = fetched.strftime("%Y%m%dT%H%M%S")
    save_raw(gzip.compress(r.content), NAME, f"feed/{fetched:%Y%m%d}/public_{stamp}.json.gz")

    new = parse_feed(js, fetched)
    old = read_events()
    if not old.empty:
        gap = fetched - old["last_seen"].max()
        if gap > pd.Timedelta(days=window_days):
            log.warning("[%s] last run was %s ago: events from that gap may be missing", NAME, gap)
    ev = merge_events(old, new, fetched)
    save_raw(ev.to_csv(index=False, date_format="%Y-%m-%dT%H:%M:%SZ"), NAME, "events.csv")

    coverage = read_coverage()
    span = covered_days(fetched, window_days)
    if span:
        coverage = merge_intervals(coverage + [list(span)])
    save_raw(json.dumps(coverage), NAME, "coverage.json")

    n_new = len(set(new["event_id"]) - set(old["event_id"]))
    log.info(
        "[%s] feed: %d events (%s → %s), %d new; archive: %d events, coverage %s",
        NAME,
        len(new),
        new["time"].min(),
        new["time"].max(),
        n_new,
        len(ev),
        coverage,
    )
    save_frame(daily_series(ev, coverage), NAME, "daily")
    write_series_meta(NAME, _meta())
    return ["daily"]
