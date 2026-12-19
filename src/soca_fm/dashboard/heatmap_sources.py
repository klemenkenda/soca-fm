"""Where the heatmaps of the sensor map get their numbers (the list itself is in heatmaps.py)."""
from __future__ import annotations

import io
import json
import threading
import zipfile
from functools import lru_cache

import numpy as np
import pandas as pd

from ..ingest.common import DATA_DIR
from .grids import density_grid, drop_outliers, field_grid, interpolate, since

RAW = DATA_DIR / "raw"
CACHE = DATA_DIR / "dashboard" / "heatmaps"     # climate.npz (climate_grids.py), road_segments.npz (road_segments.py)
CLIMATE = ("1961_1990", "1991_2020", "2015_2024")
POLICE = 'Accidents: <a href="https://podatki.gov.si/dataset/mnzpprometne-nesrece-od-leta-2009-dalje">Policija RS</a>, CC BY 4.0'
NAP = 'Roads: <a href="https://www.nap.si">NAP</a>'
ARSO = 'Measurements: <a href="https://www.arso.gov.si">ARSO</a>'
SLOCLIM = 'Climate: <a href="https://doi.org/10.5281/zenodo.20661640">SLOCLIM v2</a>, CC BY 4.0'


def has_accidents() -> bool:
    return any((RAW / "police_accidents" / "files").glob("pn*.zip"))


def has_jams() -> bool:
    return (CACHE / "road_segments.npz").exists()


def has_climate() -> bool:
    return (CACHE / "climate.npz").exists()


# ------------------------------------------------------------------ accidents
def gk_to_wgs84(north, east):
    """Old Slovenian national grid (D48/GK, EPSG:3912) -> lat, lon. Within 0.2 m of NAP's own
    positions for most of the 1,553 traffic counters that are published in both systems."""
    a, f = 6377397.155, 1 / 299.1528128                        # Bessel 1841
    e2 = f * (2 - f); ep = e2 / (1 - e2)
    x, m = (np.asarray(east, float) - 5e5) / .9999, (np.asarray(north, float) + 5e6) / .9999
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - (1 - e2) ** .5) / (1 + (1 - e2) ** .5)
    p = (mu + (1.5 * e1 - 27 * e1 ** 3 / 32) * np.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * np.sin(4 * mu)
         + 151 * e1 ** 3 / 96 * np.sin(6 * mu))
    s, c, t = np.sin(p), np.cos(p), np.tan(p)
    n, r = a / np.sqrt(1 - e2 * s * s), a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    T, C, D = t * t, ep * c * c, x / n
    la = p - n * t / r * (D ** 2 / 2 - (5 + 3 * T + 10 * C - 4 * C * C - 9 * ep) * D ** 4 / 24)
    lo = np.radians(15) + (D - (1 + 2 * T + C) * D ** 3 / 6) / c
    n = a / np.sqrt(1 - e2 * np.sin(la) ** 2)                  # to geocentric, seven-parameter shift, and back
    g = np.array([n * np.cos(la) * np.cos(lo), n * np.cos(la) * np.sin(lo), n * (1 - e2) * np.sin(la)])
    rx, ry, rz = np.radians(np.array([3.085957, 5.469110, -11.020289]) / 3600)
    X, Y, Z = (np.array([[409.545], [72.164], [486.872]])
               + (1 + 17.919665e-6) * np.array([[1, -rz, ry], [rz, 1, -rx], [-ry, rx, 1]]) @ g.reshape(3, -1))
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f); h = np.hypot(X, Y)
    la = np.arctan2(Z, h * (1 - e2))
    for _ in range(3):
        la = np.arctan2(Z + e2 * a / np.sqrt(1 - e2 * np.sin(la) ** 2) * np.sin(la), h)
    return np.degrees(la), np.degrees(np.arctan2(Y, X))


_accidents_lock = threading.Lock()


