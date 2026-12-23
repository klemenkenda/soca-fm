"""NASA FIRMS: hot spots that satellites see in Slovenia, now and since 2012.

  live      https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_Europe_24h.csv
            and the same of NOAA-21 (J2); ``_7d`` after a break. The file is renewed about every hour, with passes
            two to three hours old (seen on 23 December 2026)
  history   https://firms.modaps.eosdis.nasa.gov/data/country/viirs-snpp/<year>/viirs-snpp_<year>_Slovenia.csv
            Suomi NPP since 2012, viirs-jpss1 = NOAA-20 since April 2018; a year comes out after its end.
            Suomi NPP ended on 2 November 2026; NOAA-21 has no files by country

No key and no login. The instrument is VIIRS, bands of 375 m: a row is a pixel that is much hotter than what
surrounds it, at the moment the satellite passed, a few times a day. It is NOT a fire report: factories and the
sun on large roofs give the same signal, and clouds hide what burns below.

Kept in ``files/``: the yearly files as they come, ``live.csv`` with the live rows inside Slovenia, and
``hotspots.csv`` made of both, which the events are read from (``events/hotspots.py``). Where a satellite has a
yearly file, that one counts: it is checked anew by NASA. No series.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging

import pandas as pd

from . import updates
from .chunks import SAVED, Chunk, run_chunks
from .common import RateLimiter, get_session, save_raw, source_dir
from .contract import Connector, Options, Product
from .geo import _in_ring, country_outline

NAME = "firms"
DOMAIN = "satellite"
DESCRIPTION = "NASA FIRMS: hot spots seen by satellites (VIIRS, 375 m) in Slovenia, live and since 2012, as events"
AUTH = None
SITE = "https://firms.modaps.eosdis.nasa.gov"
PROVENANCE = dict(
    publisher="NASA, Fire Information for Resource Management System (FIRMS), part of LANCE/EOSDIS",
    landing=SITE + "/",
    endpoints=[SITE + "/data/active_fire", SITE + "/data/country"],
    licence="NASA open data (CC0 for data of NASA-led missions unless marked otherwise); FIRMS asks for a credit "
    "and a link to its disclaimer",
    licence_short="NASA open data",
    licence_url="https://www.earthdata.nasa.gov/engage/open-data-services-software-policies/data-use-guidance",
    attribution="We acknowledge the use of data from NASA's Fire Information for Resource Management System (FIRMS), "
    "https://firms.modaps.eosdis.nasa.gov, part of NASA's Earth Observing System Data and Information System (EOSDIS)",
    credit="NASA FIRMS",
    notes="NASA's policy pages do not answer programs (HTTP 403), so the terms were read from search results. The data "
    "are given as they are, and NASA advises against tactical or local decisions on them alone.",
    checked="2026-12-23",
)
LIVE = {"J1": "noaa-20-viirs-c2", "J2": "noaa-21-viirs-c2"}
HISTORY = {"viirs-snpp": ("N", 2012), "viirs-jpss1": ("N20", 2018)}  # folder -> (satellite in the files, first year)
COLUMNS = ["time", "satellite", "latitude", "longitude", "frp", "confidence", "daynight", "bright_ti4", "version"]
BREAK = pd.Timedelta(hours=18)  # after a longer one the file of 24 hours could leave a hole
PASS = pd.Timedelta(minutes=15)  # a satellite crosses Europe in less
STILL = pd.Timedelta(hours=24)  # a live file not renewed for this long is an error
CONFIDENCE = {"l": "low", "n": "nominal", "h": "high"}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "live",
            mode="periodic",
            every=dt.timedelta(minutes=30),
            job="firms",
            title="Hot spots seen by satellites (NASA)",
            args="live",
            timeout=dt.timedelta(minutes=10),
            late=dt.timedelta(hours=6),
            chunked=False,
        ),
        Product(
            "history",
            mode="periodic",
            every=dt.timedelta(days=7),
            job="firms_history",
            title="Hot spots: NASA's yearly files",
            args="history",
            timeout=dt.timedelta(minutes=60),
        ),
    ],
    default=("live",),
)


def read(text: str) -> pd.DataFrame:
    """Rows of a FIRMS file, live or yearly, in one form. The time is UTC, to the minute, of the satellite's pass."""
    d = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    lacks = {"latitude", "longitude", "acq_date", "acq_time", "satellite", "frp", "confidence"} - set(d.columns)
    if lacks:
        raise ValueError(f"not a file of hot spots: no column {', '.join(sorted(lacks))}")
    d["time"] = pd.to_datetime(d["acq_date"] + d["acq_time"].str.zfill(4), format="%Y-%m-%d%H%M", utc=True)
    d["confidence"] = d["confidence"].replace(CONFIDENCE)
    for c in ("latitude", "longitude", "frp", "bright_ti4"):
        d[c] = pd.to_numeric(d[c])
    return d[COLUMNS]


def _folder():
    return source_dir(NAME) / "files"


def _table(name: str) -> pd.DataFrame:
    path = _folder() / name
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    d = pd.read_csv(path, dtype={"satellite": str, "version": str})
    d["time"] = pd.to_datetime(d["time"], utc=True, format="ISO8601")
    return d


def _text(d: pd.DataFrame) -> str:
    time = pd.to_datetime(d["time"], utc=True).dt.strftime("%Y-%m-%dT%H:%MZ")
    return d.assign(time=time).to_csv(index=False)


def in_slovenia(lon: float, lat: float) -> bool:
    """By Eurostat's outline 1:3 million: up to 2 km off the border. The yearly files are cut by NASA."""
    border = country_outline()
    polygons = border["coordinates"] if border["type"] == "MultiPolygon" else [border["coordinates"]]
    return any(_in_ring(lon, lat, p[0]) and not any(_in_ring(lon, lat, h) for h in p[1:]) for p in polygons)


