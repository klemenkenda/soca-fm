"""ARSO live feeds → our own continuous archive. Run on a schedule.

Several ARSO feeds only expose a short rolling window and have no machine-
readable archive. Snapshotting them regularly is the only way to get
sub-daily data for the recent period (and going forward):

  aq_latest ones_zrak_urni_podatki_zadnji.xml  the last hour of PM10/PM2.5/NO2/NOx/O3/SO2/CO/benzene,
                                           ~24 stations (7.5 kB)            → every hour
  aq     ones_zrak_urni_podatki_7dni.xml   the same, last 7 days (1.2 MB)   → only to fill hours that
                                           aq_latest missed: at the start, after a skipped hour, after a
                                           failure of aq_latest. Else nothing is asked (D-117)
  aq_daily ones_zrak_dnevni_podatki_zadnji.xml  ARSO's official daily statistics for the
                                           previous day: PM10/PM2.5/SO2 daily means, max hourly
                                           NO2/O3/SO2, max 8-h O3/CO, ~24 stations → daily
  meteo  observationAms_si_latest.xml      ~92 automatic stations, latest obs
                                           → every 10 min, 13 min after the time of the values: the file is made anew
                                           every 10 min and has only the newest, so a gust between two polls is
                                           lost (D-240). arso_meteo archive lags ~1 day
  hydro  hidro_podatki_zadnji.xml          ~193 river/sea gauges, latest value
                                           → every 30 min (what it misses: arso_hydro --mode rivers)
  wells  podzem_vode_amp/podt_30.html      ~70 wells, latest depth to the water and temperature, from the
                                           texts of ARSO's map → every 30 min. The hourly record of every
                                           well comes once a day with arso_hydro --mode wells

Raw XML snapshots are kept under raw/arso_live/files/ and parsed to tidy frames.
  python -m soca_fm.ingest arso_live             keep running: every feed at its own interval
                                                 (EVERY_MIN: aq_latest 1 h, aq_daily 6 h; meteo 10 min; hydro, wells 30 min)
Every request says which version it has (``If-None-Match``): an answer that has not changed is not
downloaded again (304), and nothing is parsed or stored for it.
  python -m soca_fm.ingest arso_live --once      every feed once
A poller (``ingest/poller.py``): each snapshot is staged under raw/arso_live/_polls/<day>/ and at
the first poll of a new UTC day the previous day is merged into <feed>_<YYYYMMDD>.parquet with
repeated values (overlapping windows) removed; the latest snapshot of a value wins. Every request
waits its turn at the ARSO gate (``_arso_net``).
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import logging
import re
from pathlib import Path

import pandas as pd

from .xmlsafe import fromstring as xml_fromstring

from . import timeutil
from ._arso_net import arso_session, turn
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta
from .poller import FeedSpec, Poller
from .textutil import to_number

NAME = "arso_live"
DOMAIN = "aq"
DESCRIPTION = "Snapshot ARSO rolling feeds (latest hourly AQ, latest meteo obs, latest hydro) into an archive"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)",
    landing="https://meteo.arso.gov.si/met/sl/weather/observ/surface/",
    endpoints=[
        "https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_zadnji.xml",
        "https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_7dni.xml",
        "https://www.arso.gov.si/xml/zrak/ones_zrak_dnevni_podatki_zadnji.xml",
        "https://meteo.arso.gov.si/uploads/probase/www/observ/surface/text/sl/observationAms_si_latest.xml",
        "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml",
    ],
    docs="https://www.arso.gov.si/zrak/kakovost%20zraka/podatki/",
    licence="CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', "
    "no restrictions, cite the source); the ARSO pages themselves state no licence",
    licence_url="https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah",
    attribution="Vir: ARSO",
    notes="Rolling feeds (latest value, 7-day AQ window): the archive exists only through our own polling, so the "
    "provenance records are the only evidence of when each value was seen.",
    checked="2026-12-19",
)

FEEDS = {  # in the order of a round: aq_latest before aq, which fills what it missed
    "aq_latest": "https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_zadnji.xml",
    "aq": "https://www.arso.gov.si/xml/zrak/ones_zrak_urni_podatki_7dni.xml",
    "aq_daily": "https://www.arso.gov.si/xml/zrak/ones_zrak_dnevni_podatki_zadnji.xml",
    "meteo": "https://meteo.arso.gov.si/uploads/probase/www/observ/surface/text/sl/observationAms_si_latest.xml",
    "hydro": "https://www.arso.gov.si/xml/vode/hidro_podatki_zadnji.xml",
    # the map of the wells: the newest reading of each is in the text of its point (D-118)
    "wells": "https://www.arso.gov.si/vode/podatki/podzem_vode_amp/podt_30.html",
}
AQ_VARS = ["pm10", "pm2.5", "no2", "nox", "o3", "so2", "co", "benzen"]
AQ_DAILY_VARS = [
    "pm10_dnevna",
    "pm2.5_dnevna",
    "so2_dnevna",
    "no2_max_urna",
    "o3_max_urna",
    "so2_max_urna",
    "o3_max_8urna",
    "co_max_8urna",
]
DAILY_STAT = {"dnevna": "mean", "max_urna": "max1h", "max_8urna": "max8h"}
# aq is looked at every hour too, but asked for only when aq_latest missed an hour (``Live.fetch``)
EVERY_MIN = {"aq_latest": 60, "aq": 60, "aq_daily": 360, "meteo": 10, "hydro": 30, "wells": 30}
# The file of the weather says of itself "suggested_pickup: 5 minutes after valid", but it fills slowly, and a station that
# is not in it yet is lost: the next file has the next values. Of 662 files that we kept, those fetched 7 to 10 minutes
# after the time of the values often lacked stations, those after 12 to 16 minutes never; from 17 on the next one begins.
# So 13 minutes after: at the minutes that end in 3.
AT_MIN = {"meteo": 3}
HOUR = pd.Timedelta(hours=1)
# rr_val is the rain of the station's own interval, 10 or 30 min: a poll that is missed misses its rain.
# tp_12h_acc runs on from 06 or 18 UTC, so differences of it miss nothing between two polls.
METEO_VARS = [
    "t",
    "rh",
    "p",
    "msl",
    "dd_val",
    "ff_val",
    "ffavg_val",
    "ffmax_val",
    "rr_val",
    "tp_12h_acc",
    "gSunRadavg",
    "difSunRadavg",
    "snow",
    "vis_val",
    "tw",
]
HYDRO_VARS = {
    "vodostaj": "water_level_cm",
    "pretok": "discharge_m3s",
    "temp_vode": "water_temp_c",
    # sea buoy 9400 (OB Piran, NIB): wave direction is only published in this feed
    "znacilna_visina_valov": "wave_height_m",
    "smer_valovanja": "wave_dir_deg",
}
log = logging.getLogger(__name__)


def _num(x):
    try:
        return float(str(x).replace(",", ".").replace("<", "").strip())
    except (TypeError, ValueError):
        return None


def _cet(s: str):
    """ARSO local timestamp in CET (UTC+1, no DST) → UTC."""
    ts = pd.to_datetime(s, errors="coerce", dayfirst=("." in s))
    return None if pd.isna(ts) else timeutil.cet_to_utc(ts)  # D-004


def parse_aq(root):
    rows, meta = [], {}
    for p in root.iter("postaja"):
        sifra = p.get("sifra")
        ts = _cet(p.findtext("datum_do") or "")  # end of the averaging hour
        if ts is None:
            continue
        for v in AQ_VARS:
            val = _num(p.findtext(v))
            if val is not None:
                sid = f"arso:aq:{sifra}:{v.replace('.', '')}:1h"
                rows.append((sid, ts, val))
                meta[sid] = SeriesMeta(
                    sid,
                    domain="aq",
                    station_id=sifra,
                    station_name=p.findtext("merilno_mesto"),
                    lat=to_number(p.get("wgs84_sirina")),
                    lon=to_number(p.get("wgs84_dolzina")),
                    variable=v,
                    unit="mg/m3" if v == "co" else "µg/m3",
                    period="1 hour",
                    statistic="mean",
                    time_label="period_end",
                    aliases={"pollutant": "variable"},
                    extra={"freq": "1h"},
                )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


def parse_aq_daily(root):
    """Previous day's official statistics; timestamp = the (CET) day at 00:00 UTC."""
    rows, meta = [], {}
    for p in root.iter("postaja"):
        sifra = p.get("sifra")
        day = pd.to_datetime(p.findtext("datum") or "", errors="coerce")
        if pd.isna(day):
            continue
        ts = timeutil.local_day_label(day)
        for v in AQ_DAILY_VARS:
            val = _num(p.findtext(v))
            if val is None:
                continue
            pol, stat = v.split("_", 1)
            stat = DAILY_STAT[stat]
            sid = f"arso:aq:{sifra}:{pol.replace('.', '')}:1d_{stat}"
            rows.append((sid, ts, val))
            meta[sid] = SeriesMeta(
                sid,
                domain="aq",
                station_id=sifra,
                station_name=p.findtext("merilno_mesto"),
                lat=to_number(p.get("wgs84_sirina")),
                lon=to_number(p.get("wgs84_dolzina")),
                variable=pol,
                unit="mg/m3" if pol == "co" else "µg/m3",
                period="1 day",
                statistic=stat,
                time_label="local_day",
                aliases={"pollutant": "variable"},
                extra={"freq": "1d", "day": "calendar day (CET)"},
            )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


