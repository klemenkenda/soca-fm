"""Elektro Primorska load data from the SUNSEED project archive, and Dark Sky weather. Local files.

EU FP7 project SUNSEED (619437, 2014-02 → 2017). The distribution company Elektro Primorska
owns the load data (stated by K. Kenda, 2026-12-19). There is no public download: the importer
reads the copies on sentinel. Set 2 is described in an unpublished paper draft (DRAFT below);
the rest was derived from the data. Two load data sets:

1. ``meters``: 419 smart meters, 2016-04-06 → 2017-04-05 (``--src`` or SUNSEED_DIR)
   Koper 228, Kromberk / Nova Gorica (Meblo industrial zone) 80, Razdrto 70, place not given 41.
   Most likely part of the SUNSEED field trial: the dates fall in the project's last phase, and
   the project plan lists a "Feeder Meblo" with about 70 measurement points (about 900 in all).

   smartmeters/N<k>.json   one JSON list per meter
        stamp     Unix time (UTC), END of the metering interval
        pc, pg    active energy consumed / generated in the interval, Wh
        qc, qg    reactive energy consumed / generated in the interval, varh
        v1-3, i1-3  phase voltage (V) and current (A) as read at the meter
   * energy unit: pc / (3-phase V·I) = 0.25 for directly connected meters, i.e. Wh per 15 min
     (27 meters report hourly: Wh per hour). For meters behind instrument transformers V and I
     are secondary-side values (59 V, or currents far too small for the energy), kept as read.
   * clock: the solar plants' generation is centred on 11.2 UTC, as expected for UTC
     interval-end stamps at 13.7° E (solar noon 11.1 UTC).

2. ``history``: 30 load columns, 15 min, 2011-02-08 → 2015-02-01 (``--history-src`` or
   SUNSEED_HISTORY), in lotOfFeatures.csv, the feature table of the "Sunseed Learning Curves"
   notebook (Sensors 2019 paper).
   * DRAFT: "Draft_2017_12_08.KK.docx" (the authors' paper archive, Energy forecast), sections
     Use case and Data description, figures 7-8, table 2. It names four of our meter numbers, and its
     means and standard deviations equal ours for 2013-01-07 → 2013-01-20: the same data.
   * place: SUNSEED test field Kromberk, the industrial zone (Meblo) fed by the 110/20 kV substation
     Gorica through two feeders: 10 transformer stations, industrial consumers. h17 is the feeder
     total at the substation, h21 the transformer station Kotlarna. The draft's map does not say
     which point is which meter, so all meters share the position of the zone.
     Independent support: weather columns = ARSO Bilje; load drops on Slovenian-only holidays.
   * about 20 columns are meters; the other nodes were calculated from them along the grid (draft).
   * clock: loads are in CET all year (UTC+1, no summer time): daily profiles jump by one hour
     at every clock change and run 60 min ahead of similar meters of set 1 in UTC. The weather
     columns are in local time instead; they are ARSO's and not imported. Whether a stamp marks
     the start or the end of the interval is unknown.
   * unit: kW (draft, table 2; its figure 8 labels the same numbers kWh). Check: h17 averages 632 in
     2014, the Kromberk meters of set 1 about 670 kW in 2016-17; kWh per 15 min would be 4x that.
   * structure: a metering tree (TREE below; parent = sum of children). Four columns copy another
     one and are skipped (COPIES), which leaves 26 meters. Lag and rolling columns are skipped.
   * zeros: leading zeros (meter not yet reporting) are dropped; runs of zeros of 30 days or more,
     e.g. six meters 2011-10-22 → 2012-01-25, get quality_flag="suspect". Parents contain their
     children's zeros. The table has no empty cells, so shorter gaps may have been filled.
   * the total roughly triples from 2012 to 2013, partly because more meters report.
   * further reading, not found: SUNSEED deliverable D4.2.1 (Kažič et al., 2015; COBISS 29471015).
   * same industrial zone as the Kromberk meters of set 1, but no meter-to-meter link: its numbers
     occur in none of the 419 node names, and weekly profiles give no clear match.

3. ``weather``: weather/data.json, one Dark Sky "time machine" answer per line (US units),
   hourly 2014-01 → 2017-10 for Nova Gorica (45.9547 N, 13.6648 E), interpolated from weather
   stations. Daily maxima are 2.6 °C below ARSO Bilje (r = 0.993): prefer ARSO where possible.

Privacy: the original node names hold customer names and meter serial numbers. Series carry a
neutral id (file number or column position), the area or transformer station and the kind of
connection only; the original names go to ``<DATA_DIR>/private/``, which no dashboard serves.
Positions are the settlement's, not the meter's (``coord_source`` says so).
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import pandas as pd

from .chunks import Chunk, run_chunks
from .common import DATA_DIR, write_series_meta
from .contract import Alias, Connector, Opt, Options, Product
from .meta import SeriesMeta, validate_record
from .meta import period as meta_period
from .timeutil import cet_to_utc

NAME = "sunseed"
DOMAIN = "energy"
DESCRIPTION = "Elektro Primorska load (SUNSEED): 419 smart meters 2016-17, 26 meters 2011-15; weather Nova Gorica"
AUTH = None
PROVENANCE = dict(
    publisher="Elektro Primorska d.d. (load data), via the SUNSEED project (EU FP7 grant 619437); "
    "weather: Dark Sky (Apple), API closed in 2023",
    landing="https://cordis.europa.eu/project/id/619437",
    endpoints=["local copy on sentinel (project archive, not public)"],
    licence="no licence text with the data; publication on the dashboard approved by K. Kenda (2026-12-19)",
    licence_url="https://cordis.europa.eu/project/id/619437",
    attribution="Elektro Primorska and the SUNSEED project (EU FP7 619437); weather powered by Dark Sky",
    notes="Owner stated by K. Kenda. Meters 2016-17: most likely the SUNSEED field trial (inferred from dates, places "
    "and the project plan). Load 2011-15: Kromberk test field, kW (from an unpublished paper draft of 2017). "
    "Customer names and meter serials are kept out of the series. Details: D-022.",
    watch=[
        "no licence stated: clear with Elektro Primorska before redistributing the load data",
        "Dark Sky terms restricted redistribution of API data: check before redistributing the weather series",
    ],
    checked="2026-12-19",
)

PER_CHUNK = 40
KNOWN_METERS = 419  # N1.json ... N419.json on sentinel (2026-12-20): the plan when the archive is not at hand
# history: meter number = position among the id columns of the file (1-30)
COPIES = {11: 10, 15: 14, 20: 19, 23: 22}  # column -> identical column that is kept
TREE = {17: (18, 22), 18: (19, 26), 21: (7, 24, 25), 24: (28, 29), 26: (2, 5), 27: (4, 9), 29: (3, 12)}
LONG_ZERO = 30 * 96  # 30 days of 15-min zeros -> suspect
HISTORY_SITE = {
    "station_id": "history_nova_gorica",
    "station_name": "Kromberk test field (2011–2015)",
    "area": "Kromberk (Nova Gorica)",
    "lat": 45.9548,
    "lon": 13.6680,
    "coord_source": "approximate (centre of the industrial zone, OpenStreetMap)",
}
HISTORY_LABEL = {17: "Gorica substation feeder", 21: "transformer station Kotlarna"}  # named in the draft
ENERGY = {
    "pc": ("active_energy_consumed_wh", "Wh"),
    "pg": ("active_energy_generated_wh", "Wh"),
    "qc": ("reactive_energy_consumed_varh", "varh"),
    "qg": ("reactive_energy_generated_varh", "varh"),
}
ELECTRIC = {
    **{f"v{k}": (f"voltage_l{k}_v", "V") for k in (1, 2, 3)},
    **{f"i{k}": (f"current_l{k}_a", "A") for k in (1, 2, 3)},
}
AREAS = {
    "kromberk": ("Kromberk (Nova Gorica)", 45.9547, 13.6648),
    "koper": ("Koper", 45.5469, 13.7294),
    "razdrto": ("Razdrto", 45.7574, 14.0606),
    "other": ("western Slovenia, place not given", None, None),
}
WEATHER_SITE = {
    "station_id": "weather_nova_gorica",
    "station_name": "Nova Gorica (Dark Sky)",
    "lat": 45.95472,
    "lon": 13.664836,
}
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

# Three one-off imports of local files. Nothing is fetched; a file that is on disk is not read again.
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("meters", mode="import"), Product("history", mode="import"), Product("weather", mode="import")],
    options=[
        Opt(
            "--src",
            default=os.environ.get("SUNSEED_DIR"),
            help="folder of the SUNSEED archive (smartmeters/, weather/); default SUNSEED_DIR",
        ),
        Opt(
            "--history-src",
            default=os.environ.get("SUNSEED_HISTORY"),
            help="lotOfFeatures.csv of the 2011-2015 load; default SUNSEED_HISTORY",
        ),
    ],
    aliases=[Alias("--what", to="product")],
    default=("meters", "history", "weather"),
)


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
    if m:  # 'TP Razdrto vas (748)' and 'TP Razdrto vas 80' -> 'TP Razdrto vas'
        kind = "meter at a transformer station" if kind == "consumer" else kind
        name = re.sub(r"\s*(\(\d+\)|\b(12|80))$", "", m.group(1))
        sid = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    else:
        name, sid = f"{AREAS[area][0]}: single connections", f"{area}_single"
    label, lat, lon = AREAS[area]
    out = {
        "station_id": sid,
        "station_name": name,
        "area": label,
        "connection": kind,
        "coord_source": "approximate (settlement)",
    }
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
        meta.append(
            SeriesMeta(
                sid,
                domain=DOMAIN,
                station_id=site["station_id"],
                station_name=site["station_name"],
                variable=var,
                unit=unit,
                period=meta_period(freq),
                time_label="period_end" if col in ENERGY else "instant",
                time_source="feed",
                lat=site.get("lat"),
                lon=site.get("lon"),
                coord_source=site["coord_source"],
                extra={
                    "dataset": "smart meters",
                    "area": site["area"],
                    "connection": site["connection"],
                    "meter": k,
                    "freq": freq,
                    "label": f"meter {k}, {site['connection']}, {site['area']}",
                    "timestamp_means": "end of the metering interval" if col in ENERGY else "time of reading",
                },
            ).record()
        )
    return pd.concat(frames, ignore_index=True), meta


def parse_history(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Wide 2011-2015 table (first column = time in CET, id* columns = load) -> tidy frame + metadata."""
    ts = cet_to_utc(pd.DatetimeIndex(pd.to_datetime(df.iloc[:, 0])))  # fixed UTC+1 all year, no summer time
    cols = [c for c in df.columns if re.fullmatch(r"id\d+", c)]
    frames, meta = [], []
    for k, col in enumerate(cols, 1):
        if k in COPIES:
            continue
        v = pd.Series(pd.to_numeric(df[col], errors="coerce").to_numpy())
        run = v.groupby((v != v.shift()).cumsum()).transform("size")
        s = pd.DataFrame({"timestamp": ts, "value": v, "quality_flag": None})
        s.loc[(v == 0) & (run >= LONG_ZERO), "quality_flag"] = "suspect"
        s = s[(v.fillna(0) != 0).cummax()].dropna(subset=["value"])  # drop leading zeros
        if s.empty:
            continue
        sid = f"sunseed:history:{k}:active_power_kw"
        s.insert(0, "series_id", sid)
        frames.append(s)
        meta.append(
            SeriesMeta(
                sid,
                domain=DOMAIN,
                station_id=HISTORY_SITE["station_id"],
                station_name=HISTORY_SITE["station_name"],
                variable="active_power_kw",
                unit="kW",
                period=meta_period("15min"),
                time_source="feed",
                lat=HISTORY_SITE["lat"],
                lon=HISTORY_SITE["lon"],
                coord_source=HISTORY_SITE["coord_source"],
                extra={
                    "dataset": "load 2011–2015",
                    "area": HISTORY_SITE["area"],
                    "meter": f"h{k}",
                    "unit_note": "from a 2017 paper draft",
                    "freq": "15min",
                    "connection": "sum of other meters" if k in TREE else "meter",
                    "sum_of": [f"h{c}" for c in TREE.get(k, ())],
                    "label": f"{HISTORY_LABEL[k]}, h{k}, Kromberk" if k in HISTORY_LABEL else f"meter h{k}, Kromberk",
                },
            ).record()
        )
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
        s = pd.DataFrame(
            {
                "timestamp": pd.to_datetime(list(rows[var]), unit="s", utc=True),
                "value": [round(x, 4) for x in rows[var].values()],
            }
        )
        s.insert(0, "series_id", sid)
        frames.append(s)
        meta.append(
            SeriesMeta(
                sid,
                domain="meteo",
                station_id=WEATHER_SITE["station_id"],
                station_name=WEATHER_SITE["station_name"],
                variable=var,
                unit=unit,
                period=meta_period("1h"),
                time_source="feed",
                lat=WEATHER_SITE["lat"],
                lon=WEATHER_SITE["lon"],
                extra={
                    "dataset": "weather (Dark Sky)",
                    "freq": "1h",
                    "operator": "Dark Sky (interpolated observations)",
                },
            ).record()
        )
    return pd.concat(frames, ignore_index=True), meta