def _accident_table() -> pd.DataFrame:
    """day, serious, lat, lon of every accident (nothing about the people). Reading the yearly zips
    takes a while, so the table is kept until one of them changes."""
    files = sorted((RAW / "police_accidents" / "files").glob("pn*.zip"))
    cache = CACHE / "accidents.parquet"
    with _accidents_lock:
        if cache.exists() and cache.stat().st_mtime > max(f.stat().st_mtime for f in files):
            return pd.read_parquet(cache)
        cols = ["ZaporednaStevilkaPN", "KlasifikacijaNesrece", "DatumPN", "GeoKoordinataX", "GeoKoordinataY"]
        out = []
        for f in files:
            with zipfile.ZipFile(f) as z:
                b = z.read(next(n for n in z.namelist() if n.lower().endswith(".csv")))
            try:
                text = b.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = b.decode("cp1250")
            d = pd.read_csv(io.StringIO(text), sep=";", dtype=str, usecols=cols).drop_duplicates(cols[0])   # one row per person
            x, y = (pd.to_numeric(d[c], errors="coerce") for c in cols[3:])
            lat, lon = gk_to_wgs84(x, y)
            out.append(pd.DataFrame({"day": pd.to_datetime(d["DatumPN"], format="%d.%m.%Y", errors="coerce").to_numpy(),
                                     "serious": d["KlasifikacijaNesrece"].str.contains("SMRTNIM|HUDO", na=False).to_numpy(),
                                     "lat": np.where(x > 1000, lat, np.nan), "lon": np.where(y > 1000, lon, np.nan)}))
        t = pd.concat(out, ignore_index=True).dropna(subset=["day"])
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        t.to_parquet(tmp, index=False)
        tmp.replace(cache)
        return t


def _accident_grid(period: str, serious: bool) -> dict:
    t = _accident_table()
    last = t["day"].max()
    start = since(period, last)                                 # the police publish months later: count back from the last day
    if start is not None:
        t = t[t["day"] > start]
    months = pd.period_range(t["day"].min(), last, freq="M")
    gaps = [f"{m.strftime('%b %Y')}" for m in months.difference(t["day"].dt.to_period("M").unique())]
    if serious:
        t = t[t["serious"]]
    p = t.dropna(subset=["lat", "lon"])
    p = p[p["lat"].between(45.4, 46.9) & p["lon"].between(13.3, 16.7)]
    out = density_grid(p["lat"], p["lon"], (45.42, 13.37, 46.88, 16.61), sigma_km=2.0 if serious else 1.0, cell_km=0.5)
    text = f"{len(p):,} accidents, {t['day'].min():%b %Y} to {last:%b %Y}"
    if len(p) < len(t):
        text += f" ({len(t) - len(p):,} more without a position)"
    if gaps:
        text += f". Missing in the police files: {', '.join(gaps)}"
    out.update(n=len(p), summary=text, unit="accidents per km²", updated=None)
    out["max"] /= 100                                           # the helper counts per 100 km²
    return out


def accidents(period: str, now: pd.Timestamp) -> dict:
    return _accident_grid(period, False)


def accidents_serious(period: str, now: pd.Timestamp) -> dict:
    return _accident_grid(period, True)


# ------------------------------------------------------------------ slow traffic, on the roads
MAX_LINES = 12000
ALWAYS = 75     # % of the checks, nights included: not a jam but a wrong free-flow speed


@lru_cache(maxsize=1)
def _segments(mtime: float):
    with np.load(CACHE / "road_segments.npz") as z:
        return {k: z[k] for k in z.files}


def _polls(source: str, pattern: str, start: pd.Timestamp) -> list:
    """Files of a polled source that can hold data after ``start``: day tables and single polls."""
    day = f"{start:%Y%m%d}"
    root = RAW / source
    files = [f for f in root.glob(pattern + "_*.parquet") if f.stem.split("_")[-1][:8] >= day]
    for d in (root / "_polls").glob("*"):
        if d.name >= day:
            files += d.glob(pattern + "_*.parquet")
    return files


