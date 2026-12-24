"""NIB oceanographic buoy Vida (Gulf of Trieste, ~2 NM off Piran): 30-min history 2008→. No auth.

The buoy is run by the National Institute of Biology, Marine Biology Station Piran
(NIB MBP). ARSO republishes a few of its values as hydro station 9400 "OB Piran (NIB)"
(hourly, last 30 days only, see arso_hydro --mode rivers); NIB's own web app exports
the full archive as Excel:

  scalar  https://www.nib.si/mbp/static/buoy.web/gui/scalar2excel
            ?selectPlot=<plot>&startDateTime=<local ISO>&endDateTime=<local ISO>
  vector  https://www.nib.si/mbp/static/buoy.web/gui/vector2excel
            ?selectHeights=2,3,…,22&startDateTime=…&endDateTime=…

Groups (one chunk per group and year; a year is one request, 0.5–30 s):
  sea      sea temperature 3 m and bottom, salinity 3 m           (2008-05→)
  waves    mean and max wave height, mean wave period             (2009→)
  oxygen   PAR (photosynthetically active radiation), dissolved oxygen
  wind     mean wind speed, gust
  air      air temperature, relative humidity
  vector   mean wind direction, mean wave direction, current E/N components
           at 2–22 m below the surface (ADCP), one series per depth
Skipped plots duplicate these columns, apart from the buoy's attitude
(yaw/roll/pitch), which is instrument housekeeping.

Times: NIB stamps are LOCAL time (CET in winter, CEST in summer). This was checked
against ARSO's CET copy of the same buoy (lag 0 in December, r = 0.998) and against
the PAR daylight centre (13.45 h in June vs 12.28 h in December). The repeated hour
at the autumn clock change is ambiguous and dropped.
Quality: values are kept as published; physically impossible ones (e.g. the 655.35
"no data" sentinel in wave direction) get quality_flag="suspect". Air temperature and
humidity come from one sensor: where it says more than ``BROKEN_RH`` % humidity it has
failed, and both get "invalid", which hides them. It never said more than 97.5 % in
2008-2025; since it broke on 2026-11-12 it says 105 to 409 %, with -15 to 69 °C.
Refresh: a daily job asks for the current year from ``OVERLAP`` before the newest value
of the group and adds the answer to the file; a closed year is asked for whole.
TLS: www.nib.si does not send its intermediate certificate. When verification fails
the intermediate is fetched from the certificate's AIA URL and added to a copy of the
certifi bundle in data/_cache (verification stays on).
License: data © NIB MBP, published openly on nib.si; cite "NIB – Morska biološka
postaja Piran, oceanografska boja Vida". No explicit licence text: research use.
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import ssl

import pandas as pd

from . import timeutil
from .chunks import Chunk, plan_years, run_chunks
from .common import CACHE_DIR, RateLimiter, out_path, save_raw, write_series_meta
from .contract import Alias, Connector, Opt, Options, Product
from .http import calm_session
from .meta import SeriesMeta, period

NAME = "nib_buoy"
DOMAIN = "marine"
DESCRIPTION = "NIB buoy Vida off Piran: sea temp/salinity, waves, currents 2–22 m, O2, PAR, wind (30-min, 2008→)"
AUTH = None
PROVENANCE = dict(
    publisher="Nacionalni inštitut za biologijo (NIB), Morska biološka postaja Piran (Marine Biology Station Piran)",
    landing="https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2",
    endpoints=[
        "https://www.nib.si/mbp/static/buoy.web/gui/scalar2excel",
        "https://www.nib.si/mbp/static/buoy.web/gui/vector2excel",
    ],
    docs="https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2/documentation-2",
    licence="not stated by the publisher (buoy pages and documentation checked)",
    licence_url="https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2",
    attribution="Oceanographic buoy Vida, Marine Biology Station Piran, National Institute of Biology (NIB)",
    notes="Published openly without a licence (D-020): research use with attribution; ask NIB before "
    "redistributing. The server omits its intermediate TLS certificate (handled in code).",
    watch=["no licence stated: research use with attribution; ask NIB before redistributing"],
    checked="2026-12-19",
)

BASE = "https://www.nib.si/mbp/static/buoy.web/gui"
STATION = {
    "station_id": "vida",
    "station_name": "Oceanografska boja Vida (NIB MBP), Piran",
    "lat": 45.55084,
    "lon": 13.54542,
}  # position as given by ARSO for station 9400
FIRST_YEAR = 2008
DEPTHS = list(range(2, 23))
INTERMEDIATE_URL = "http://crt.sectigo.com/SectigoPublicServerAuthenticationCADVR36.crt"

# group -> NIB plot name (None = vector export)
GROUPS = {
    "sea": "Sea Temperature and Salinity",
    "waves": "Waves",
    "oxygen": "PAR and Dissolved Oxygen",
    "wind": "Wind Speed and Gusts",
    "air": "Air Temperature and Humidity",
    "vector": None,
}
# NIB column -> (variable, unit, valid range). Columns not listed are ignored.
COLUMNS = {
    "Sea Temperature (3m)": ("sea_temp_3m_c", "°C", (-2, 40)),
    "Sea Temperature (bottom)": ("sea_temp_bottom_c", "°C", (-2, 40)),
    "Sea Salinity (3m)": ("salinity_3m_psu", "PSU", (0, 42)),
    "Waves mean height": ("wave_height_mean_m", "m", (0, 15)),
    "Waves max height": ("wave_height_max_m", "m", (0, 25)),
    "Waves mean period": ("wave_period_mean_s", "s", (0, 30)),
    "PAR": ("par_umol_m2s", "µmol m-2 s-1", (0, 3000)),
    "Dissolved Oxygen": ("dissolved_oxygen_mgl", "mg/L", (0, 20)),
    "Mean Wind Speed": ("wind_speed_ms", "m/s", (0, 60)),
    "Gust Wind Speed": ("wind_gust_ms", "m/s", (0, 80)),
    "Air Temperature": ("air_temp_c", "°C", (-30, 50)),
    "Air Humidity": ("rh_pct", "%", (0, 100)),
    "Mean Wind Direction": ("wind_dir_deg", "deg (from)", (0, 360)),
    "Waves mean direction": ("wave_dir_mean_deg", "deg", (0, 360)),
}
VECTOR_SKIP = {"Mean Wind Speed", "Waves mean height"}  # already in the scalar groups
CURRENT_RANGE = (-300, 300)  # cm/s
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[  # one file per group and year
        Product(
            "archive",
            mode="periodic",
            every=dt.timedelta(days=1),
            job="nib_buoy",
            title="NIB buoy Vida off Piran",
            timeout=dt.timedelta(hours=2),
            late=dt.timedelta(days=3),
        ),
    ],
    options=[Opt("--depths", default="all", help="current depths in m for the vector group, e.g. 2,5,10")],
    aliases=[
        Alias("--groups", to="only"),  # comma list of groups, default: all
        Alias("--start-year", to="start", year=True),
        Alias("--end-year", to="end", year=True),
    ],
)
OVERLAP = dt.timedelta(days=7)  # asked again before the newest value we have: what came late, or was corrected
BROKEN_RH = 105.0  # %
SETTLE = dt.timedelta(days=2)
REFRESH_OPEN = dt.timedelta(hours=1)  # the current year is asked again at every run (a run is at most daily)


# --------------------------------------------------------------------------- #
def _ca_bundle(sess) -> str:
    """certifi + the intermediate certificate www.nib.si fails to send."""
    import certifi

    path = CACHE_DIR / "nib_ca_bundle.pem"
    if path.exists():
        return str(path)
    try:  # read the issuer URL from the server certificate (AIA extension)
        from cryptography import x509

        pem = ssl.get_server_certificate(("www.nib.si", 443))
        cert = x509.load_pem_x509_certificate(pem.encode())
        aia = cert.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value
        url = next(
            d.access_location.value for d in aia if d.access_method == x509.oid.AuthorityInformationAccessOID.CA_ISSUERS
        )
    except Exception as e:  # cryptography missing or AIA unreadable: issuer as of 2026-12
        log.info("NIB: AIA lookup failed (%s); using the known Sectigo intermediate", e)
        url = INTERMEDIATE_URL
    der = sess.get(url, timeout=60).content
    inter = der.decode() if der.startswith(b"-----") else ssl.DER_cert_to_PEM_cert(der)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(open(certifi.where(), encoding="utf-8").read() + "\n" + inter, encoding="utf-8")
    log.info("NIB: added intermediate %s to %s", url, path.name)
    return str(path)


def _session():
    import requests

    sess = calm_session()
    if (CACHE_DIR / "nib_ca_bundle.pem").exists():
        sess.verify = str(CACHE_DIR / "nib_ca_bundle.pem")
        return sess
    try:  # plain request: the session's retries would repeat the TLS failure for ~45 s
        requests.head(f"{BASE}/scalar", timeout=30)
    except requests.exceptions.SSLError:
        sess.verify = _ca_bundle(sess)
    return sess


def _span(year: int, now: dt.datetime, since: dt.datetime | None = None) -> tuple[str, str] | None:
    a = max(dt.datetime(year, 1, 1), since or dt.datetime.min)
    b = min(dt.datetime(year, 12, 31, 23, 59, 59), now)  # the end is inclusive
    if b <= a:
        return None
    return a.strftime("%Y-%m-%dT%H:%M:%S"), b.strftime("%Y-%m-%dT%H:%M:%S")


def fetch(sess, group: str, start: str, end: str, depths=DEPTHS) -> bytes:
    if GROUPS[group] is None:
        url, params = f"{BASE}/vector2excel", {"selectHeights": ",".join(map(str, depths))}
    else:
        url, params = f"{BASE}/scalar2excel", {"selectPlot": GROUPS[group]}
    params.update(startDateTime=start, endDateTime=end)
    r = sess.get(url, params=params, timeout=300)
    r.raise_for_status()
    if not r.content.startswith(b"PK"):  # xlsx is a zip
        raise ValueError(f"not an Excel file ({r.headers.get('content-type')}): {r.content[:120]!r}")
    return r.content


def _column(col: str):
    """(variable, unit, range) for a NIB column, including 'CurrentE (12 m)'."""
    if col in COLUMNS:
        return COLUMNS[col]
    if col.startswith(("CurrentE (", "CurrentN (")):
        comp = "e" if col[7] == "E" else "n"
        depth = int(col.split("(")[1].split()[0])
        return f"current_{comp}_{depth}m_cms", "cm/s", CURRENT_RANGE
    return None


def parse(content: bytes, group: str) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """NIB Excel export -> tidy frame (series_id, timestamp UTC, value, quality_flag) + metadata."""
    df = pd.read_excel(io.BytesIO(content))
    tcol = df.columns[0]
    local = pd.to_datetime(df[tcol], errors="coerce")
    # the repeated autumn hour and the skipped spring hour give no time; those rows are dropped below
    df["timestamp"] = timeutil.local_to_utc(local, ambiguous="NaT", nonexistent="NaT")
    frames, meta = [], []
    for col in df.columns[1:]:
        if col == "timestamp" or (group == "vector" and col in VECTOR_SKIP):
            continue
        spec = _column(str(col))
        if spec is None:
            continue
        var, unit, (lo, hi) = spec
        s = pd.DataFrame({"timestamp": df["timestamp"], "value": pd.to_numeric(df[col], errors="coerce")})
        s = s.dropna()
        if s.empty:
            continue
        sid = f"nib:buoy:vida:{var}:30min"
        s["series_id"] = sid
        s["quality_flag"] = None
        s.loc[(s["value"] < lo) | (s["value"] > hi), "quality_flag"] = "suspect"
        frames.append(s)
        meta.append(
            SeriesMeta(
                sid,
                domain=DOMAIN,
                variable=var,
                unit=unit,
                period=period("30min"),
                time_source="feed",
                coord_source="ARSO hydro station 9400",
                **STATION,
                extra={
                    "nib_column": str(col),
                    "freq": "30min",
                    "group": group,
                    "operator": "NIB – Marine Biology Station Piran",
                },
            )
        )
    if not frames:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"]), []
    out = pd.concat(frames, ignore_index=True)[["series_id", "timestamp", "value", "quality_flag"]]
    return mask_broken_air(out), meta


def mask_broken_air(df: pd.DataFrame) -> pd.DataFrame:
    """Both values of the air sensor are ``invalid`` at the times at which its humidity cannot be."""
    rh = df["series_id"].str.endswith(":rh_pct:30min")
    broken = df.loc[rh & (df["value"] > BROKEN_RH), "timestamp"]
    air = rh | df["series_id"].str.endswith(":air_temp_c:30min")
    df.loc[air & df["timestamp"].isin(broken), "quality_flag"] = "invalid"
    return df


def _have(c: Chunk, opts: Options) -> pd.DataFrame | None:
    """The file of the year as it is; None when there is none, or it is fetched anew (--force)."""
    p = out_path(NAME, c.name)
    if opts.force or not p.exists():
        return None
    df = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["quality_flag"] = df["quality_flag"].astype(object).where(df["quality_flag"].notna(), None)
    return df if len(df) else None


def _merge(have: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """What we had and what came; the newer answer counts, and nothing we had is dropped."""
    df = pd.concat([have, new], ignore_index=True).drop_duplicates(["series_id", "timestamp"], keep="last")
    return mask_broken_air(df.sort_values(["series_id", "timestamp"], ignore_index=True))


# --------------------------------------------------------------------------- #
def _depths(opts: Options) -> list[int]:
    depths = opts.get("depths", "all")
    return DEPTHS if depths == "all" else [int(x) for x in depths.split(",")]


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per group and year, ``<group>_<year>``; the current year is open."""
    start = opts.start or dt.date(FIRST_YEAR, 1, 1)
    end = min(opts.end or opts.today, dt.date(opts.today.year, 12, 31))
    groups = opts.items(GROUPS)
    unknown = set(groups) - set(GROUPS)
    if unknown:
        raise SystemExit(f"unknown groups {sorted(unknown)}; choose from {list(GROUPS)}")
    return [
        c
        for g in groups
        for c in plan_years(
            start, end, today=opts.today, item=g, name=lambda a, b, is_open, g=g: f"{g}_{a.year}", settle=SETTLE
        )
    ]


