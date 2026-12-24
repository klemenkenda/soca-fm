"""NAP (nap.si) B2B poller: builds our own archive of Slovenian live road data.

The National Access Point publishes only the *current* state of each feed, so the
history exists only if we poll it. A poller (``ingest/poller.py``): each poll fetches
every selected dataset, parses it to the tidy schema and writes a small staging table
under ``raw/nap/_polls/<YYYYMMDD>/``. At the first poll of a new day the previous days
are merged into one table per dataset and day (``<dataset>_<YYYYMMDD>.parquet``),
with duplicates (the same measurement seen in two polls) removed: the latest poll that
saw a measurement wins, so a value the provider corrected is the one kept (PLAN.md O-7,
decided 2026-12-20; day tables written before that kept the first).

  python -m soca_fm.ingest nap              keep polling every 15 minutes
  python -m soca_fm.ingest nap --once       one poll of every dataset

Parsers (DATEX II v3 unless noted):

  quantity    ElaboratedDataPublication / physicalQuantity: road weather, wind,
              motorway travel times, FCD segment travel times. One series per
              station (sourceIdentification or predefined location) and quantity.
  parking     ParkingStatusPublication: vacant spaces / vehicles / occupancy per
              facility (public parking, truck parking).
  ev          Prometej IDACS energy-infrastructure status: per site and nationally,
              the number of charging points in each status, at poll time.
  situations  SituationPublication (events, TISA events, roadworks): number of
              active situation records per record type, nationally, at poll time.
  geojson     Border delays (GeoJSON): numeric feature properties per crossing.
  raw         Kept only as gzip payloads (VMS status, TMP active strategies).

Names of places are not in these feeds, only numbers. They come from the provider's tables (``NAMES``),
asked for once a day, and go to the metadata; numbers and series ids stay as they are.

The travel times of ``fcd`` are of road sections known by number. Their lines and roads are in a table of 781,496
sections (110 MB, unchanged since 2023), fetched by hand and read by ``soca_fm.registry.sections``:

  python -m soca_fm.ingest nap sections     raw/nap/files/sections_<version>.csv.gz

A gzip copy of the payload is also kept for the small feeds (``raw_every`` polls),
so categorical content (road-surface state, event descriptions, VMS texts) can be
re-parsed later. The counters feed keeps running in ``traffic --what nap``.

Credentials: NAP_USERNAME / NAP_PASSWORD plus the dataset permissions in the NAP
profile (granted 2026-12-18 until 2029-12-18). See DATA-CATALOGUE.md §7b.
"""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Iterator
from xml.etree import ElementTree as ET

import pandas as pd

from . import limits
from .xmlsafe import fromstring as xml_fromstring

from . import _nap_checks, timeutil
from .common import get_session, save_raw, write_series_meta
from .contract import Alias, Connector, Options, Product
from .meta import SeriesMeta
from .poller import FeedSpec, Poller
from .traffic_si import NapAuth

NAME = "nap"
DOMAIN = "mobility"
DESCRIPTION = "NAP live road data poller: road weather, wind, travel times, FCD, parking, EV charging, events"
AUTH = "NAP_USERNAME/NAP_PASSWORD + per-dataset permission"
PROVENANCE = dict(
    publisher="NAP, Nacionalna točka dostopa (Slovenian National Access Point for road traffic data); data from "
    "DARS, DRSI and others",
    landing="https://www.nap.si/en",
    endpoints=["https://b2b.nap.si/data/", "https://b2b.nap.si/uc/user/token"],
    licence="terms accepted at NAP B2B registration; no public licence page found",
    licence_short="NAP B2B terms",
    licence_url="https://www.nap.si/en",
    attribution="NAP, Nacionalna točka dostopa, https://www.nap.si (data owners: DARS, DRSI and others)",
    notes="Access granted per dataset on 2026-12-18 until 2029-12-18. Keep a copy of the accepted terms with the "
    "project records. Dataset codes: DATA-CATALOGUE.md section 7b.",
    watch=["NAP B2B registration terms; no public licence"],
    checked="2026-12-19",
)

DATA_URL = "https://b2b.nap.si/data/"
log = logging.getLogger(__name__)