def parse_meteo(root):
    rows, meta = [], {}
    for m in root.iter("metData"):
        sid0 = (m.findtext("domain_meteosiId") or m.findtext("domain_shortTitle") or "").strip("_ ")
        ts = pd.to_datetime(
            (m.findtext("valid_UTC") or "").replace(" UTC", ""), format="%d.%m.%Y %H:%M", errors="coerce"
        )
        if pd.isna(ts) or not sid0:
            continue
        ts = timeutil.as_utc(ts)
        for v in METEO_VARS:
            val = _num(m.findtext(v))
            if val is not None:
                sid = f"arso:obs:{sid0}:{v}"
                rows.append((sid, ts, val))
                meta[sid] = SeriesMeta(
                    sid,
                    domain="meteo",
                    station_id=sid0,
                    station_name=m.findtext("domain_longTitle"),
                    lat=to_number(m.findtext("domain_lat")),
                    lon=to_number(m.findtext("domain_lon")),
                    variable=v,
                    extra={"elevation": m.findtext("domain_altitude")},
                )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


def parse_hydro(root):
    rows, meta = [], {}
    for p in root.iter("postaja"):
        sifra = p.get("sifra")
        ts = _cet(p.findtext("datum_cet") or "")
        if ts is None:
            continue
        # three high-water thresholds, published for the station's leading quantity only
        high = {
            var: [_num(p.findtext(f"{n}_vv_{tag}")) for n in ("prvi", "drugi", "tretji")]
            for tag, var in (("vodostaj", "water_level_cm"), ("pretok", "discharge_m3s"))
        }
        for tag, var in HYDRO_VARS.items():
            val = _num(p.findtext(tag))
            if val is not None:
                sid = f"arso:hydro:surface:{sifra}:{var}:live"
                rows.append((sid, ts, val))
                extra = {"water_body": p.findtext("reka")}
                if None not in high.get(var, [None]):
                    extra["high_water"] = high[var]
                meta[sid] = SeriesMeta(
                    sid,
                    domain="hydro",
                    station_id=sifra,
                    station_name=p.findtext("merilno_mesto"),
                    lat=to_number(p.get("wgs84_sirina")),
                    lon=to_number(p.get("wgs84_dolzina")),
                    variable=var,
                    extra=extra,
                )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