def run(product: str, opts: Options) -> list[str]:
    chunks = plan(product, opts)
    if opts.dry_run:
        return run_chunks(NAME, chunks, None, opts, refresh_open_after=REFRESH_OPEN)
    sess, lim = _session(), RateLimiter(3.0)
    now = dt.datetime.now()
    depths = _depths(opts)
    found: dict[str, list[SeriesMeta]] = {}

    def fetch_one(c: Chunk):
        have, since = _have(c, opts), None
        if have is not None and c.open:  # only the days since, in NIB's local time
            newest = have["timestamp"].max().tz_convert(timeutil.LOCAL).tz_localize(None).to_pydatetime()
            since = dt.datetime.combine((newest - OVERLAP).date(), dt.time())
        span = _span(c.start.year, now, since)
        if span is None:
            return None
        with lim:
            content = fetch(sess, c.item, *span, depths=depths)
        df, meta = parse(content, c.item)
        if df.empty:
            log.info("NIB %s %d: no data", c.item, c.start.year)
            return None
        # the days since lie beside the whole year as it was delivered, and replace those of the day before
        save_raw(content, NAME, f"{c.name}{'_since' if since else ''}.xlsx")
        found[c.name] = meta
        return df if have is None else _merge(have, df)

    def after(c: Chunk, df):
        write_series_meta(NAME, found.pop(c.name))
        n_bad = int(df["quality_flag"].notna().sum())
        log.info(
            "NIB %s %d: %s values, %d series%s",
            c.item,
            c.start.year,
            f"{len(df):,}",
            df["series_id"].nunique(),
            f", {n_bad} flagged" if n_bad else "",
        )

    return run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after)