# key → (B2B code, parser, keep raw every N polls (0 = never), domain note)
DATASETS: dict[str, tuple[str, str, int]] = {
    "weather_dars": ("b2b.weather.dars.datexii33", "quantity", 1),
    "weather_drsi1": ("b2b.weather.drsi1.datexii33", "quantity", 1),
    "weather_drsi2": ("b2b.weather.drsi2.datexii33", "quantity", 1),
    "wind": ("b2b.wind.datexii33", "quantity", 1),
    "traveltimes": ("b2b.traveltimes.promet.datexii33", "quantity", 0),
    "fcd": ("b2b.fcd.datexii33.status", "quantity", 0),
    "parking": ("b2b.sipark.datexii33.status", "parking", 1),
    "truckparking": ("b2b.truckparking.datexii3.status", "parking", 1),
    "ev": ("b2b.prometej.energyInfrastructureStatusPublication", "ev", 0),
    "events": ("b2b.events.datexii33", "situations", 1),
    "events_tisa": ("b2b.srti.datexii33", "situations", 1),
    "roadworks": ("b2b.roadworks.datexii33", "situations", 1),
    "borderdelays": ("b2b.borderdelays.geojson", "geojson", 1),
    "vms": ("b2b.dars.vms.datexii3.status", "raw", 4),
    "tmp": ("b2b.dars.tmp.datexii3.operations", "raw", 1),
}
# key -> (B2B code, reader) of the table that has the names of its places. The road weather in DATEX II v3 has
# numbers alone; the same stations in v2.3 have names.
NAMES: dict[str, tuple[str, str]] = {
    "weather_dars": ("b2b.weather.dars", "source"),
    "weather_drsi1": ("b2b.weather.drsi1", "source"),
    "weather_drsi2": ("b2b.weather.drsi2", "source"),
    "wind": ("b2b.wind", "position"),
    "parking": ("b2b.sipark.datexii33.table", "table"),
    "truckparking": ("b2b.truckparking.datexii3.table", "table"),
    "ev": ("b2b.prometej.energyInfrastructureTablePublication", "table"),
}
NAMES_EVERY, NAMES_RETRY = 86_400.0, 3_600.0  # seconds; after a failure sooner
SECTIONS = "b2b.fcd.datexii33.locations"  # the lines and roads of the FCD segments
# FCD segments: keep only the travel time (free-flow time is static, delay is derivable)
KEEP_PARAMS = {"fcd": {"travelTime"}}
UNITS = {
    "duration": "s",
    "speed": "km/h",
    "windSpeed": "km/h",
    "percentage": "%",
    "temperature": "°C",
    "millimetresPerHourIntensity": "mm/h",
    "precipitationIntensity": "mm/h",
    "metres": "m",
    "distance": "m",
    "directionBearing": "deg",
    "depth": "m",
    "numberOfVacantSpaces": "count",
    "numberOfVehicles": "count",
    "occupancy": "%",
}
# DATEX II says km/h, but the feed b2b.wind gives m/s: every value is a tenth of km/h divided by 3.6 (D-153)
UNITS_OF = {("wind", "windSpeed"): "m/s"}
_GENERIC_LEAVES = set(UNITS) | {"value", "dewPointTemperature"}


def _tag(e) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _xml(payload: bytes) -> ET.Element:
    if payload[:2] == b"\x1f\x8b":  # some feeds are served gzip-compressed
        payload = limits.gunzip(payload)
    # sipark declares utf-16 but sends utf-8: drop the declaration
    payload = re.sub(rb"^\s*<\?xml[^>]*\?>", b"", payload, count=1)
    return xml_fromstring(payload)


def _ts(s: str | None, fallback: pd.Timestamp) -> pd.Timestamp:
    if not s:
        return fallback
    t = pd.Timestamp(s)
    if pd.isna(t):
        return fallback
    if t.tzinfo is None:  # FCD and some feeds send local time without offset;
        return timeutil.local_to_utc_near(t, fallback)  # the repeated autumn hour: the pass we are in
    return t.tz_convert("UTC")


def _child(e, *names):
    for c in e.iter():
        if _tag(c) in names:
            return c
    return None