def well_codes() -> dict[str, dict]:
    """{name on ARSO's map: the well}. The map names the wells, but not by the code of the archive."""
    with (Path(__file__).parent / "assets" / "arso_wells.csv").open(encoding="utf-8", newline="") as f:
        return {" ".join(r["name"].split()): r for r in csv.DictReader(f)}


def parse_wells(page: str):
    """The map of the wells -> the depth to the water (stored negative, in cm from the surface, like the
    hourly pages of ``arso_hydro``) and its temperature. About half of the wells report every half hour,
    the others once a day. Springs are left out: the feed of the rivers has them."""
    rows, meta, codes = [], {}, well_codes()
    points = re.findall(r'<area[^>]*\balt="([^"]*)"', page)
    if not points:
        raise ValueError("the map of the wells has no points")
    for text in map(html.unescape, points):
        name = " ".join(text.split("\n")[0].split())
        when = re.search(r"(\d{1,2}\.\d{1,2}\.\d{4}) ob (\d{1,2}:\d{2})", text)
        if not when or "izvirih" in text:  # "Trenutno ni podatkov", a spring
            continue
        if name not in codes:
            log.warning("[%s] a well on ARSO's map is not in assets/arso_wells.csv: %s", NAME, name)
            continue
        w = codes[name]
        ts = timeutil.cet_to_utc(pd.to_datetime(f"{when[1]} {when[2]}", format="%d.%m.%Y %H:%M"))
        for var, unit, sign, pattern in (
            ("gw_level_rel_surface_cm", "cm", -1, r"Globina do podzemne vode\s+(-?[\d.,]+)\s*cm"),
            ("water_temp_c", "°C", 1, r"Temperatura podzemne vode\s+(-?[\d.,]+)\s*st"),
        ):
            m = re.search(pattern, text)
            val = _num(m[1]) if m else None
            if val is None:
                continue
            sid = f"arso:hydro:ground:{w['sifra']}:{var}:live"
            rows.append((sid, ts, sign * val))
            meta[sid] = SeriesMeta(
                sid,
                domain="hydro",
                station_id=w["sifra"],
                station_name=w["station_name"],
                lat=to_number(w["lat"]),
                lon=to_number(w["lon"]),
                variable=var,
                unit=unit,
                extra={"water_body": w["water_body"], "kind": "ground"},
            )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(meta.values())