def _meter_files(src: Path) -> list[tuple[int, Path]]:
    return sorted(
        (int(m.group(1)), f)
        for f in (src / "smartmeters").glob("N*.json")
        if (m := re.fullmatch(r"N(\d+)\.json", f.name))
    )


def plan(product: str, opts: Options) -> list[Chunk]:
    """``history_2011_2015``, ``weather_nova_gorica``, or ``meters_<first>_<last>`` for each group of
    ``PER_CHUNK`` meter files. The files are read from ``--src``; without the archive at hand the
    meters are numbered 1 to ``KNOWN_METERS``, as on sentinel."""
    if product == "history":
        return [Chunk("history_2011_2015")]
    if product == "weather":
        return [Chunk("weather_nova_gorica")]
    src = Path(opts.get("src") or "")
    files = _meter_files(src) if opts.get("src") and src.is_dir() else [(k, None) for k in range(1, KNOWN_METERS + 1)]
    return [
        Chunk(f"meters_{part[0][0]:03d}_{part[-1][0]:03d}", item=part)
        for part in (files[a : a + PER_CHUNK] for a in range(0, len(files), PER_CHUNK))
    ]


def run(product: str, opts: Options) -> list[str]:
    if not opts.dry_run:
        if product in ("meters", "weather") and not opts.src:
            raise SystemExit("SUNSEED is a local archive: say where it is with --src (or SUNSEED_DIR)")
        if product == "history" and not opts.history_src:
            raise SystemExit(
                "the 2011-2015 history is a local file: say where it is with --history-src (or SUNSEED_HISTORY)"
            )
        if product in ("meters", "weather") and not Path(opts.src).is_dir():
            raise SystemExit(f"{opts.src} not found: SUNSEED is a local archive, see --src")
    src = Path(opts.src or ".")
    found: dict[str, list[dict]] = {}  # series metadata of the chunk being stored
    nodes: list[dict] = []  # meter number -> file, node name (kept private)
    columns: list[str] = []  # the id columns of the history file (kept private)

    def fetch_meters(c: Chunk):
        frames, meta = [], []
        for k, f in c.item:
            rec = json.loads(f.read_text(encoding="utf-8"))
            df, m = parse_meter(rec, k)
            frames.append(df)
            meta += m
            nodes.append({"meter": k, "file": f.name, "node_id": rec[0]["node_id"]})
        found[c.name] = meta
        return pd.concat(frames, ignore_index=True)

    def fetch_history(c: Chunk):
        df = pd.read_csv(
            opts.history_src, usecols=lambda col: col.startswith("Unnamed") or re.fullmatch(r"id\d+", col) is not None
        )
        columns[:] = list(df.columns[1:])
        out, found[c.name] = parse_history(df)
        return out

    def fetch_weather(c: Chunk):
        with (src / "weather" / "data.json").open(encoding="utf-8") as h:
            df, found[c.name] = parse_weather(h)
        return df

    def after(c: Chunk, df):
        write_series_meta(NAME, [validate_record(r) for r in found.pop(c.name)])

    names = run_chunks(
        NAME,
        plan(product, opts),
        {"meters": fetch_meters, "history": fetch_history, "weather": fetch_weather}[product],
        opts,
        after=after,
    )
    if product == "meters" and nodes:
        path = DATA_DIR / "private" / "sunseed_nodes.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        new = pd.DataFrame(nodes)
        if path.exists():
            new = pd.concat([pd.read_csv(path), new]).drop_duplicates("meter", keep="last")
        new.sort_values("meter").to_csv(path, index=False)
    if product == "history" and names:
        priv = DATA_DIR / "private" / "sunseed_history_columns.csv"
        priv.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            {
                "meter": [f"h{k}" for k in range(1, len(columns) + 1)],
                "column": columns,
                "copy_of": [f"h{COPIES[k]}" if k in COPIES else "" for k in range(1, len(columns) + 1)],
            }
        ).to_csv(priv, index=False)
    return names