def _num(text: str | None) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- parsers
def parse_quantity(root, key, fetched, meta):
    rows = []
    keep = KEEP_PARAMS.get(key)
    for pq in root.iter():
        if _tag(pq) != "physicalQuantity":
            continue
        src = _child(pq, "sourceIdentification")
        ref = _child(pq, "predefinedLocationReference")
        station = src.text.strip() if src is not None and src.text else ref.get("id") if ref is not None else None
        if station is None:
            loc = _child(pq, "specificLocation")
            station = f"alertc{loc.text.strip()}" if loc is not None and loc.text else None
        bd = _child(pq, "basicData")
        if station is None or bd is None:
            continue
        tv = _child(bd, "timeValue")
        ts = _ts(tv.text.strip() if tv is not None and tv.text else None, fetched)
        dtype = (bd.get("{http://www.w3.org/2001/XMLSchema-instance}type") or "").split(":")[-1]

        def walk(e, path):
            name = _tag(e)
            if name in ("measurementOrCalculationTime", "pertinentLocation", "source"):
                return
            idx = e.get("index")
            here = path + [name + (f"_{idx}" if idx is not None else "")]
            kids = list(e)
            if not kids:
                v = _num(e.text)
                if v is None:
                    return
                parts = here[1:]  # drop 'basicData'
                param = parts[-2] if len(parts) >= 2 and name in _GENERIC_LEAVES else parts[-1]
                if len(parts) >= 3 and "_" in parts[-3]:  # indexed container, e.g. sensor depth
                    param = f"{parts[-3]}.{param}"
                if keep and param not in keep:
                    return
                sid = f"nap:{key}:{station}:{param}"
                rows.append((sid, ts, v))
                if sid not in meta:
                    lat, lon = _child(pq, "latitude"), _child(pq, "longitude")
                    nm = _child(pq, "value") if _child(pq, "sourceName") is not None else None
                    meta[sid] = {
                        "series_id": sid,
                        "domain": DOMAIN,
                        "dataset": key,
                        "station": station,
                        "param": param,
                        "datex_type": dtype,
                        "unit": UNITS_OF.get((key, name)) or UNITS.get(name, name),
                        "lat": _num(lat.text) if lat is not None else None,
                        "lon": _num(lon.text) if lon is not None else None,
                        "name": nm.text.strip() if nm is not None and nm.text else None,
                        "region": "SI",
                        "covariate_type": "past",
                    }
                return
            for c in kids:
                walk(c, here)

        walk(bd, [])
    return rows


def parse_parking(root, key, fetched, meta):
    rows = []
    pub = _child(root, "publicationTime")
    pub_ts = _ts(pub.text.strip() if pub is not None and pub.text else None, fetched)
    for psi in root.iter():
        if _tag(psi) != "parkingStatusInformation":
            continue
        ref = _child(psi, "reference")
        if ref is None:
            continue
        lu = _child(psi, "lastUpdated")
        ts = _ts(lu.text.strip(), pub_ts) if lu is not None and lu.text else pub_ts
        occ = _child(psi, "occupancy")
        for leaf in occ.iter() if occ is not None else []:
            if list(leaf):
                continue
            v = _num(leaf.text)
            if v is None:
                continue
            param = _tag(leaf)
            sid = f"nap:{key}:{ref.get('id')}:{param}"
            rows.append((sid, ts, v))
            meta.setdefault(
                sid,
                {
                    "series_id": sid,
                    "domain": DOMAIN,
                    "dataset": key,
                    "station": ref.get("id"),
                    "param": param,
                    "unit": UNITS.get(param, ""),
                    "region": "SI",
                    "covariate_type": "past",
                },
            )
    return rows


def parse_ev(root, key, fetched, meta):
    national: Counter = Counter()
    rows = []
    for site in root.iter():
        if _tag(site) != "energyInfrastructureSiteStatus":
            continue
        ref = _child(site, "reference")
        sid_site = ref.get("id") if ref is not None else None
        c: Counter = Counter()
        for rp in site.iter():
            if _tag(rp) == "refillPointStatus":
                st = _child(rp, "status")
                c[(st.text or "unknown").strip() if st is not None else "unknown"] += 1
        c["total"] = sum(c.values())
        national.update(c)
        for status, n in c.items():
            rows.append((f"nap:ev:{sid_site}:{status}", fetched, float(n)))
    for status, n in national.items():
        rows.append((f"nap:ev:SI:{status}", fetched, float(n)))
    for sid, _, _ in rows:
        if sid not in meta:
            _, _, site, status = sid.split(":", 3)
            meta[sid] = {
                "series_id": sid,
                "domain": DOMAIN,
                "dataset": key,
                "station": site,
                "param": f"charging_points_{status}",
                "unit": "count",
                "region": "SI",
                "covariate_type": "past",
            }
    return rows