PARSERS = {
    "aq_latest": parse_aq,
    "aq": parse_aq,
    "aq_daily": parse_aq_daily,
    "meteo": parse_meteo,
    "hydro": parse_hydro,
}


SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    lane="arso",
    # waits its turn behind ARSO backfills: wide limits per feed
    products=[
        Product(
            "feeds",
            mode="poll",
            every=dt.timedelta(minutes=30),
            critical=True,
            job="arso_live",
            args="--loop",
            title="ARSO air quality, weather, rivers and groundwater",
            hosts=("sentinel", "standby"),
            # aq is not watched: it is silent while aq_latest has every hour (D-117)
            feeds={
                "aq_latest": dt.timedelta(minutes=180),
                "aq_daily": dt.timedelta(minutes=600),
                "meteo": dt.timedelta(minutes=150),
                "hydro": dt.timedelta(minutes=150),
                "wells": dt.timedelta(minutes=150),
            },
        )
    ],
    aliases=[Alias("--feeds", to="only"), Alias("--loop", to="none", takes_value=False)],
)


class Live(Poller):
    source = NAME
    feeds = {  # latest wins
        f: FeedSpec(
            every=dt.timedelta(minutes=m), raw_every=1, at=dt.timedelta(minutes=AT_MIN[f]) if f in AT_MIN else None
        )
        for f, m in EVERY_MIN.items()
    }
    stamp = "%Y%m%dT%H%M"  # the names the staged snapshots always had: <feed>_<day>T<HHMM>
    log_feeds = True  # the dashboard reads the times of the feeds from these lines

    def __init__(self, session=None):
        self.session = session
        self.versions: dict[str, str] = {}  # {feed: the ETag of its last answer}
        self.fill = True  # aq is asked for once at the start: what was missed before it
        self.hour: pd.Timestamp | None = None  # the newest hour aq_latest brought
        self.same = False  # the last answer was "unchanged"

    def poll_feed(self, feed: str, state: dict) -> int:
        """An unchanged answer means that we have all there is: atena must not step in for it (D-116)."""
        self.same = False
        n = super().poll_feed(feed, state)
        if self.same:
            state["feeds"][feed]["got"] = state["feeds"][feed]["last"]
        return n

    def fetch(self, feed: str) -> bytes | None:
        """The answer, or None when there is nothing new: unchanged (304), or aq with no hour to fill."""
        if feed == "aq" and not self.fill:
            return None
        self.session = self.session or arso_session()
        ask = {"If-None-Match": self.versions[feed]} if feed in self.versions else {}
        try:
            with turn(NAME):  # every request to ARSO waits its turn
                r = self.session.get(FEEDS[feed], timeout=120, headers=ask)
            if r.status_code == 304:
                self.same = True
                return None
            r.raise_for_status()
        except Exception:
            if feed == "aq_latest":
                self.fill = True  # the hour it would have brought: from the 7 days
            raise
        if r.headers.get("ETag"):
            self.versions[feed] = r.headers["ETag"]
        if feed == "aq":
            self.fill = False
        elif feed == "aq_latest":
            self._note_hour(r.content)
        return r.content

    def _note_hour(self, payload: bytes) -> None:
        """An hour skipped between two answers of aq_latest is to be filled from aq."""
        ends = [_cet(p.findtext("datum_do") or "") for p in xml_fromstring(payload).iter("postaja")]
        newest = max((t for t in ends if t is not None), default=None)
        if newest is None:
            return
        if self.hour is not None and newest - self.hour > HOUR:
            self.fill = True
        self.hour = max(newest, self.hour) if self.hour is not None else newest

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp):
        if feed == "wells":
            return parse_wells(payload.decode("utf-8", errors="replace"))
        return PARSERS[feed](xml_fromstring(payload))

    def raw_name(self, feed: str, fetched_at: pd.Timestamp) -> str:
        return f"{feed}/{fetched_at:%Y%m%d}/{feed}_{fetched_at.strftime(self.stamp)}.{'html' if feed == 'wells' else 'xml'}.gz"


def run(product: str, opts: Options) -> list[str] | None:
    feeds = opts.items(list(FEEDS))
    bad = [f for f in feeds if f not in FEEDS]
    if bad:
        raise SystemExit(f"arso_live: unknown feed {bad[0]!r} (known: {', '.join(FEEDS)})")
    if opts.dry_run:
        return []
    poller = Live()
    if not opts.once:
        poller.run(feeds)  # for ever
    stats = poller.run(feeds, once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError(f"no feed could be read: {', '.join(stats)}")
    return None
