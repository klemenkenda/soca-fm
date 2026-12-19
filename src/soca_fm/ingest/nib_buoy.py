"""NIB oceanographic buoy Vida (Gulf of Trieste, ~2 NM off Piran): 30-min history 2008→. No auth.

The buoy is run by the National Institute of Biology, Marine Biology Station Piran
(NIB MBP). ARSO republishes a few of its values as hydro station 9400 "OB Piran (NIB)"
(hourly, last 30 days only, see arso_hydro --mode recent); NIB's own web app exports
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
"no data" sentinel in wave direction) get quality_flag="suspect".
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

from .common import (CACHE_DIR, RateLimiter, already_done, get_session, mark_empty, save_frame,
                     save_raw, write_series_meta)

NAME = "nib_buoy"
DOMAIN = "marine"
DESCRIPTION = "NIB buoy Vida off Piran: sea temp/salinity, waves, currents 2–22 m, O2, PAR, wind (30-min, 2008→)"
AUTH = None
PROVENANCE = dict(
    publisher="Nacionalni inštitut za biologijo (NIB), Morska biološka postaja Piran (Marine Biology Station Piran)",
    landing="https://www.nib.si/mbp/en/oceanographic-data-and-measurements/buoy-2",
    endpoints=["https://www.nib.si/mbp/static/buoy.web/gui/scalar2excel",
               "https://www.nib.si/mbp/static/buoy.web/gui/vector2excel"],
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
STATION = {"station_id": "vida", "station_name": "Oceanografska boja Vida (NIB MBP), Piran",
           "lat": 45.55084, "lon": 13.54542}   # position as given by ARSO for station 9400
FIRST_YEAR = 2008
DEPTHS = list(range(2, 23))
TZ = "Europe/Ljubljana"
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
VECTOR_SKIP = {"Mean Wind Speed", "Waves mean height"}   # already in the scalar groups
CURRENT_RANGE = (-300, 300)   # cm/s
log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
def _ca_bundle(sess) -> str:
    """certifi + the intermediate certificate www.nib.si fails to send."""
    import certifi
    path = CACHE_DIR / "nib_ca_bundle.pem"
    if path.exists():
        return str(path)
    try:   # read the issuer URL from the server certificate (AIA extension)
        from cryptography import x509
        pem = ssl.get_server_certificate(("www.nib.si", 443))
        cert = x509.load_pem_x509_certificate(pem.encode())
        aia = cert.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value
        url = next(d.access_location.value for d in aia
                   if d.access_method == x509.oid.AuthorityInformationAccessOID.CA_ISSUERS)
    except Exception as e:   # cryptography missing or AIA unreadable: issuer as of 2026-12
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
    sess = get_session()
    if (CACHE_DIR / "nib_ca_bundle.pem").exists():
        sess.verify = str(CACHE_DIR / "nib_ca_bundle.pem")
        return sess
    try:   # plain request: the session's retries would repeat the TLS failure for ~45 s
        requests.head(f"{BASE}/scalar", timeout=30)
    except requests.exceptions.SSLError:
        sess.verify = _ca_bundle(sess)
    return sess


def _span(year: int, now: dt.datetime) -> tuple[str, str] | None:
    a = dt.datetime(year, 1, 1)
    b = min(dt.datetime(year, 12, 31, 23, 59, 59), now)   # the end is inclusive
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
    if not r.content.startswith(b"PK"):   # xlsx is a zip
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


def parse(content: bytes, group: str) -> tuple[pd.DataFrame, list[dict]]:
    """NIB Excel export -> tidy frame (series_id, timestamp UTC, value, quality_flag) + metadata."""
    df = pd.read_excel(io.BytesIO(content))
    tcol = df.columns[0]
    local = pd.to_datetime(df[tcol], errors="coerce")
    df["timestamp"] = (local.dt.tz_localize(TZ, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC"))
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
        meta.append({"series_id": sid, "domain": DOMAIN, **STATION, "variable": var, "unit": unit,
                     "nib_column": str(col), "freq": "30min", "group": group,
                     "operator": "NIB – Marine Biology Station Piran"})
    if not frames:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"]), []
    out = pd.concat(frames, ignore_index=True)[["series_id", "timestamp", "value", "quality_flag"]]
    return out, meta


# --------------------------------------------------------------------------- #
def add_arguments(p):
    p.add_argument("--groups", default=",".join(GROUPS), help=f"comma-separated: {','.join(GROUPS)}")
    p.add_argument("--start-year", type=int, default=FIRST_YEAR)
    p.add_argument("--end-year", type=int, default=dt.date.today().year)
    p.add_argument("--depths", default="all", help="current depths in m for the vector group, e.g. 2,5,10")
    p.add_argument("--force", action="store_true", help="re-download closed years")


def _chunk(group: str, year: int) -> str:
    return f"{group}_{year}"


def _depths(args):
    return DEPTHS if args.depths == "all" else [int(x) for x in args.depths.split(",")]


def progress(args):
    """(chunks done, planned, open) — the current year is open (re-fetched every run)."""
    done = total = opn = 0
    this_year = dt.date.today().year
    for g in args.groups.split(","):
        for y in range(args.start_year, args.end_year + 1):
            if y >= this_year:
                opn += 1
                continue
            total += 1
            done += already_done(NAME, _chunk(g, y))
    return done, total, opn


def run(args):
    sess, lim = _session(), RateLimiter(3.0)
    now = dt.datetime.now()
    this_year = now.year
    groups = args.groups.split(",")
    unknown = set(groups) - set(GROUPS)
    if unknown:
        raise SystemExit(f"unknown groups {sorted(unknown)}; choose from {list(GROUPS)}")
    for g in groups:
        for y in range(args.start_year, min(args.end_year, this_year) + 1):
            name = _chunk(g, y)
            closed = y < this_year
            if closed and already_done(NAME, name) and not args.force:
                continue
            span = _span(y, now)
            if span is None:
                continue
            with lim:
                try:
                    content = fetch(sess, g, *span, depths=_depths(args))
                except Exception as e:
                    log.error("NIB %s %d: %s", g, y, str(e)[:300])
                    continue
            df, meta = parse(content, g)
            if df.empty:
                log.info("NIB %s %d: no data", g, y)
                if closed:
                    mark_empty(NAME, name)
                continue
            save_raw(content, NAME, f"{name}.xlsx")
            save_frame(df, NAME, name)
            write_series_meta(NAME, meta)
            n_bad = int(df["quality_flag"].notna().sum())
            log.info("NIB %s %d: %s values, %d series%s", g, y, f"{len(df):,}", df["series_id"].nunique(),
                     f", {n_bad} flagged suspect" if n_bad else "")