def parse_situations(root, key, fetched, meta):
    xsi = "{http://www.w3.org/2001/XMLSchema-instance}type"
    c: Counter = Counter()
    for rec in root.iter():
        if _tag(rec) == "situationRecord":
            c[(rec.get(xsi) or "unknown").split(":")[-1]] += 1
    c["total"] = sum(c.values())
    rows = [(f"nap:{key}:SI:{t}", fetched, float(n)) for t, n in c.items()]
    for sid, _, _ in rows:
        meta.setdefault(
            sid,
            {
                "series_id": sid,
                "domain": DOMAIN,
                "dataset": key,
                "station": "SI",
                "param": "active_" + sid.rsplit(":", 1)[-1],
                "unit": "count",
                "region": "SI",
                "covariate_type": "past",
            },
        )
    return rows


def parse_geojson(payload, key, fetched, meta):
    js = json.loads(payload)
    rows = []
    for i, f in enumerate(js.get("features", [])):
        props = f.get("properties") or {}
        fid = props.get("id") or props.get("Id") or props.get("name") or props.get("Title") or i
        for k, v in props.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and k.lower() not in ("id",):
                sid = f"nap:{key}:{fid}:{k}"
                rows.append((sid, fetched, float(v)))
                meta.setdefault(
                    sid,
                    {
                        "series_id": sid,
                        "domain": DOMAIN,
                        "dataset": key,
                        "station": str(fid),
                        "param": k,
                        "region": "SI",
                        "covariate_type": "past",
                    },
                )
    rows.append((f"nap:{key}:SI:n_features", fetched, float(len(js.get("features", [])))))
    return rows


# ----------------------------------------------------------------------------- names
def _text(e) -> str | None:
    v = _child(e, "value") if e is not None else None
    return v.text if v is not None else None


def clean_name(name: str | None) -> str | None:
    """A name as people read it: without "CVP - " (road weather station) before it and without underscores.
    None when it says nothing (a station of DRSI is called "Test", a town of a charging site "undefined")."""
    name = re.sub(r"^C?VP\s*-\s*", "", " ".join((name or "").replace("_", " ").split()))
    return None if name.lower() in ("", "test", "undefined") else name


def _spot(lat, lon) -> str | None:
    lat, lon = _num(lat), _num(lon)
    return None if lat is None or lon is None else f"{lat:.4f},{lon:.4f}"


def parse_names(reader: str, root) -> dict[str, str]:
    """{number of the place: its name}; for ``position`` the key is where it stands, as the older wind feed
    has no numbers."""
    out: dict[str, str] = {}
    for e in root.iter():
        tag, key, name = _tag(e), None, None
        if reader == "source" and tag == "source":
            ident = _child(e, "sourceIdentification")
            key = ident.text.split(";")[-1].strip() if ident is not None and ident.text else None  # DRSI2;216
            name = clean_name(_text(_child(e, "sourceName")))
        elif reader == "position" and tag == "measuredValue" and e.get("index"):
            lat, lon, what = _child(e, "latitude"), _child(e, "longitude"), _child(e, "measurementEquipmentTypeUsed")
            if lat is not None and lon is not None and what is not None:  # the kind of instrument, then the place
                key = _spot(lat.text, lon.text)
                said = [v.text for v in what.iter() if _tag(v) == "value"]
                name = clean_name(said[-1]) if len(said) > 1 else None
        elif reader == "table" and tag in ("energyInfrastructureSite", "hierarchyElementGeneral"):
            key = e.get("id")
            name = clean_name(_text(next((c for c in e if _tag(c) == "name"), None)))
            where = next((c for c in e if _tag(c) == "locationReference"), None)  # not the operator's address
            city = clean_name(_text(_child(where, "city"))) if where is not None else None
            if name and city and city.lower() not in name.lower():  # nine sites are called "MOL bencinski servis"
                name = f"{name}, {city}"
        if key and name:
            out.setdefault(key, name)
    return out


