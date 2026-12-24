"""EEA Air Quality Download Service — all Slovenian sampling points. No auth.

  POST https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls
       {"countries":["SI"], "cities":[], "pollutants":[<URIs>], "dataset":1|2|3,
        "dateTimeStart":..., "dateTimeEnd":..., "aggregationType":"hour"|"day"|null,
        "source":"Api"}  -> text/csv list of parquet URLs (one per sampling point × pollutant)

  dataset 1 = E2a      up-to-date, unverified (current year)
          2 = E1a      verified (2013 → last reported year)
          3 = Airbase  historical (2002–2012)

ARSO's own hourly archive is not machine-readable, so this is THE historical AQ
source (it is ARSO's officially reported data). Each parquet file holds the full
record for one sampling point/pollutant; the date filter only selects files.
Columns: Samplingpoint, Pollutant, Start, End, Value, Unit, AggType, Validity,
Verification, ResultTime, DataCapture, FkObservationLog.
Validity (1 valid, 2/3 valid with notes, 4 valid ozone by the reference of 2019, -1 invalid,
-99 maintenance) and
Verification are kept as quality_flag "validity/verification" — never dropped.

Start and End are in UTC+1 without saying so. Start is stored as if it were UTC, so the
timestamp of an hourly value is the END of its hour in UTC, and the hourly series say
``period_end`` (D-140). 2001-2004 are probably one hour later still. Daily values are
stamped 00:00 of their date.

The job ``eea_aq_recent`` (product ``e2a``, weekly, D-188) asks for the list of files and for each file only
whether it changed (ETag, or the time of our copy). When a file no longer begins where ours did (a new year), the
older values stay in ``E2a_<file>_to_<year>``. E2a gives nothing for days that the verified E1a has.

Requires pyarrow to convert to tidy form (raw parquet is always stored).
Station coordinates (--stations-only refreshes them without downloading data):
  1. EEA PanEuropean_metadata.csv (complete, but often 403/503), else
  2. TOAR-II station register (FZ Jülich, EEA-derived; ~30 of the SI EoI codes):
     https://toar-data.fz-juelich.de/api/v2/stationmeta/?country=SI&limit=None
License: CC BY 4.0 (EEA).
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
from email.utils import format_datetime

import pandas as pd

from . import recent
from .chunks import SAVED, SKIPPED, Chunk, run_chunks
from .common import (
    HAS_PARQUET,
    RateLimiter,
    get_session,
    out_path,
    save_frame,
    save_raw,
    source_dir,
    write_series_meta,
)
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta, period

NAME = "eea_aq"
DOMAIN = "aq"
DESCRIPTION = (
    "EEA air quality (ARSO-reported) for all SI sampling points: PM10, PM2.5, NO2, O3, SO2, CO, benzene (2002→)"
)
AUTH = None
PROVENANCE = dict(
    publisher="European Environment Agency (EEA); Slovenian data reported by ARSO under the Ambient Air Quality "
    "Directives",
    landing="https://eeadmz1-downloads-webapp.azurewebsites.net/",
    endpoints=[
        "https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls",
        "https://discomap.eea.europa.eu/map/fme/metadata/PanEuropean_metadata.csv",
        "https://toar-data.fz-juelich.de/api/v2/stationmeta/",
    ],
    licence="CC BY 4.0 (EEA); station coordinates from TOAR-II also CC BY 4.0",
    licence_url="https://www.eea.europa.eu/en/legal-notice",
    attribution="European Environment Agency, Air Quality Download Service (data reported by ARSO). "
    "Station coordinates where EEA has none: TOAR-II database, https://toar-data.fz-juelich.de "
    "(terms: https://toar-data.fz-juelich.de/footer/terms-of-use.html)",
    checked="2026-12-19",
)

API = "https://eeadmz1-downloads-api-appservice.azurewebsites.net"
POLLUTANTS = {"PM10": 5, "PM2.5": 6001, "NO2": 8, "O3": 7, "SO2": 1, "CO": 10, "NOX": 9, "C6H6": 20}
DATASETS = {1: "E2a", 2: "E1a", 3: "Airbase"}
META_URL = "https://discomap.eea.europa.eu/map/fme/metadata/PanEuropean_metadata.csv"
TOAR_URL = "https://toar-data.fz-juelich.de/api/v2/stationmeta/"
log = logging.getLogger(__name__)

PRODUCT_DATASET = {"airbase": 3, "e1a": 2, "e2a": 1}
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product("airbase", mode="backfill", plan_needs_network=True),  # dataset 3, 2002-2012: static
        Product("e1a", mode="backfill", plan_needs_network=True),  # dataset 2, 2013 -> last reported year: static
        Product(
            "e2a",
            mode="periodic",
            every=dt.timedelta(days=7),  # dataset 1, current year: grows daily
            job="eea_aq_recent",
            args="e2a",
            title="EEA air quality: the current year, files that changed",
            at="Thu 03:10",
            timeout=dt.timedelta(hours=2),
            late=dt.timedelta(days=9),
            plan_needs_network=True,
        ),
        Product("stations", mode="import", chunked=False),  # refresh station coordinates only
    ],
    default=("airbase", "e1a", "e2a"),
    options=[
        Opt("--pollutants", default=",".join(POLLUTANTS)),
        Opt("--agg", choices=("hour", "day"), help="restrict to hourly or daily series (default: all)"),
    ],
    aliases=[
        Alias("--datasets", to="product", map={"1": "e2a", "2": "e1a", "3": "airbase"}),  # 1=E2a, 2=E1a, 3=Airbase
        Alias("--stations-only", to="product", value="stations", takes_value=False),
    ],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--datasets 1,2,3", queue="noauth:eea_aq"),
    ],
)
REFRESH_OPEN = dt.timedelta(0)  # E2a files grow daily: asked at every run whether they changed
QUIET = {"E2a": 13}  # days without a newer value before the job reports it: two runs that brought nothing


def years(dataset: int, today: dt.date) -> range:
    """Years to scan per dataset (the service returns nothing for long windows)."""
    return {3: range(1990, 2013), 2: range(2013, today.year + 1), 1: range(today.year - 1, today.year + 1)}[dataset]


def parquet_urls(sess, dataset: int, pollutants: list[str], agg: str, year: int) -> list[str]:
    body = {
        "countries": ["SI"],
        "cities": [],
        "pollutants": [f"http://dd.eionet.europa.eu/vocabulary/aq/pollutant/{POLLUTANTS[p]}" for p in pollutants],
        "dataset": dataset,
        "dateTimeStart": f"{year}-01-01T00:00:00Z",
        "dateTimeEnd": f"{year}-12-31T23:59:59Z",
        "aggregationType": agg,
        "source": "Api",
    }
    r = sess.post(f"{API}/ParquetFile/urls", json=body, timeout=300)
    r.raise_for_status()
    return [l.strip() for l in r.content.decode("utf-8-sig").splitlines() if l.strip().startswith("http")]


def to_tidy(path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    pol = {v: k for k, v in POLLUTANTS.items()}
    code = df["Pollutant"].astype(int).map(lambda c: pol.get(c, str(c)))
    agg = df["AggType"].astype(str)
    sp = df["Samplingpoint"].astype(str).str.replace("SI/", "", regex=False)
    return pd.DataFrame(
        {
            "series_id": "eea:aq:" + sp + ":" + code + ":" + agg,
            "timestamp": pd.to_datetime(df["Start"], utc=True),
            "value": df["Value"],
            "quality_flag": df["Validity"].astype(str) + "/" + df["Verification"].astype(str),
        }
    )


def station_metadata(sess) -> pd.DataFrame | None:
    try:
        r = sess.get(META_URL, timeout=120)
        r.raise_for_status()
        m = pd.read_csv(io.BytesIO(r.content), dtype=str, sep=None, engine="python")
        mask = m.apply(lambda c: c.astype(str).str.startswith("SI")).any(axis=1)
        return m[mask]
    except Exception as e:
        log.warning(
            "EEA station metadata unavailable (%s); coords can be joined later "
            "(arso_live aq feed also carries coords of ARSO stations)",
            e,
        )
        return None


def station_coords(sess, meta: pd.DataFrame | None = None) -> pd.DataFrame:
    """code, name, lat, lon, station_type, area, coord_source per SI EoI station code."""
    rows = {}
    if meta is not None and {"AirQualityStationEoICode", "Latitude", "Longitude"} <= set(meta.columns):
        for r in meta.drop_duplicates("AirQualityStationEoICode").itertuples():
            rows[r.AirQualityStationEoICode] = {
                "code": r.AirQualityStationEoICode,
                "name": None,
                "lat": float(r.Latitude),
                "lon": float(r.Longitude),
                "station_type": getattr(r, "AirQualityStationType", None),
                "area": getattr(r, "AirQualityStationArea", None),
                "coord_source": "EEA metadata",
            }
    try:
        r = sess.get(TOAR_URL, params={"country": "SI", "limit": "None"}, timeout=120)
        r.raise_for_status()
        for st in r.json():
            c = st.get("coordinates") or {}
            for code in st.get("codes") or []:
                if not str(code).startswith("SI0") or c.get("lat") is None:
                    continue
                rec = rows.setdefault(
                    code,
                    {
                        "code": code,
                        "lat": float(c["lat"]),
                        "lon": float(c["lng"]),
                        "station_type": st.get("type"),
                        "area": st.get("type_of_area"),
                        "coord_source": "TOAR-II (EEA)",
                    },
                )
                rec["name"] = rec.get("name") or st.get("name")
    except Exception as e:
        log.warning("TOAR-II station register unavailable: %s", e)
    return pd.DataFrame(list(rows.values()))


def update_series_coords(st: pd.DataFrame) -> tuple[int, list[str]]:
    """Write coordinates/names into existing series metadata; returns (#series, codes still missing)."""
    path = source_dir(NAME) / "series.jsonl"
    if not path.exists() or st.empty:
        return 0, []
    lut = {r["code"]: r for r in st.to_dict("records")}
    recs, missing = [], set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        m = json.loads(line)
        c = lut.get(m.get("station_code"))
        if not c:
            missing.add(m.get("station_code"))
            continue
        recs.append(
            {
                "series_id": m["series_id"],
                "lat": c["lat"],
                "lon": c["lon"],
                "coord_source": c["coord_source"],
                **({"station_name": c["name"]} if c.get("name") else {}),
                **({"station_type": c["station_type"]} if c.get("station_type") else {}),
            }
        )
    write_series_meta(NAME, recs)
    return len(recs), sorted(x for x in missing if x)


def plan(product: str, opts: Options, sess=None) -> list[Chunk]:
    """One chunk per parquet file the service lists (``<dataset>_<file name>``), so the plan asks the
    service for the list; E2a files are open. The service returns nothing for aggregationType=null or
    multi-year windows: query per aggregation type and per year, then de-duplicate."""
    ds = PRODUCT_DATASET[product]
    sess = sess or get_session()
    pols = opts.get("pollutants", ",".join(POLLUTANTS)).split(",")
    aggs = [opts.agg] if opts.get("agg") else ["hour", "day"]
    urls = sorted({u for agg in aggs for y in years(ds, opts.today) for u in parquet_urls(sess, ds, pols, agg, y)})
    log.info("%s: %d parquet files", DATASETS[ds], len(urls))
    return [
        Chunk(f"{DATASETS[ds]}_{url.rsplit('/', 1)[-1].replace('.parquet', '')}", open=ds == 1, item=url)
        for url in urls
    ]


def time_label(sid: str) -> str | None:
    """Only the hourly series were compared with ARSO's own feed; the others keep the default."""
    return "period_end" if sid.endswith(":hour") else None


def label_series() -> None:
    """Write the time label into the series on disk: the files of finished years are never fetched
    again, so ``meta_of`` does not reach their series. Writes nothing once all have it."""
    path = source_dir(NAME) / "series.jsonl"
    if not path.exists():
        return
    known = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    recs = [
        {"series_id": m["series_id"], "time_label": want}
        for m in known
        if (want := time_label(m["series_id"])) and m.get("time_label") != want
    ]
    if recs:
        write_series_meta(NAME, recs)
        log.info("time label written into %d series", len(recs))


def meta_of(sid: str, label: str) -> SeriesMeta:
    _, _, sp, pollutant, agg = sid.split(":")
    freq = {"hour": "1h", "day": "1D"}.get(agg, agg)
    return SeriesMeta(
        sid,
        domain=DOMAIN,
        station_id=sp.split("_")[0].replace("SPO-", ""),
        variable=pollutant,
        unit="mg/m3" if pollutant == "CO" else "µg/m3",
        period=period(freq),
        time_label=time_label(sid),
        time_source="feed",
        aliases={"station_code": "station_id", "pollutant": "variable"},
        extra={"dataset": label, "sampling_point": sp, "freq": freq},
    )


def verified_until(name: str) -> pd.Timestamp | None:
    """The newest time in the verified file (E1a) of the sampling point of an E2a file."""
    return recent.newest(NAME, ["E1a_" + name.removeprefix("E2a_")])


def keep_older(name: str, old: pd.DataFrame) -> None:
    """Values from before the beginning of the provider's new file: they stay, in a file of their own."""
    if old.empty:
        return
    own = f"{name}_to_{old['timestamp'].max().year}"
    if out_path(NAME, own).exists():
        old = pd.concat([recent.held(NAME, Chunk(own)), old]).drop_duplicates(recent.KEY, keep="last")
    save_frame(old, NAME, own)
    log.info("%s begins later than before: %d older values kept in %s", name, len(old), own)


def current(c: Chunk, content: bytes, force: bool):
    """The table of a newer E2a file: with what it takes back, without the days that are verified."""
    new, verified = to_tidy(io.BytesIO(content)), verified_until(c.name)
    have = recent.held(NAME, c)
    if verified is not None:  # or the unverified values would replace the verified ones in the store
        new = new[new["timestamp"] > verified]
        have = None if have is None else have[have["timestamp"] > verified]
    if have is None or new.empty:
        return new
    first = new["timestamp"].min()
    out = recent.joined(have, new, first, careful=not force)
    keep_older(c.name, have[have["timestamp"] < first])
    return out if out is SKIPPED else out[out["timestamp"] >= first]


def run(product: str, opts: Options) -> list[str] | None:
    if product != "e2a":
        return _run(product, opts)
    return recent.watched(
        NAME,
        "eea_aq_recent",
        opts,
        lambda: _run(product, opts) or [],
        latest=lambda: {"E2a": recent.newest(NAME, [p.stem for p in source_dir(NAME).glob("E2a_*.parquet")])},
        quiet=QUIET,
        again=7,
    )


def _run(product: str, opts: Options) -> list[str] | None:
    sess, lim = get_session(), RateLimiter(0.2)
    if product == "stations":
        meta = station_metadata(sess)
        if meta is not None:
            meta.to_csv(source_dir(NAME) / "stations_eea.csv", index=False)
        st = station_coords(sess, meta)
        if not st.empty:
            st.to_csv(source_dir(NAME) / "station_coords.csv", index=False)
        n, missing = update_series_coords(st)
        log.info(
            "station coordinates: %d codes known (%s); %d series updated; still missing: %s",
            len(st),
            st["coord_source"].value_counts().to_dict() if not st.empty else {},
            n,
            " ".join(missing) or "none",
        )
        return None
    chunks = plan(product, opts, sess)
    if opts.dry_run:
        return run_chunks(NAME, chunks, None, opts, refresh_open_after=REFRESH_OPEN)
    label_series()
    # once per command, whatever the number of datasets; not every week with the current year
    if not opts.extra.get("_stations_listed") and not (
        product == "e2a" and (source_dir(NAME) / "stations_eea.csv").exists()
    ):
        opts.extra["_stations_listed"] = True
        meta = station_metadata(sess)
        if meta is not None:
            meta.to_csv(source_dir(NAME) / "stations_eea.csv", index=False)
    force = opts.force
    versions = recent.read_state(NAME, "versions")  # {E2a file: the ETag of our copy}
    came: dict[str, str] = {}

    def has_changed(c: Chunk, local):
        """The answer for an E2a file, None if ours is still the newest."""
        ask = {}
        if local.exists() and out_path(NAME, c.name).exists() and not force:
            if local.name in versions:
                ask = {"If-None-Match": versions[local.name]}
            else:  # fetched before the ETags were kept
                at = dt.datetime.fromtimestamp(local.stat().st_mtime, dt.timezone.utc)
                ask = {"If-Modified-Since": format_datetime(at, usegmt=True)}
        with lim:
            r = sess.get(c.item, headers=ask, timeout=300)
        if r.status_code == 304:
            return None
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} {c.item}")
        if r.headers.get("ETag"):
            came[c.name] = r.headers["ETag"]
        return r

    def fetch_one(c: Chunk):
        fname = c.item.rsplit("/", 1)[-1]
        label = c.name.split("_", 1)[0]
        local = source_dir(NAME) / "files" / label / fname
        if c.open and HAS_PARQUET:  # E2a files grow daily
            r = has_changed(c, local)
            if r is None:
                return SKIPPED
            frame = current(c, r.content, force)
            save_raw(r.content, NAME, f"{label}/{fname}")
            if frame is SKIPPED:
                keep_version(c)
            return frame
        if not local.exists() or force or c.open:  # verified/historical are static
            with lim:
                r = sess.get(c.item, timeout=300)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code} {c.item}")
            save_raw(r.content, NAME, f"{label}/{fname}")
        if not HAS_PARQUET:
            return SAVED
        return to_tidy(local)

    def keep_version(c: Chunk):
        """Only after its table is written: a run that stops before that asks for the file again."""
        if c.name in came:
            versions[c.item.rsplit("/", 1)[-1]] = came.pop(c.name)
            recent.save_state(NAME, "versions", versions)

    def after(c: Chunk, df):
        keep_version(c)
        if df is not None:
            write_series_meta(NAME, [meta_of(sid, c.name.split("_", 1)[0]) for sid in df["series_id"].unique()])

    try:
        return run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
    finally:
        if not HAS_PARQUET:
            log.warning(
                "pyarrow missing: parquet files downloaded but not converted (pip install pyarrow, then re-run)"
            )
