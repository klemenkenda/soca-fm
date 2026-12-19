"""SUNSEED smart meters (western Slovenia, 2016-04 → 2017-04) and Dark Sky weather for Nova Gorica. Local files.

EU FP7 project SUNSEED (619437). There is no public download: the importer reads the
copy on sentinel (``--src`` or SUNSEED_DIR):

  smartmeters/N<k>.json   419 meters, one JSON list per meter
        stamp     Unix time (UTC), END of the metering interval
        pc, pg    active energy consumed / generated in the interval, Wh
        qc, qg    reactive energy consumed / generated in the interval, varh
        v1-3, i1-3  phase voltage (V) and current (A) as read at the meter
  weather/data.json       one Dark Sky "time machine" answer per line (US units)

Checked on the data (2026-12-19):
* energy unit: pc / (3-phase V·I) = 0.25 for directly connected meters, i.e. Wh per 15 min
  (27 meters report hourly: Wh per hour). For meters behind instrument transformers V and I are
  secondary-side values (59 V, or currents far too small for the energy); they are kept as read.
* clock: the solar plants' generation is centred on 11.2 UTC, as expected for UTC
  interval-end stamps at 13.7° E (solar noon 11.1 UTC).

Privacy: the original node names hold customer names and meter serial numbers. Series carry a
neutral id (the file number), the area or transformer station and the kind of connection only;
the original names go to ``<DATA_DIR>/private/sunseed_nodes.csv``, which no dashboard serves.
Positions are the settlement's, not the meter's (``coord_source`` says so).
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import pandas as pd

from .common import DATA_DIR, already_done, save_frame, write_series_meta

NAME = "sunseed"
DOMAIN = "energy"
DESCRIPTION = "SUNSEED: 419 smart meters (Kromberk, Koper, Razdrto; 15-min, 2016-17) + Dark Sky weather Nova Gorica"
AUTH = None
PROVENANCE = dict(
    publisher="SUNSEED project consortium (EU FP7 grant 619437); weather: Dark Sky (Apple), API closed in 2023",
    landing="https://cordis.europa.eu/project/id/619437",
    endpoints=["local copy on sentinel (project archive, not public)"],
    licence="no licence text with the data; publication on the dashboard approved by K. Kenda (2026-12-19)",
    licence_url="https://cordis.europa.eu/project/id/619437",
    attribution="SUNSEED project (EU FP7 619437); weather powered by Dark Sky",
    notes="Project attribution inferred from places and from the project's weather script; no file names the project. "
          "Customer names and meter serials are kept out of the series.",
    watch=["no licence stated: clear with the project partners before redistributing the data set",
           "Dark Sky terms restricted redistribution of API data: check before redistributing the weather series"],
    checked="2026-12-19",
)

DEFAULT_SRC = r"E:\Users\Klemen\ijs\structured\data"
PER_CHUNK = 40
ENERGY = {"pc": ("active_energy_consumed_wh", "Wh"), "pg": ("active_energy_generated_wh", "Wh"),
          "qc": ("reactive_energy_consumed_varh", "varh"), "qg": ("reactive_energy_generated_varh", "varh")}
ELECTRIC = {**{f"v{k}": (f"voltage_l{k}_v", "V") for k in (1, 2, 3)},
            **{f"i{k}": (f"current_l{k}_a", "A") for k in (1, 2, 3)}}
AREAS = {"kromberk": ("Kromberk (Nova Gorica)", 45.9547, 13.6648), "koper": ("Koper", 45.5469, 13.7294),
         "razdrto": ("Razdrto", 45.7574, 14.0606), "other": ("western Slovenia, place not given", None, None)}
WEATHER_SITE = {"station_id": "weather_nova_gorica", "station_name": "Nova Gorica (Dark Sky)",
                "lat": 45.95472, "lon": 13.664836}
# Dark Sky key -> (variable, unit, conversion from US units)
WEATHER = {
    "temperature": ("air_temp_c", "°C", lambda x: (x - 32) / 1.8),
    "dewPoint": ("dew_point_c", "°C", lambda x: (x - 32) / 1.8),
    "humidity": ("rh_pct", "%", lambda x: x * 100),
    "pressure": ("pressure_hpa", "hPa", lambda x: x),
    "windSpeed": ("wind_speed_ms", "m/s", lambda x: x * 0.44704),
    "windBearing": ("wind_dir_deg", "deg (from)", lambda x: x),
    "cloudCover": ("cloud_cover_pct", "%", lambda x: x * 100),
    "precipIntensity": ("precip_mm_h", "mm/h", lambda x: x * 25.4),
    "visibility": ("visibility_km", "km", lambda x: x * 1.609344),
}
log = logging.getLogger(__name__)


def add_arguments(p):
    p.add_argument("--what", default="meters,weather")
    p.add_argument("--src", default=os.environ.get("SUNSEED_DIR", DEFAULT_SRC))
    p.add_argument("--force", action="store_true")


def classify(node: str) -> dict:
    """Public description of a node: station (or area), area and kind, without names or serials."""
    low = node.lower()
    if re.search(r"koper|bonifika|markovec|porporela|15\.? ?maja|istrska", low):
        area = "koper"
    elif re.search(r"razdrto|nanos", low):
        area = "razdrto"
    elif re.search(r"meblo|kromberk|nova gorica|ilmest", low):
        area = "kromberk"
    else:
        area = "other"
    if re.search(r"\b(SE|MFE|SFE)\b|_SFE ", node):
        kind = "solar plant"
    elif re.search(r"MHE|Mikro HE", node):
        kind = "small hydro plant"
    elif "SPTE" in node:
        kind = "cogeneration unit"
    else:
        kind = "consumer"
    m = re.match(r"(R?TP .+?)_", node)
    if m:   # 'TP Razdrto vas (748)' and 'TP Razdrto vas 80' -> 'TP Razdrto vas'
        kind = "meter at a transformer station" if kind == "consumer" else kind
        name = re.sub(r"\s*(\(\d+\)|\b(12|80))$", "", m.group(1))
        sid = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    else:
        name, sid = f"{AREAS[area][0]}: single connections", f"{area}_single"
    label, lat, lon = AREAS[area]
    out = {"station_id": sid, "station_name": name, "area": label, "connection": kind, "coord_source": "approximate (settlement)"}
    if lat is not None:
        out.update(lat=lat, lon=lon)
    return out


def parse_meter(records: list[dict], k: int) -> tuple[pd.DataFrame, list[dict]]:
    df = pd.DataFrame(records)
    ts = pd.to_datetime(df["stamp"], unit="s", utc=True)
    site = classify(str(df["node_id"].iloc[0]))
    n = df.dropna(subset=["pc"])["stamp"].drop_duplicates().sort_values().diff().median()
    freq = {900.0: "15min", 3600.0: "1h"}.get(n, "irregular")
    frames, meta = [], []
    for col, (var, unit) in {**ENERGY, **ELECTRIC}.items():
        if col not in df:
            continue
        s = pd.DataFrame({"timestamp": ts, "value": pd.to_numeric(df[col], errors="coerce")}).dropna()
        s = s.drop_duplicates("timestamp", keep="last")
        if s.empty:
            continue
        sid = f"sunseed:meter:{k}:{var}"
        s.insert(0, "series_id", sid)
        frames.append(s)
        meta.append({"series_id": sid, "domain": DOMAIN, "dataset": "smart meters", **site, "meter": k,
                     "variable": var, "unit": unit, "freq": freq,
                     "label": f"meter {k}, {site['connection']}, {site['area']}",
                     "timestamp_means": "end of the metering interval" if col in ENERGY else "time of reading"})
    return pd.concat(frames, ignore_index=True), meta


def parse_weather(lines) -> tuple[pd.DataFrame, list[dict]]:
    rows: dict[str, dict[int, float]] = {v[0]: {} for v in WEATHER.values()}
    for line in lines:
        if not line.strip():
            continue
        js = json.loads(line)
        if js.get("flags", {}).get("units", "us") != "us":
            raise ValueError("expected US units")
        for h in js.get("hourly", {}).get("data", []):
            for key, (var, _, conv) in WEATHER.items():
                if h.get(key) is not None:
                    rows[var][h["time"]] = conv(h[key])
    frames, meta = [], []
    for var, unit, _ in WEATHER.values():
        if not rows[var]:
            continue
        sid = f"sunseed:weather:nova_gorica:{var}"
        s = pd.DataFrame({"timestamp": pd.to_datetime(list(rows[var]), unit="s", utc=True),
                          "value": [round(x, 4) for x in rows[var].values()]})
        s.insert(0, "series_id", sid)
        frames.append(s)
        meta.append({"series_id": sid, "domain": "meteo", "dataset": "weather (Dark Sky)", **WEATHER_SITE,
                     "variable": var, "unit": unit, "freq": "1h", "operator": "Dark Sky (interpolated observations)"})
    return pd.concat(frames, ignore_index=True), meta


def _meter_files(src: Path) -> list[tuple[int, Path]]:
    return sorted((int(m.group(1)), f) for f in (src / "smartmeters").glob("N*.json")
                  if (m := re.fullmatch(r"N(\d+)\.json", f.name)))


def run(args):
    src, what = Path(args.src), set(args.what.split(","))
    if not src.is_dir():
        raise SystemExit(f"{src} not found: SUNSEED is a local archive, see --src")
    if "meters" in what:
        files, nodes = _meter_files(src), []
        for a in range(0, len(files), PER_CHUNK):
            part = files[a:a + PER_CHUNK]
            name = f"meters_{part[0][0]:03d}_{part[-1][0]:03d}"
            if already_done(NAME, name) and not args.force:
                continue
            frames, meta = [], []
            for k, f in part:
                rec = json.loads(f.read_text(encoding="utf-8"))
                df, m = parse_meter(rec, k)
                frames.append(df)
                meta += m
                nodes.append({"meter": k, "file": f.name, "node_id": rec[0]["node_id"]})
            save_frame(pd.concat(frames, ignore_index=True), NAME, name)
            write_series_meta(NAME, meta)
        if nodes:
            path = DATA_DIR / "private" / "sunseed_nodes.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            new = pd.DataFrame(nodes)
            if path.exists():
                new = pd.concat([pd.read_csv(path), new]).drop_duplicates("meter", keep="last")
            new.sort_values("meter").to_csv(path, index=False)
    if "weather" in what and (args.force or not already_done(NAME, "weather_nova_gorica")):
        with (src / "weather" / "data.json").open(encoding="utf-8") as h:
            df, meta = parse_weather(h)
        save_frame(df, NAME, "weather_nova_gorica")
        write_series_meta(NAME, meta)