# -------------------------------------------------------------------------- sections
_END = b"</predefinedLocationReference>"
_SECTION = re.compile(rb'<predefinedLocationReference\b[^>]*?\bid="([^"]+)"')
_VERSION = re.compile(rb'\bprofileVersion="(\w+)"')
_LINE = re.compile(rb"<posList[^>]*>([^<]+)</posList>")
_ROAD = re.compile(rb"<roadName>.*?<value[^>]*>([^<]+)</value>", re.S)


def unpacked(payload: bytes) -> io.BufferedIOBase:
    """The document as a stream: it is 3 GB, packed twice."""
    f: io.BufferedIOBase = io.BytesIO(payload)
    while f.read(2) == b"\x1f\x8b":
        f.seek(0)
        f = io.BufferedReader(gzip.GzipFile(fileobj=f, mode="rb"), 1 << 20)  # type: ignore[arg-type]
    f.seek(0)
    return f


def parse_sections(f, block: int = 1 << 24) -> Iterator[tuple[str, str, str, str]]:
    """(version, number, road, line as WKT) of every section that has a line. Read piece by piece, as the
    document is far too large for a parser that holds it whole."""
    rest, version = b"", ""
    while data := f.read(block):
        *whole, rest = (rest + data).split(_END)
        for piece in whole:
            if not version and (v := _VERSION.search(piece)):
                version = v[1].decode()
            ident, line, road = _SECTION.search(piece), _LINE.search(piece), _ROAD.search(piece)
            if not ident or not line:
                continue
            xy = [f"{float(c):.6f}" for c in line[1].split()]
            if len(xy) < 4 or len(xy) % 2:
                continue
            points = ", ".join(f"{lon} {lat}" for lat, lon in zip(xy[::2], xy[1::2], strict=True))
            yield version, ident[1].decode(), road[1].decode().strip() if road else "", f"LINESTRING({points})"


def fetch_sections() -> list[str]:
    rows = list(parse_sections(unpacked(Nap()._get(SECTIONS))))
    if len(rows) < 100_000:
        raise RuntimeError(f"{SECTIONS}: only {len(rows)} sections with a line; not kept")
    table = pd.DataFrame([r[1:] for r in rows], columns=["code", "road", "line"]).drop_duplicates("code")
    data = gzip.compress(table.to_csv(index=False).encode(), 6)
    name = f"sections_{rows[0][0] or 'x'}.csv.gz"
    save_raw(data, NAME, name)
    log.info("[%s] %s: %d sections, %.1f MB", NAME, name, len(table), len(data) / 1e6)
    return [name]


PARSERS = {"quantity": parse_quantity, "parking": parse_parking, "ev": parse_ev, "situations": parse_situations}


def parse(key: str, payload: bytes, fetched: pd.Timestamp, meta: dict) -> pd.DataFrame:
    kind = DATASETS[key][1]
    if kind == "raw":
        return pd.DataFrame()
    rows = (
        parse_geojson(payload, key, fetched, meta)
        if kind == "geojson"
        else PARSERS[kind](_xml(payload), key, fetched, meta)
    )
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    df["fetched"] = fetched
    return df


# --------------------------------------------------------------------------- a clock that is marked wrongly
# DRSI's second road weather feed writes Slovenian local time and marks it as UTC ("16:36:07Z" at 15:47 UTC on
# 2026-12-23, below a right publicationTime): one hour too late in winter, two in summer.
LOCAL_AS_UTC = {"weather_drsi2"}
AHEAD = dt.timedelta(minutes=5)  # new times so far after our request cannot be UTC
BACK = dt.timedelta(minutes=30)  # new times so far before the last ones: the clock was set, not the feed late