def jams(period: str, now: pd.Timestamp) -> dict:
    """NAP's floating car data lists only segments that take at least twice the free-flow time,
    so being listed is the measure: now with the speed, over a period with how often."""
    start = now - pd.Timedelta(hours=1) if period == "now" else since(period, now)
    files = _polls("nap", "fcd", start)
    cols = ["series_id", "value", "fetched"]
    d = pd.concat([pd.read_parquet(f, columns=cols) for f in files]) if files else pd.DataFrame(columns=cols)
    d["fetched"] = pd.to_datetime(d["fetched"], utc=True)
    d = d[d["fetched"] >= start].drop_duplicates(["series_id", "fetched"])
    seg = _segments((CACHE / "road_segments.npz").stat().st_mtime)
    if period == "now" and len(d):
        d = d[d["fetched"] == d["fetched"].max()]
    sid = d["series_id"].str.rsplit(":", n=2).str[1].astype("int64").to_numpy()
    k = np.searchsorted(seg["id"], sid).clip(max=len(seg["id"]) - 1)
    known = seg["id"][k] == sid
    d, k = d[known], k[known]
    polls = d["fetched"].nunique()
    if period == "now":
        v = (seg["length_m"][k] / d["value"].to_numpy(float) * 3.6).clip(0, 60)
        lo, hi, scale, unit, ramp = 0, 60, "linear", "km/h", "speed"
        order = np.argsort(-v)                                  # slowest last = on top
        text = f"{seg['length_m'][k].sum() / 1000:,.0f} km of road lanes at half the normal speed or less"
    else:
        k, n = np.unique(k, return_counts=True)
        v = 100 * n / max(polls, 1)
        real = v < ALWAYS if polls >= 48 else np.ones(len(v), bool)
        k, v = k[real], v[real]
        lo, hi, scale, unit, ramp = 0, float(v.max()) if len(v) else 0, "sqrt", "% of the checks (every 15 min) with slow traffic", "heat"
        order = np.argsort(v)
        text = f"{len(k):,} stretches of about 50 m were slow at least once in {polls:,} checks"
        if len(order) > MAX_LINES:
            text += f"; the {MAX_LINES:,} most often slow are shown"
            order = order[-MAX_LINES:]
    t = (v - lo) / ((hi - lo) or 1)
    step = 1 + np.round((np.sqrt(t) if scale == "sqrt" else t) * 254).astype(int)
    xy, at = np.round(seg["xy"].astype("float64") * 1e5).astype(int), seg["start"]
    lines = []
    for i in order:
        a = xy[at[k[i]]:at[k[i] + 1]]
        if len(a) > 3:                                          # 50 m: ends and the middle are enough
            a = a[[0, len(a) // 2, -1]]
        lines.append([int(step[i]), *a.ravel().tolist()])
    return {"lines": lines, "min": lo, "max": hi, "scale": scale, "ramp": ramp, "n": len(lines), "summary": text, "unit": unit,
            "updated": d["fetched"].max().timestamp() if len(d) else None}


# ------------------------------------------------------------------ measured now
@lru_cache(maxsize=1)
def _climate(mtime: float):
    with np.load(CACHE / "climate.npz") as z:
        return {k: z[k] for k in z.files}


def climate() -> dict:
    return _climate((CACHE / "climate.npz").stat().st_mtime)


@lru_cache(maxsize=8)
def _positions(path, mtime: float, ending: str) -> dict:
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if ending + '"' not in line:                        # these files are long: parse only what is needed
                continue
            m = json.loads(line)
            if m["series_id"].endswith(ending) and m.get("lat") is not None and m.get("lon") is not None:
                out[m["series_id"]] = (float(m["lat"]), float(m["lon"]))
    return out


def _measured(source: str, pattern: str, ending: str, start: pd.Timestamp) -> pd.DataFrame:
    """series_id, timestamp, value, lat, lon of a polled variable since ``start``."""
    frames = []
    for f in _polls(source, pattern, start):
        d = pd.read_parquet(f)
        if "fetched" not in d:                                  # the first files did not record it
            d["fetched"] = pd.Timestamp(f.stat().st_mtime, unit="s", tz="UTC")
        d["fetched"] = pd.to_datetime(d["fetched"], utc=True)
        frames.append(d.loc[d["series_id"].str.endswith(ending), ["series_id", "timestamp", "value", "fetched"]])
    if not frames:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "lat", "lon"])
    d = pd.concat(frames).dropna(subset=["value"])
    # one road weather feed labels local time as UTC: a reading cannot be newer than its download
    d["timestamp"] = pd.to_datetime(d["timestamp"], utc=True).where(lambda t: t <= d["fetched"], d["fetched"])
    d = d[d["timestamp"] >= start].sort_values("fetched").drop_duplicates(["series_id", "timestamp"], keep="last")
    p = RAW / source / "series.jsonl"
    pos = _positions(p, p.stat().st_mtime, ending)
    d = d[d["series_id"].isin(pos)]
    return d.assign(lat=[pos[s][0] for s in d["series_id"]], lon=[pos[s][1] for s in d["series_id"]])