def slovenian(d: pd.DataFrame) -> pd.DataFrame:
    near = d[d["longitude"].between(13.3, 16.7) & d["latitude"].between(45.4, 46.9)]
    return near[[in_slovenia(x, y) for x, y in zip(near["longitude"], near["latitude"], strict=True)]]


def merge(held: pd.DataFrame, new: pd.DataFrame, satellite: str, since: pd.Timestamp) -> pd.DataFrame:
    """What the file says of its span replaces what was held of it: NASA corrects the first version of a pass
    within hours. ``since``: the oldest pass in the file. It may hold that one in part, so what was held of it stays."""
    keep = held[(held["satellite"] != satellite) | (held["time"] <= since + PASS)]
    parts = [d for d in (keep, new) if len(d)]
    if not parts:
        return held.iloc[:0]
    out = pd.concat(parts, ignore_index=True)
    out = out.drop_duplicates(["satellite", "time", "latitude", "longitude"], keep="last")
    return out.sort_values(["time", "satellite", "latitude", "longitude"]).reset_index(drop=True)


def build() -> bool:
    """``hotspots.csv`` from the yearly files and the live rows; False when it is as before."""
    parts, have = [], set()
    for folder, (satellite, _) in HISTORY.items():
        for path in sorted(_folder().glob(f"{folder}_*_Slovenia.csv")):
            parts.append(read(path.read_text("utf-8")))
            have.add((satellite, int(path.stem.split("_")[1])))
    live = _table("live.csv")
    if len(live):
        later = [k not in have for k in zip(live["satellite"], live["time"].dt.year, strict=True)]
        parts.append(live[later])
    parts = [d for d in parts if len(d)]
    if not parts:
        return False
    out = pd.concat(parts, ignore_index=True).drop_duplicates(["satellite", "time", "latitude", "longitude"])
    text = _text(out.sort_values(["time", "satellite", "latitude", "longitude"]))
    path = _folder() / "hotspots.csv"
    if path.exists() and path.read_bytes() == text.encode("utf-8"):
        return False
    save_raw(text, NAME, "hotspots.csv")
    return True


def run_live(sess, now: pd.Timestamp) -> list[str]:
    """Both live files, each only if it changed since the last look."""
    path = source_dir(NAME) / "_asked" / "live.json"
    try:
        state = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        state = {}
    held, changed, wrong = _table("live.csv"), False, []
    for code, folder in LIVE.items():
        last = state.get(code, {})
        gap = not last or now - pd.Timestamp(last["at"]) > BREAK
        url = f"{SITE}/data/active_fire/{folder}/csv/{code}_VIIRS_C2_Europe_{'7d' if gap else '24h'}.csv"
        headers = {"If-None-Match": last["etag"]} if last.get("etag") and last.get("url") == url else {}
        try:
            r = sess.get(url, headers=headers, timeout=60)
            if r.status_code != 304:
                r.raise_for_status()
                written = pd.Timestamp(r.headers["Last-Modified"]).tz_convert("UTC")
                if now - written > STILL:
                    raise ValueError(f"the file stands still since {written:%Y-%m-%d %H:%M} UTC")
                d = read(r.content.decode("utf-8"))
                if len(d):
                    satellite, since = d["satellite"].iloc[0], d["time"].min()
                    new = merge(held, slovenian(d), satellite, since)
                    changed |= _text(new) != _text(held)
                    held = new
                last = {"url": url, "etag": r.headers.get("ETag"), "written": written.isoformat()}
            elif now - pd.Timestamp(last["written"]) > STILL:
                raise ValueError(f"the file stands still since {last['written']}")
            state[code] = {**last, "at": now.isoformat()}
        except Exception as e:  # one satellite must not stop the other; the run fails at the end
            log.error("[%s] %s: %s", NAME, code, e)
            wrong.append(code)
    names = []
    if changed:
        save_raw(_text(held), NAME, "live.csv")
        names = ["live"]
    build()
    updates._save_state(path, state)
    if wrong:
        raise RuntimeError(f"[{NAME}] no live hot spots of {', '.join(wrong)}")
    return names


def plan(product: str, opts: Options) -> list[Chunk]:
    """The yearly files of the years that are over. One that is not out yet is asked for again every week, and
    each is fetched once more a year after its end, when NASA has put the checked data in place."""
    if product == "live":
        return []
    last = min((opts.end or opts.today).year, opts.today.year - 1)
    return [
        Chunk(
            f"{folder}_{y}",
            dt.date(y, 1, 1),
            dt.date(y, 12, 31),
            item=(folder, y),
            path=f"files/{folder}_{y}_Slovenia.csv",
            settle=dt.timedelta(days=365),
        )
        for folder, (_, first) in HISTORY.items()
        for y in range(max(first, opts.start.year if opts.start else first), last + 1)
    ]


def run(product: str, opts: Options) -> list[str]:
    if product == "live":
        return [] if opts.dry_run else run_live(get_session(), pd.Timestamp.now(tz="UTC"))
    sess, lim = get_session(), RateLimiter(2.0)

    def fetch_one(c: Chunk):
        folder, y = c.item
        with lim:
            r = sess.get(f"{SITE}/data/country/{folder}/{y}/{folder}_{y}_Slovenia.csv", timeout=120)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        text = r.content.decode("utf-8")
        read(text)  # an answer that is no such file must not be kept
        save_raw(text, NAME, f"{folder}_{y}_Slovenia.csv")
        return SAVED

    names = run_chunks(NAME, plan(product, opts), fetch_one, opts, recheck_empty_after=dt.timedelta(days=6))
    if not opts.dry_run:
        build()
    return names