def right_times(df: pd.DataFrame, fetched: pd.Timestamp, clock: dict) -> pd.DataFrame:
    """The frame of a poll with its times in UTC, for a feed of ``LOCAL_AS_UTC``.

    ``clock`` is what the polls before found, and is kept in the state of the poller:

    * ``known``: the times of the last poll and what they were read as. A time that is still there keeps its
      reading, so a feed or a station that stands still stores nothing a second time, an hour later;
    * ``local``: are new times local? Yes at first and whenever they lie after our request. No, when those of
      most stations step back without lying ahead: the provider has repaired the mark. Anything else, a feed
      that comes late for one, says nothing, and the last decision holds;
    * ``newest``: the typical newest time of the last poll with new ones, as written.

    A repair during an interruption longer than the shift shows no step back and is not seen: then take the
    feed out of ``LOCAL_AS_UTC``."""
    if df.empty:
        return df
    raw, station = df["timestamp"], df["series_id"].str.split(":").str[2]
    key = station + " " + raw.dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    known = clock.get("known", {})
    seen = key.isin(list(known))
    new = ~seen & (raw != fetched)  # a value without a time of its own has ours, which is right
    local = clock.get("local", True)
    if station[new].nunique() * 2 >= station.nunique():  # one station with an odd time decides nothing
        newest = raw[new].groupby(station[new]).max().median()
        before = pd.Timestamp(clock["newest"]) if "newest" in clock else None
        if newest > fetched + AHEAD:
            local = True
        elif before is not None and newest < before - BACK:
            local = False
        if local != clock.get("local", True):
            log.warning("[%s] the times of a feed are now read as %s", NAME, "local time" if local else "UTC")
        clock["newest"] = newest.isoformat()
    clock["local"] = local
    out = raw.copy()
    if local and new.any():
        out[new] = timeutil.local_to_utc_near(raw[new].dt.tz_localize(None), fetched)
    if seen.any():
        out[seen] = pd.to_datetime(key[seen].map(known), utc=True, format="ISO8601")
    clock["known"] = {k: t.isoformat() for k, t, ok in zip(key, out, seen | new, strict=True) if ok}
    return df.assign(timestamp=out)


# --------------------------------------------------------------------------- the poller
EVERY = dt.timedelta(minutes=15)
# datasets whose values carry the time of our request (counts at poll time), not a time of their own
AT_POLL = {"ev", "situations", "geojson"}
_LIMITS = {k: dt.timedelta(minutes=130 if k == "vms" else 50) for k in DATASETS}  # vms: raw kept hourly
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "feeds",
            mode="poll",
            every=EVERY,
            critical=True,
            job="nap",
            args="--loop-minutes 15",
            hosts=("sentinel", "atena"),
            title="NAP road feeds: weather, wind, travel times, parking, charging, events",
            feeds=_LIMITS,
        ),
        Product("sections", mode="import", chunked=False, title="NAP: lines and roads of the FCD sections"),
    ],
    aliases=[Alias("--datasets", to="only"), Alias("--loop-minutes", to="every")],
)