def temperature(period: str, now: pd.Timestamp) -> dict:
    start = now - pd.Timedelta(hours=2)
    d = pd.concat([_measured("arso_live", "meteo", ":t", start), _measured("nap", "weather_*", ":airTemperature", start)])
    d = d[d["value"].between(-40, 45)].sort_values("timestamp").drop_duplicates("series_id", keep="last")
    c = climate()
    lat, lon, normal = c["lat"], c["lon"], c[f"t_month_{now.month}"]
    i = np.round((lat[0] - d["lat"]) / (lat[0] - lat[1])).astype(int).to_numpy()
    j = np.round((d["lon"] - lon[0]) / (lon[1] - lon[0])).astype(int).to_numpy()
    ok = (i >= 0) & (i < len(lat)) & (j >= 0) & (j < len(lon))
    d, i, j = d[ok], i[ok], j[ok]
    diff = d["value"].to_numpy(float) - normal[i, j]
    ok = np.isfinite(diff)
    d, diff = d[ok], diff[ok]
    ok = drop_outliers(d["lat"], d["lon"], diff, limit=7)
    d, diff = d[ok], diff[ok]
    if len(d) < 10:
        return {**field_grid(np.full(normal.shape, np.nan), lat, lon, 0, 0), "n": len(d), "unit": "°C", "updated": None,
                "summary": "Too few stations have reported in the last two hours"}
    t = normal + interpolate(d["lat"], d["lon"], diff, lat, lon)
    text = f"{len(d)} stations, {d['value'].min():.1f} to {d['value'].max():.1f} °C"
    return {**field_grid(t, lat, lon, np.floor(np.nanmin(t)), np.ceil(np.nanmax(t))), "n": len(d), "summary": text,
            "unit": "°C", "updated": d["timestamp"].max().timestamp()}


def pm10(period: str, now: pd.Timestamp) -> dict:
    days = 1 if period == "day" else 7
    d = _measured("arso_live", "aq", ":pm10:1h", now - pd.Timedelta(days=days))
    d = d[d["value"].between(0, 1000)]
    g = d.groupby("series_id").agg(value=("value", "mean"), n=("value", "size"), lat=("lat", "first"), lon=("lon", "first"))
    g = g[g["n"] >= 12 * days]                                  # at least half of the hours
    c = climate()
    lat, lon = c["lat"], c["lon"]
    if g.empty:
        return {**field_grid(np.full((len(lat), len(lon)), np.nan), lat, lon, 0, 0), "n": 0, "unit": "µg/m³", "updated": None,
                "summary": "No station has enough recent data"}
    v = interpolate(g["lat"], g["lon"], g["value"], lat, lon, reach_km=10)
    text = f"Average of {len(g)} stations: {g['value'].min():.0f} to {g['value'].max():.0f} µg/m³ (daily limit 50)"
    return {**field_grid(v, lat, lon, 0, max(50.0, float(g["value"].max()))), "n": len(g), "summary": text,
            "unit": "µg/m³", "updated": d["timestamp"].max().timestamp()}


# ------------------------------------------------------------------ climate
def _climate_grid(period: str, var: str, digits: int, unit: str) -> dict:
    c = climate()
    both = np.concatenate([c[f"{var}_{p}"].ravel() for p in CLIMATE])
    lo, hi = np.nanquantile(both, [0.002, 0.998])               # one scale for all periods, so they can be compared
    v = c[f"{var}_{period}"]
    change = np.nanmean(c[f"{var}_{CLIMATE[-1]}"]) - np.nanmean(c[f"{var}_{CLIMATE[0]}"])
    text = (f"Country average {np.nanmean(v):,.{digits}f} {unit}. From 1961–90 to 2015–24: {change:+,.{digits}f} {unit}")
    return {**field_grid(v, c["lat"], c["lon"], lo, hi), "n": int(np.isfinite(v).sum()), "summary": text, "unit": unit, "updated": None}


def rain_climate(period: str, now: pd.Timestamp) -> dict:
    return _climate_grid(period, "pcp", 0, "mm")


def temperature_climate(period: str, now: pd.Timestamp) -> dict:
    return _climate_grid(period, "t", 1, "°C")