class Nap(Poller):
    source = NAME
    slack = 60.0  # its 15 feeds take most of a minute, and are asked in one round

    def __init__(self, session=None, every: dt.timedelta = EVERY):
        # the latest poll that saw a measurement wins (the default of the base; PLAN.md O-7)
        self.feeds = {
            key: FeedSpec(
                every=every, time="fetch" if kind in AT_POLL else "feed", raw_every=raw_every, parsed=kind != "raw"
            )
            for key, (_code, kind, raw_every) in DATASETS.items()
        }
        self.session, self.auth = session, None
        self.written: dict[str, str | None] = {}  # series described by this process: the name they got
        self.names: dict[str, dict[str, str]] = {}  # feed: {number or position: name}
        self.names_due: dict[str, float] = {}
        self.clocks: dict[str, dict] = {}  # feed: its part of the poller's state, for ``right_times``
        self.zeros: dict[str, dict] = {}  # the same for ``_nap_checks``: stations whose humidity is at 0 %

    def fetch(self, feed: str) -> bytes:
        return self._get(DATASETS[feed][0])

    def _get(self, code: str) -> bytes:
        self.session = self.session or get_session(retries=3)
        self.auth = self.auth or NapAuth(self.session)
        r = self.session.get(DATA_URL + code, headers=self.auth.header(), timeout=180)
        if r.status_code == 401:
            r = self.session.get(DATA_URL + code, headers=self.auth.header(force=True), timeout=180)
        if r.status_code in (401, 403):
            raise RuntimeError(f"{r.status_code}: permission for {code} not granted?")
        r.raise_for_status()
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp):
        meta: dict[str, dict] = {}
        df = parse(feed, payload, fetched_at, meta)
        if feed in LOCAL_AS_UTC:
            df = right_times(df, fetched_at, self.clocks.setdefault(feed, {}))
        if feed in _nap_checks.FEEDS:
            df = _nap_checks.mark(df, self.zeros.setdefault(feed, {}))
        return df, list(meta.values())

    def poll_feed(self, feed: str, state: dict) -> int:
        if feed in LOCAL_AS_UTC:
            self.clocks[feed] = state["feeds"].setdefault(feed, {}).setdefault("clock", {})
        if feed in _nap_checks.FEEDS:
            fstate = state["feeds"].setdefault(feed, {})
            if "zeros" not in fstate:
                fstate["zeros"] = _nap_checks.history(feed, self.now())
            self.zeros[feed] = fstate["zeros"]
        return super().poll_feed(feed, state)

    def extra_provenance(self, feed: str) -> dict:
        return {"nap_code": DATASETS[feed][0]}

    def _names(self, feed: str) -> dict[str, str]:
        """The names of a feed's places. A table that cannot be read costs no poll: the names known stay."""
        if feed in NAMES and time.monotonic() >= self.names_due.get(feed, 0.0):
            code, reader = NAMES[feed]
            wait = NAMES_RETRY
            try:
                found = parse_names(reader, _xml(self._get(code)))
                if found:
                    self.names[feed], wait = found, NAMES_EVERY
                else:
                    log.warning("[%s] %s: no names in %s", NAME, feed, code)
            except Exception as e:
                log.warning("[%s] %s: names not read: %s: %s", NAME, feed, type(e).__name__, e)
            self.names_due[feed] = time.monotonic() + wait
        return self.names.get(feed, {})

    def _meta(self, feed, spec, metas, fstate) -> None:
        """Only series this process has not described yet, or not by this name (a feed has thousands, the same
        at every poll). Without a name none is written, so that one written before stays."""
        names, new, called = self._names(feed), [], {}
        for m in metas or ():
            name = names.get(str(m.get("station"))) or names.get(_spot(m.get("lat"), m.get("lon")) or "")
            name = name or clean_name(m.get("name"))
            sid = m["series_id"]
            if sid in self.written and name in (None, self.written[sid]):
                continue
            m = {k: v for k, v in m.items() if k != "name"} | ({"name": name} if name else {})
            new.append(series_meta(m, spec.time))
            called[sid] = name
        if new:
            write_series_meta(NAME, new)  # a file that would not change is not written again
            self.written.update(called)


def series_meta(m: dict, time_source: str) -> SeriesMeta:
    """A record as the parsers build it -> the fixed fields. ``station`` and ``param`` stay under their old
    names too (readers use them); every other name is kept as it is."""
    m = dict(m)
    station, lat, lon = m.pop("station", None), m.pop("lat", None), m.pop("lon", None)
    fixed = dict(
        series_id=m.pop("series_id"),
        domain=m.pop("domain", DOMAIN),
        station_id=None if station is None else str(station),
        variable=m.pop("param", None),
        unit=m.pop("unit", None) or None,
        time_source=time_source,
        aliases={"station": "station_id", "param": "variable"},
        extra=m,
    )
    try:
        return SeriesMeta(lat=lat, lon=lon, **fixed)
    except (TypeError, ValueError) as e:  # a position the provider got wrong must not fail the poll
        log.warning("[%s] %s: position left out (%s)", NAME, fixed["series_id"], e)
        return SeriesMeta(**fixed)


def run(product: str, opts: Options) -> list[str] | None:
    if product == "sections":
        return ["sections"] if opts.dry_run else fetch_sections()
    keys = opts.items(list(DATASETS))
    bad = sorted(set(keys) - set(DATASETS))
    if bad:
        raise SystemExit(f"unknown datasets: {bad}")
    if opts.dry_run:
        return []
    poller = Nap(every=opts.every or EVERY)
    if not opts.once:
        poller.run(keys)  # for ever
    stats = poller.run(keys, once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError("no NAP dataset could be read")
    return None
