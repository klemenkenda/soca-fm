"""Legacy IJS crawls on atena.ijs.si: Slovenian series from 2014 and 2019-20 (D-025).

atena.ijs.si keeps raw crawls that IJS projects (NRG4Cast, iot-rapids) made of
public Slovenian feeds. The feeds keep no history, so these copies are the only
record of those periods. Products (``--what``):

  goriva        goriva.si price-change table crawled daily, 2019-01-29 → 2020-09-16
                (iot-rapids; ~238k changes, 535 stations). Stations are matched to
                goriva.si ids and written to raw/goriva/files/legacy/, then the
                ``goriva`` history is rebuilt: series ``goriva:<pk>:<fuel>`` start
                in 2019 instead of 2020-10.
  counters2020  opendata.si/promet counter snapshots (PIC), ~5 min, 2020-06-22 →
                2020-08-21: vehicles/h, speed and gap per lane (570 sites).
  bundle2014    NRG4Cast "traffic_slo" archive, 2014-01-01 → 2014-10-16: DRSC
                counters (5 min, + occupancy), DARS bora wind stations, Bicikelj
                bike-share occupancy, LPT car-park free spaces, DRSC traffic events
                (raw table) and ARSO radar composites (raw GIFs, every 10 min).
  arso2020      ARSO AMP pages, rivers (30 min) and groundwater (hourly / 30 min),
                2020-05-23 → 2020-09-16. Kept apart from ``arso_hydro``.
  miren         NRG4Cast push logs: 18 Miren street lamps (6 min, 2014-04-07 →
                2014-11-16) and the Kromberk counter 0209 after bundle2014 ends.
The Sunseed smart meters on atena are the same data set as the ``sunseed`` module's.

How it works: ``assets/atena_extract.py`` (stdlib only; atena has Python 3.8 and
no pandas) is piped over ssh, de-duplicates on atena and streams back one zip per
chunk into ``raw/atena/files/extract/`` with the source file list (path, size,
mtime). The zips are kept, so the build can be re-run without atena (``--offline``).
ARSO station codes for the 2020 AMP files come from ``assets/arso_amp2020_stations.csv``
(built from ARSO's AMP map pages and hidarhiv menus on 2026-12-19; ARSO blocks sentinel).

Series ids: ``atena:counter:<lane>:<var>`` (lane ids as in ``nap:counter:<lane>``),
``atena:burja:<id>:…``, ``atena:bicikelj:<no>:…``, ``atena:lpt_parking:<id>:…``,
``atena:arso_amp:<surface|ground>:<sifra>:…``, ``atena:miren_lamp:<lamp>:…``.

Time (D-004), each checked against an independent clock:
  * burja, bicikelj, parking: epoch seconds (UTC) of the feed entries.
  * DRSC counters 2014: the feed's epochs are 1 h (winter) / 2 h (summer) early, the
    local offset was subtracted twice; corrected per snapshot from the feed's own local
    time stamp (``_drsc_shift``). Morning traffic then rises at the same local hour in
    July 2014 and July 2020.
  * opendata.si 2020 counters: ``ModifiedTime`` of the counter content (UTC).
  * ARSO AMP: wall clock read as CET and labelled +00:00 by the crawler; -1 h.
  * goriva: Ljubljana wall clock (the crawler's 'Z' is wrong); daily value = price
    in effect at 03:00, as in the stefanb history.
  * Miren lamps: Ljubljana local time (lamps switch at local dusk/dawn all year).
  * Kromberk in the Miren logs: Ljubljana local time as well (r = 0.9995 against DRSC
    lane 0209-11).
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import io
import json
import logging
import os
import re
import shlex
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from .common import (get_session, record_retrieval, save_frame, save_raw, sha256_file, source_dir,
                     write_series_meta)

NAME = "atena"
DOMAIN = "mixed"
DESCRIPTION = ("Legacy IJS crawls on atena.ijs.si: goriva.si 2019-20 (into goriva), traffic counters 2014 "
               "and 2020, bora wind, Bicikelj, LPT parking, ARSO AMP 2020, Miren street lamps")
AUTH = "ssh key for atena.ijs.si (SOCA_FM_ATENA_HOST, default klemenk@atena.ijs.si)"
PROVENANCE = dict(
    publisher="Jožef Stefan Institute crawl archive on atena.ijs.si (NRG4CAST and iot-rapids crawlers) holding "
              "copies of: goriva.si (fuel prices); Prometno-informacijski center za državne ceste: DRSC and DARS "
              "(traffic counters, events, bora wind) via opendata.si; Bicikelj; JP LPT (Ljubljana car parks); "
              "ARSO (hydrology, radar); Miren street lighting pushed to the NRG4CAST platform",
    landing="https://nrg4cast.ijs.si",
    endpoints=["ssh://atena.ijs.si/mnt/data/services/iot-rapids/src/data/",
               "ssh://atena.ijs.si/mnt/data/backup/atena/NRG4Cast/data/traffic_slo/",
               "ssh://atena.ijs.si/mnt/data/backup/atena/NRG4Cast/www/logs/",
               "https://www.arso.gov.si/vode/podatki/amp/Ht_30.html",
               "https://www.arso.gov.si/vode/podatki/podzem_vode_amp/podt_30.html",
               "https://vode.arso.gov.si/hidarhiv/pod_arhiv_tab.php"],
    licence="per product: ARSO hydrology and radar: free re-use with attribution 'Vir: ARSO'; goriva.si, "
            "PIC/DRSC/DARS (opendata.si), Bicikelj and LPT feeds: no licence stated (public web feeds; "
            "research use with attribution); Miren lighting: NRG4CAST project data",
    licence_short="per product (ARSO: attribution; feeds: not stated)",
    licence_url="https://podatki.gov.si/dataset/hidroloski-monitoring-podzemnih-voda-meritve-gladine-podzemne-vode",
    attribution="Vir: ARSO; Cene naftnih derivatov, goriva.si; Prometno-informacijski center za državne ceste "
                "(DRSC/DARS); Bicikelj; JP LPT d.o.o.; NRG4CAST (EU FP7 grant 600074); crawled by the Jožef "
                "Stefan Institute",
    citations=["NRG4CAST, EU FP7 grant 600074, https://cordis.europa.eu/project/id/600074"],
    products={
        "goriva": "goriva.si price-change table, iot-rapids crawler, 2019-01-29 → 2020-09-16; merged into goriva",
        "counters2020": "opendata.si/promet counters (PIC 'stevci'), iot-rapids, ~5 min, 2020-06-22 → 2020-08-21",
        "bundle2014": "NRG4CAST traffic_slo archive, 2014-01-01 → 2014-10-16: DRSC counters, DARS bora wind, "
                      "Bicikelj, LPT parking, DRSC events, ARSO radar images",
        "arso2020": "ARSO AMP pages (rivers, groundwater), iot-rapids, 30 min, 2020-05-23 → 2020-09-16",
        "miren": "Miren street lamps and DRSC counter 0209 Kromberk pushed to the NRG4CAST platform, 2014",
    },
    notes="Extracted read-only from atena over ssh; the per-chunk zips under raw/atena/files/extract keep the "
          "source file list (path, bytes, mtime) and MANIFEST.jsonl the commands. goriva.si crawl: 2,101 of "
          "~240k change ids missing (44 gaps). Counter lane ids equal the live NAP ids (nap:counter:<lane>).",
    watch=["goriva.si, PIC/DRSC/DARS, Bicikelj and LPT: no licence stated"],
    checked="2026-12-19",
)

HOST = os.environ.get("SOCA_FM_ATENA_HOST", "klemenk@atena.ijs.si")
SSH = os.environ.get("SOCA_FM_SSH", "ssh")
ASSETS = Path(__file__).with_name("assets")
REMOTE_SCRIPT = ASSETS / "atena_extract.py"
AMP_STATIONS = ASSETS / "arso_amp2020_stations.csv"
LOCAL_TZ = "Europe/Ljubljana"
MONTHS_2014 = [f"2014-{m:02d}" for m in range(1, 11)]
BUNDLE_TYPES = ["traffic", "burja", "bicikelj", "parkings", "events", "weather"]
WHAT = ["goriva", "counters2020", "bundle2014", "arso2020", "miren"]
log = logging.getLogger(__name__)

COUNTER_VARS = {"veh_per_h": "vehicles/h", "speed_kmh": "km/h", "gap_s": "s", "occupancy_x10": "0.1 %"}


# --------------------------------------------------------------------------- #
# fetching (ssh)
# --------------------------------------------------------------------------- #
def _extract_dir() -> Path:
    d = source_dir(NAME) / "files" / "extract"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _host_name() -> str:
    return HOST.split("@")[-1]


def fetch(name: str, cmd: list[str], refetch: bool = False, offline: bool = False) -> Path | None:
    """Run the extractor on atena and keep its zip as raw/atena/files/extract/<name>.zip."""
    dest = _extract_dir() / f"{name}.zip"
    if dest.exists() and not refetch:
        return dest
    if offline:
        log.warning("[atena] %s: no extract and --offline", name)
        return None
    remote = "python3 - " + " ".join(shlex.quote(c) for c in cmd)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    t0 = dt.datetime.now(dt.timezone.utc)
    with open(tmp, "wb") as fh:
        r = subprocess.run([SSH, "-o", "BatchMode=yes", HOST, remote], input=REMOTE_SCRIPT.read_bytes(),
                           stdout=fh, stderr=subprocess.PIPE, timeout=6 * 3600)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"atena {cmd}: exit {r.returncode}: {r.stderr.decode(errors='replace')[-800:]}")
    stats = json.loads(zipfile.ZipFile(tmp).read("stats.json"))   # also proves the zip is complete
    tmp.replace(dest)
    entry = {"chunk": dest.name, "fetched_at": t0.strftime("%Y-%m-%dT%H:%M:%SZ"), "host": _host_name(),
             "command": remote, "bytes": dest.stat().st_size, "sha256": sha256_file(dest),
             "source_files": stats.get("source_files", [])}
    with (_extract_dir() / "MANIFEST.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    record_retrieval(NAME, dest, chunk=dest.name, kind="download",   # D-021
                     request={"api": "ssh", "host": _host_name(), "command": remote},
                     source_files=stats.get("source_files"))
    log.info("[atena] fetched %s (%.1f MB)", dest.name, dest.stat().st_size / 1e6)
    return dest


def _fetch_many(jobs: list[tuple[str, list[str]]], args) -> dict[str, Path | None]:
    def one(j):
        try:
            return j[0], fetch(j[0], j[1], args.refetch, args.offline)
        except Exception as e:   # one bad chunk must not stop the rest
            log.error("[atena] %s failed: %s", j[0], e)
            return j[0], None
    with ThreadPoolExecutor(max(1, args.workers)) as ex:
        return dict(ex.map(one, jobs))


def _zip(path: Path) -> zipfile.ZipFile:
    return zipfile.ZipFile(path)


def _stats(path: Path) -> dict:
    return json.loads(_zip(path).read("stats.json"))


def _meta(path: Path) -> list[dict]:
    z = _zip(path)
    if "meta.jsonl" not in z.namelist():
        return []
    return [json.loads(x) for x in z.read("meta.jsonl").decode("utf-8").splitlines() if x.strip()]


def _csv(path: Path, **kw) -> pd.DataFrame:
    with _zip(path).open("data.csv") as fh:
        return pd.read_csv(fh, **kw)


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _slug(s: str) -> str:
    s = re.sub(r"\s+", " ", str(s)).strip().lower()
    return re.sub(r"[^0-9a-zčšžćđ]+", "_", s).strip("_")


def _local_to_utc(t: pd.Series) -> pd.Series:
    """Naive Ljubljana wall-clock times -> UTC (DST fall-back hour ambiguous -> NaT)."""
    return (t.dt.tz_localize(LOCAL_TZ, ambiguous="NaT", nonexistent="shift_forward")
            .dt.tz_convert("UTC"))


def _drop_seen(df: pd.DataFrame, key: str, seen: dict) -> pd.DataFrame:
    """Drop rows at or before the last time already written for the same key (chunks overlap
    at their edges); update ``seen``."""
    if seen:
        last = df[key].map(seen)
        df = df[last.isna() | (df["timestamp"] > last)]
    if len(df):
        for k, t in df.groupby(key)["timestamp"].max().items():
            if k not in seen or t > seen[k]:
                seen[k] = t
    return df


# --------------------------------------------------------------------------- #
# goriva: legacy change events -> goriva source
# --------------------------------------------------------------------------- #
_BRANDS = r"\b(BS|OMV|MOL|INA|PETROL|SHELL|EKO|LOGO|MERCATOR|AC)\b"


def _norm_addr(s) -> str:
    s = str(s or "").upper()
    s = re.sub(r"\bCESTA\b", "C", s)
    s = re.sub(r"\bULICA\b", "UL", s)
    return re.sub(r"[^0-9A-ZČŠŽĆĐ]+", "", s)


def _norm_name(s) -> str:
    s = re.sub(_BRANDS, " ", str(s or "").upper().replace("\ufffd", ""))
    return re.sub(r"[^0-9A-ZČŠŽĆĐ]+", "", s)


def _sim(a: str, b: str) -> float:
    import difflib
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _house_numbers(s) -> list[str]:
    return re.findall(r"\d+", str(s or ""))


def _same_station(a, b) -> bool:
    """Two legacy rows that describe one station (encoding damage '\ufffd', 'Ložič 1' vs
    'Ložič 1, Hotiza', 'BS INA RADLJE' vs 'BS INA RADLJE OB DRAVI', or the same full name
    on the same street renumbered: 'BS INA LAŠKO' at Celjska cesta 1 / 2)."""
    if (_house_numbers(a.place_address) == _house_numbers(b.place_address)
            and _sim(_norm_name(a.place_name), _norm_name(b.place_name)) >= 0.75):
        return True
    street = lambda s: re.sub(r"\d.*$", "", _norm_addr(s))   # noqa: E731
    return (str(a.place_name).strip().upper() == str(b.place_name).strip().upper()
            and street(a.place_address) == street(b.place_address) != "")


def match_stations(legacy: pd.DataFrame, stations: pd.DataFrame,
                   opened_before: str = "2020-11-01") -> pd.DataFrame:
    """Legacy (place_name, place_address, address) -> goriva.si station pk.

    The 2019-20 table has no station id, only name and address; brands changed since
    (OMV, INA -> MOL), addresses barely. Only stations the git-scraper saw in its first
    month are candidates (a Shell opened in 2024 at a closed MOL's address must not
    match). Pass 1: postcode + street (street alone when the old row has no postcode),
    ties broken by the name without brand words. Two different legacy stations never
    share one pk: the better-named keeps it, the other goes to pass 2: postcode + name
    among the pks still free. Unmatched stations get a stable ``legacy-<hash>`` id.
    """
    st = stations.copy()
    seen = pd.to_datetime(st["first_seen"], utc=True, errors="coerce")
    st = st[seen.isna() | (seen < pd.Timestamp(opened_before, tz="UTC"))].copy()
    st["pk"] = st["pk"].astype(str)
    st["zip"] = st["zip_code"].astype(str).str.extract(r"(\d{4})")[0]
    st["k_street"] = st["address"].map(_norm_addr)
    st["k_name"] = st["name"].map(_norm_name)
    by_addr = st.groupby(["zip", "k_street"])
    by_street = st.groupby("k_street")
    keys = legacy[["place_name", "place_address", "address", "franchise"]].drop_duplicates(
        ["place_name", "place_address", "address"]).reset_index(drop=True)
    zips = [(re.match(r"\s*(\d{4})", str(a or "")) or [None, None])[1] for a in keys["address"]]
    names = keys["place_name"].map(_norm_name)

    def best_by_name(cand, nm):
        sims = cand["k_name"].map(lambda k: _sim(nm, k))
        return cand.loc[sims.idxmax()], float(sims.max())

    pk, how, sim = [None] * len(keys), ["none"] * len(keys), [0.0] * len(keys)
    for i, r in keys.iterrows():   # pass 1: address
        z, street = zips[i], _norm_addr(r.place_address)
        if z and (z, street) in by_addr.groups:
            cand, h = by_addr.get_group((z, street)), "postcode+street"
        elif not z and street in by_street.groups:
            cand, h = by_street.get_group(street), "street"
        else:
            continue
        c, s = best_by_name(cand, names[i])
        pk[i], how[i], sim[i] = c["pk"], h + ("+name" if len(cand) > 1 else ""), s
    keys["station_pk"], keys["match"], keys["name_similarity"] = pk, how, sim

    holder = {}
    for p, g in keys[keys["station_pk"].notna()].groupby("station_pk"):
        best = g["name_similarity"].idxmax()
        holder[p] = best
        for i in g.index:
            if i != best and not _same_station(keys.loc[i], keys.loc[best]):
                keys.loc[i, ["station_pk", "match"]] = [None, "none"]

    for i in keys.index[keys["station_pk"].isna()]:   # pass 2: name within the postcode
        z = zips[i]
        cand = st[st["zip"] == z] if z else st.iloc[0:0]
        if not len(cand):
            continue
        sims = cand["k_name"].map(lambda k: _sim(names[i], k))
        street = _norm_addr(keys.at[i, "place_address"])
        order = sorted(cand.index, key=lambda j: (-sims[j], -_sim(street, cand.at[j, "k_street"])))
        for j in order:
            if sims[j] < 0.85:
                break
            p = cand.at[j, "pk"]
            if p not in holder or _same_station(keys.loc[i], keys.loc[holder[p]]):
                holder.setdefault(p, i)
                keys.loc[i, ["station_pk", "match", "name_similarity"]] = [p, "postcode+name", float(sims[j])]
                break
    lost = keys["station_pk"].isna()
    keys.loc[lost, "station_pk"] = [
        "legacy-" + hashlib.sha1(f"{_norm_name(a)}|{_norm_addr(b)}".encode()).hexdigest()[:8]
        for a, b in zip(keys.loc[lost, "place_name"], keys.loc[lost, "place_address"])]
    return keys


def legacy_events(raw: pd.DataFrame, keys: pd.DataFrame) -> pd.DataFrame:
    """Change events -> stefanb schema (date, station_pk, fuel, price): the daily value is the
    price in effect at 03:00 local; several changes on one day: the last one counts."""
    ev = raw.merge(keys[["place_name", "place_address", "address", "station_pk"]],
                   on=["place_name", "place_address", "address"], how="left")
    t = pd.to_datetime(ev["active_from_local"], errors="coerce")
    ev = ev[t.notna()].copy()
    t = t[t.notna()]
    day = t.dt.normalize()
    ev["date"] = day + pd.to_timedelta(((t - day) > pd.Timedelta(hours=3)).astype(int), unit="D")
    ev["active_from"] = t
    ev = ev.sort_values(["station_pk", "fuel", "date", "active_from", "last_id"])
    ev = ev.drop_duplicates(["station_pk", "fuel", "date"], keep="last")
    return ev[["date", "station_pk", "fuel", "price", "last_id", "active_from_local"]]


def run_goriva(args):
    from . import goriva_si
    p = fetch("goriva_changes_2019_2020", ["goriva"], args.refetch, args.offline)
    if p is None:
        return
    st_ = _stats(p)
    raw = _csv(p, dtype={"fuel": str, "place_name": str, "place_address": str, "address": str})
    sess = get_session()
    stations = goriva_si._hist_csv(sess, "stations.csv", 0.5)
    keys = match_stations(raw, stations)
    ev = legacy_events(raw, keys)
    # the crawl saw changes from the first id on; a few later ids carry older activeFrom dates
    first = raw.loc[raw["last_id"].idxmin(), "active_from_local"][:10]
    crawl_end = max(f["mtime"] for f in st_["source_files"])[:10]
    keys["first_change"] = keys["station_pk"].map(ev.groupby("station_pk")["date"].min())
    counts = keys["match"].str.split(" ").str[0].value_counts().to_dict()
    log.info("[atena] goriva: %d legacy stations → %s; %d daily events", len(keys), counts, len(ev))
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(ev.to_csv(index=False, date_format="%Y-%m-%d").encode("utf-8"))
    save_raw(buf.getvalue(), "goriva", goriva_si.LEGACY_EVENTS)
    save_raw(keys.to_csv(index=False).encode("utf-8"), "goriva", goriva_si.LEGACY_STATIONS)
    save_raw(json.dumps({"crawl_start": first, "crawl_end": crawl_end, "match_counts": counts, **st_},
                        ensure_ascii=False, indent=1, default=str), "goriva", goriva_si.LEGACY_STATS)
    if not args.no_rebuild:
        goriva_si.run_history(sess, goriva_si.LEGACY_START_YEAR)


# --------------------------------------------------------------------------- #
# traffic counters (2014 bundle, 2020 crawl, Kromberk)
# --------------------------------------------------------------------------- #
def _counter_tidy(df: pd.DataFrame) -> pd.DataFrame:
    """Wide (lane_id, timestamp, <vars>, stat) -> tidy, quality_flag = feed status code."""
    vars_ = [v for v in COUNTER_VARS if v in df.columns]
    stat = pd.to_numeric(df["stat"], errors="coerce").round().astype("Int64").astype("string")
    out = []
    for v in vars_:
        ok = df[v].notna()
        out.append(pd.DataFrame({"series_id": "atena:counter:" + df.loc[ok, "lane_id"] + ":" + v,
                                 "timestamp": df.loc[ok, "timestamp"], "value": df.loc[ok, v],
                                 "quality_flag": stat[ok]}))
    return pd.concat(out, ignore_index=True)


def _counter_meta(meta: dict[str, dict], vars_: list[str], period: str) -> list[dict]:
    out = []
    for lane, m in meta.items():
        site = lane.split("-")[0]
        for v in vars_:
            out.append({
                "series_id": f"atena:counter:{lane}:{v}", "domain": "mobility", "dataset": "drsc_counters",
                "station": f"counter-{site}", "station_name": m.get("location") or site,
                "lat": _f(m.get("lat")), "lon": _f(m.get("lon")), "road": m.get("road"),
                "direction": m.get("direction"), "lane": m.get("lane"), "lane_id": lane,
                "region": m.get("region"), "vmax_kmh": m.get("vmax_kmh"), "variable": v,
                "unit": COUNTER_VARS[v], "freq": "5min", "nap_series_id": f"nap:counter:{lane}:{v}",
                "quality_flag_note": "feed status code stevci_stat, as in nap:counter (0-6, not documented)",
                "value_note": {"gap_s": "2014 feed caps at 999.9 (then almost always 0 vehicles)",
                               "veh_per_h": "vehicles in the 5-min interval x 12 (always a multiple of 12)"}.get(v),
                f"in_{period}": True,
                "covariate_type": "past"})
    return out


def run_counters2020(args):
    lst = fetch("promet2020_files", ["promet2020-list"], args.refetch, args.offline)
    if lst is None:
        return
    stems = [Path(f["path"]).name[:-len(".ldjson")] for f in _stats(lst)["source_files"]]
    res = _fetch_many([(f"promet2020/{s}", ["promet2020", s]) for s in stems], args)
    seen, meta = {}, {}
    for s in stems:
        p = res.get(f"promet2020/{s}")
        if p is None:
            continue
        df = _csv(p, dtype={"lane_id": str})
        df["timestamp"] = pd.to_datetime(df["ts_utc"], utc=True)
        df = _drop_seen(df, "lane_id", seen)
        day = dt.date(2020, 1, 1) + dt.timedelta(days=int(s.rsplit("-d", 1)[1]) - 1)
        save_frame(_counter_tidy(df), NAME, f"promet2020_{day:%Y%m%d}")
        for m in _meta(p):
            meta.setdefault(m["lane_id"], {}).update({k: v for k, v in m.items() if v not in (None, "")})
    write_series_meta(NAME, _counter_meta(meta, ["veh_per_h", "speed_kmh", "gap_s"], "2020"))


def _bundle_jobs(types: list[str], months: list[str]):
    return [(f"bundle2014/{m}_{t}", ["bundle2014", m, t]) for m in months for t in types]


def run_bundle2014(args):
    types = [t for t in args.types.split(",") if t]
    months = [m for m in args.months.split(",") if m] if args.months else MONTHS_2014
    res = _fetch_many(_bundle_jobs(types, months), args)

    def parts(t):
        return [(m, res.get(f"bundle2014/{m}_{t}")) for m in months if res.get(f"bundle2014/{m}_{t}")]

    if "traffic" in types:
        seen, meta = {}, {}
        for m, p in parts("traffic"):
            df = _csv(p, dtype={"lane_id": str})
            df["timestamp"] = pd.to_datetime(df["ts_epoch"], unit="s", utc=True)
            df = _drop_seen(df[df["timestamp"] >= pd.Timestamp(m + "-01", tz="UTC") - pd.Timedelta(days=2)],
                            "lane_id", seen)
            for day, part in df.groupby(df["timestamp"].dt.floor("D")):
                save_frame(_counter_tidy(part), NAME, f"drsc2014_{m}_{day:%Y%m%d}")
            for r in _meta(p):
                meta.setdefault(r["lane_id"], {}).update({k: v for k, v in r.items() if v not in (None, "")})
        write_series_meta(NAME, _counter_meta(meta, list(COUNTER_VARS), "2014"))
        save_raw(json.dumps({k: str(v) for k, v in seen.items()}), NAME, "drsc2014_last_timestamp.json")

    if "burja" in types:
        frames, meta = [], {}
        for m, p in parts("burja"):
            df = _csv(p, dtype={"station_id": str})
            df["timestamp"] = pd.to_datetime(df["ts_epoch"], unit="s", utc=True)
            # stations that stopped reporting repeat an old 'updated' (e.g. 2008): drop
            frames.append(df[df["timestamp"] >= pd.Timestamp(m + "-01", tz="UTC") - pd.Timedelta(days=2)])
            meta.update({str(r["station_id"]): r for r in _meta(p)})
        if frames:
            df = pd.concat(frames).drop_duplicates(["station_id", "timestamp"])
            save_frame(pd.DataFrame({"series_id": "atena:burja:" + df["station_id"] + ":wind_speed_kmh",
                                     "timestamp": df["timestamp"], "value": df["veter"]}), NAME, "burja2014")
            write_series_meta(NAME, [
                {"series_id": f"atena:burja:{sid}:wind_speed_kmh", "domain": "meteo", "dataset": "dars_burja",
                 "station": f"burja-{sid}", "station_name": m_.get("name"), "lat": _f(m_.get("lat")),
                 "lon": _f(m_.get("lon")), "variable": "wind_speed_kmh", "unit": "km/h", "freq": "~5min",
                 "value_note": "DARS bora station on the H4/A1 (Vipava valley), feed field 'veter'; km/h "
                               "inferred from magnitudes (2-3 Feb 2014 bora peaks 97-112)",
                 "covariate_type": "past"} for sid, m_ in meta.items() if sid in set(df["station_id"])])

    if "bicikelj" in types:
        seen, meta = {}, {}
        for m, p in parts("bicikelj"):
            df = _csv(p, dtype={"station_id": str})
            df["timestamp"] = pd.to_datetime(df["ts_epoch"], unit="s", utc=True)
            df = _drop_seen(df, "station_id", seen)
            flag = np.where(df["open"].fillna(1) == 0, "closed", np.where(df["valid"] == 0, "invalid", None))
            out = []
            for v in ("bikes_available", "docks_free"):
                out.append(pd.DataFrame({"series_id": "atena:bicikelj:" + df["station_id"] + ":" + v,
                                         "timestamp": df["timestamp"], "value": df[v], "quality_flag": flag}))
            save_frame(pd.concat(out), NAME, f"bicikelj2014_{m}")
            meta.update({str(r["station_id"]): r for r in _meta(p)})
        write_series_meta(NAME, [
            {"series_id": f"atena:bicikelj:{sid}:{v}", "domain": "mobility", "dataset": "bicikelj",
             "station": f"bicikelj-{sid}", "station_name": m_.get("name"), "address": m_.get("address"),
             "lat": _f(m_.get("lat")), "lon": _f(m_.get("lon")), "variable": v, "unit": "count",
             "freq": "1-2min", "covariate_type": "past"}
            for sid, m_ in meta.items() for v in ("bikes_available", "docks_free")])

    if "parkings" in types:
        frames, meta = [], {}
        for m, p in parts("parkings"):
            df = _csv(p, dtype={"lot_id": str})
            df["timestamp"] = pd.to_datetime(df["ts_epoch"], unit="s", utc=True)
            frames.append(df)
            meta.update({str(r["lot_id"]): r for r in _meta(p)})
        if frames:
            df = pd.concat(frames).drop_duplicates(["lot_id", "timestamp"])
            save_frame(pd.DataFrame({"series_id": "atena:lpt_parking:" + df["lot_id"] + ":free_spaces",
                                     "timestamp": df["timestamp"], "value": df["p_kratkotrajniki"]}),
                       NAME, "lpt_parking2014")
            write_series_meta(NAME, [
                {"series_id": f"atena:lpt_parking:{lid}:free_spaces", "domain": "mobility",
                 "dataset": "lpt_parking", "station": f"lpt-{lid}", "station_name": m_.get("name"),
                 "lat": _f(m_.get("lat")), "lon": _f(m_.get("lon")), "capacity": m_.get("capacity"),
                 "operator": m_.get("operator"), "lot_type": m_.get("lot_type"), "variable": "free_spaces",
                 "unit": "spaces", "freq": "~5min",
                 "value_note": "feed field P_kratkotrajniki: free spaces for short-term parking (high at "
                               "night, lowest at midday); the feed is silent 00:00-04:00 local",
                 "covariate_type": "past"} for lid, m_ in meta.items() if lid in set(df["lot_id"])])

    if "events" in types:
        ev = {}
        for m, p in parts("events"):
            for line in _zip(p).read("events.jsonl").decode("utf-8").splitlines():
                e = json.loads(line)
                if e["id"] not in ev or (e.get("updated") or 0) >= (ev[e["id"]].get("updated") or 0):
                    ev[e["id"]] = e
        if ev:
            body = "\n".join(json.dumps(ev[k], ensure_ascii=False) for k in sorted(ev)) + "\n"
            save_raw(gzip.compress(body.encode("utf-8"), mtime=0), NAME, "drsc_events_2014.jsonl.gz")
            log.info("[atena] events 2014: %d distinct events", len(ev))

    if "weather" in types:
        rows = []
        for m, p in parts("weather"):
            for r in _meta(p):
                rows.append({"zip": f"files/extract/bundle2014/{m}_weather.zip",
                             "member": "radar/" + r["input_file"].replace(".srd", "") + ".gif", **r})
        if rows:
            save_raw(pd.DataFrame(rows).to_csv(index=False), NAME, "arso_radar_2014_index.csv")
            log.info("[atena] radar 2014: %d images", len(rows))


# --------------------------------------------------------------------------- #
# ARSO AMP 2020
# --------------------------------------------------------------------------- #
AMP_VARS = {"vodostaj": ("water_level_cm", "cm"), "pretok": ("discharge_m3s", "m3/s"),
            "temperatura vode": ("water_temp_c", "°C"), "temperatura": ("water_temp_c", "°C"),
            "nivo": ("gw_level_rel_surface_cm", "cm"),
            # sea buoys on the AMP pages (same names as arso_hydro)
            "maksimalna višina valov": ("wave_height_max_m", "m"), "višina valov": ("wave_height_m", "m"),
            "vrednost periode valov": ("wave_period_s", "s"), "smer valov": ("wave_dir_deg", "°"),
            "hitrost morskega toka": ("current_speed_cms", "cm/s"), "smer morskega toka": ("current_dir_deg", "°")}


def amp_stations() -> pd.DataFrame:
    """AMP 2020 file stem -> ARSO station code (``assets/arso_amp2020_stations.csv``).

    Built on 2026-12-19 from the station names in ``arso_hydro``'s metadata (hidarhiv
    menus): exact crawler name, else the name with spaces/punctuation ignored, else the
    live AMP map page (Stari trg I, Veliko Širje I, Rožni Vrh I, Kamniška Bistrica). Four
    wells whose 2020 code is not in hidarhiv keep an ``amp-<name>`` id. Karst springs on
    the AMP groundwater page (Krupa, Mošenik, Podroteja, ...) are surface stations at ARSO.
    """
    st = pd.read_csv(AMP_STATIONS, dtype=str)
    st["station_key"] = st["sifra"].fillna("amp-" + st["file_stem"].map(_slug))
    return st


def _arso_hydro_coords() -> dict[str, tuple]:
    """sifra -> (lat, lon, coord_source) from arso_hydro's series metadata, when present."""
    p = source_dir("arso_hydro") / "series.jsonl"
    out = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                m = json.loads(line)
                lat, lon = _f(m.get("lat")), _f(m.get("lon"))
                if lat is not None and lon is not None:
                    out.setdefault(str(m.get("station_id")), (lat, lon, m.get("coord_source")))
    return out


def run_arso2020(args):
    res = _fetch_many([(f"arso2020_{k}", ["arso2020", k]) for k in ("surface", "ground")], args)
    lut = amp_stations().set_index(["kind", "file_stem"])
    coords = _arso_hydro_coords()
    for kind in ("surface", "ground"):
        p = res.get(f"arso2020_{kind}")
        if p is None:
            continue
        df = _csv(p, dtype=str)
        cols = [c for c in df.columns if c not in ("station_file", "ts_raw")]
        stems = df["station_file"].unique()
        missing = [s for s in stems if (kind, s) not in lut.index]
        if missing:
            raise RuntimeError(f"arso2020 {kind}: stations not in {AMP_STATIONS.name}: {missing[:5]}")
        key = {s: lut.loc[(kind, s), "station_key"] for s in stems}
        # crawler: AMP wall clock (CET, D-004) parsed on a UTC host and labelled +00:00
        ts = pd.to_datetime(df["ts_raw"].str[:19], errors="coerce") - pd.Timedelta(hours=1)
        df["timestamp"] = ts.dt.tz_localize("UTC")
        frames, meta = [], []
        for c in cols:
            k = next((k for k in AMP_VARS if c.lower().startswith(k)), None)
            var, unit = AMP_VARS[k] if k else (_slug(c.split("[")[0]), None)
            v = pd.to_numeric(df[c], errors="coerce")
            ok = v.notna() & df["timestamp"].notna()
            if not ok.any():
                continue
            sid = "atena:arso_amp:" + kind + ":" + df.loc[ok, "station_file"].map(key) + ":" + var
            frames.append(pd.DataFrame({"series_id": sid, "timestamp": df.loc[ok, "timestamp"], "value": v[ok]}))
            for s in df.loc[ok, "station_file"].unique():
                r = lut.loc[(kind, s)]
                code = None if pd.isna(r["sifra"]) else r["sifra"]
                lat, lon, csrc = coords.get(code, (None, None, None))
                step = df.loc[ok & (df["station_file"] == s), "timestamp"].sort_values().diff().median()
                meta.append({
                    "series_id": f"atena:arso_amp:{kind}:{key[s]}:{var}", "domain": "hydro",
                    "dataset": f"arso_amp_2020_{kind}", "station": f"arso_amp-{kind}-{key[s]}",
                    "station_name": r["arso_name"] if isinstance(r["arso_name"], str) else r["name"],
                    "water_body": r["water_body"], "arso_sifra": code, "arso_kind": r["arso_kind"],
                    "station_match": r["match"], "lat": lat, "lon": lon, "coord_source": csrc,
                    "kind": f"{kind} water", "variable": var, "unit": unit, "source_column": c,
                    "freq": f"{int(step.total_seconds() // 60)}min" if pd.notna(step) else None,
                    "arso_hydro_station": f"arso:hydro:{r['arso_kind']}:{code}" if code else None,
                    "value_note": ("AMP 'nivo': depth of the water table relative to the ground surface "
                                   "(negative = below), not m a.s.l." if var == "gw_level_rel_surface_cm" else None),
                    "timestamp_note": "AMP wall clock read as CET (UTC+1), shifted to UTC",
                    "covariate_type": "past"})
        out = pd.concat(frames)
        # two crawler file names for one station (Stari Trg I / Stari trg I): keep one value per time
        out = out.drop_duplicates(["series_id", "timestamp"], keep="last")
        save_frame(out, NAME, f"arso_amp2020_{kind}")
        write_series_meta(NAME, meta)
        log.info("[atena] arso2020 %s: %d files, %d series, columns %s", kind, len(stems),
                 out["series_id"].nunique(), cols)


# --------------------------------------------------------------------------- #
# Miren (NRG4Cast logs)
# --------------------------------------------------------------------------- #
LAMP_VARS = {"MeasuredConsumption": ("power_measured_w", "W"), "CalculatedConsumption": ("power_nominal_w", "W"),
             "DimLevelCh1": ("dim_level_ch1_pct", "%"), "DimLevelCh2": ("dim_level_ch2_pct", "%"),
             "ReportAvgValue": ("current_avg_ma", "mA"), "MinValue": ("current_min_ma", "mA"),
             "MaxValue": ("current_max_ma", "mA")}
# The platform puts the lamps near Solkan, ~8 km north of Miren; they stood in Miren (user, 2026-12-19).
MIREN_LAT_LON = (45.8954, 13.6081)   # ARSO station Miren, used for the settlement
KROMBERK_VARS = {"circulation": "veh_per_h", "speed": "speed_kmh", "gap": "gap_s"}


def run_miren(args):
    p = fetch("miren_2014", ["miren"], args.refetch, args.offline)
    if p is None:
        return
    df = _csv(p, dtype=str)
    df = df[df["timestamp_raw"].str.match(r"^20[01]\d-\d\d-\d\dT")]   # a few stamps read '0032-…'
    meta = {m["sensor_id"]: m for m in _meta(p)}
    naive = pd.to_datetime(df["timestamp_raw"].str[:19])
    lamp = df["sensor_id"].str.extract(r"^miren-lamp-(?P<lamp>[\d.]+)-(?P<kind>\w+)$")
    tr = df["sensor_id"].str.extract(r"^miren-traffic-kromberk-(?P<lane>\d{4}-\d{2})-(?P<kind>\w+)$")

    is_l = lamp["kind"].isin(list(LAMP_VARS))
    ts = _local_to_utc(naive[is_l])
    var = lamp.loc[is_l, "kind"].map(lambda k: LAMP_VARS[k][0])
    out = pd.DataFrame({"series_id": "atena:miren_lamp:" + lamp.loc[is_l, "lamp"] + ":" + var,
                        "timestamp": ts, "value": pd.to_numeric(df.loc[is_l, "value"], errors="coerce")})
    save_frame(out.dropna(subset=["timestamp"]), NAME, "miren_lamps_2014")
    mm = []
    for lp, kind in lamp.loc[is_l].drop_duplicates().itertuples(index=False):
        m_ = meta.get(f"miren-lamp-{lp}-{kind}", {})
        var_, unit = LAMP_VARS[kind]
        mm.append({"series_id": f"atena:miren_lamp:{lp}:{var_}", "domain": "energy", "dataset": "miren_lamps",
                   "station": f"miren_lamp-{lp}", "station_name": f"Miren street lamp {lp}",
                   "lat": MIREN_LAT_LON[0], "lon": MIREN_LAT_LON[1],
                   "coord_source": "approximate (settlement)",
                   "source_lat": _f(m_.get("lat")), "source_lon": _f(m_.get("lon")),
                   "coord_note": ("source_lat/source_lon are the platform's values; they point to the Solkan area, "
                                  "but the lamps were in Miren, so all lamps share an approximate position there"),
                   "variable": var_, "unit": unit,
                   "source_field": kind, "source_uom": m_.get("uom"), "freq": "6min",
                   "value_note": ("source labels it kWh, but it behaves as instantaneous power (~46 W at 40 % "
                                  "dimming, 217 mA)" if kind == "MeasuredConsumption" else
                                  "nominal power for the dim level" if kind == "CalculatedConsumption" else None),
                   "timestamp_note": "Ljubljana local time in the logs (lamps switch at local dusk/dawn)",
                   "covariate_type": "past"})
    write_series_meta(NAME, mm)

    is_t = tr["kind"].isin(list(KROMBERK_VARS))
    if is_t.any():
        ts = _local_to_utc(naive[is_t])
        k = pd.DataFrame({"lane_id": tr.loc[is_t, "lane"], "variable": tr.loc[is_t, "kind"].map(KROMBERK_VARS),
                          "timestamp": ts, "value": pd.to_numeric(df.loc[is_t, "value"], errors="coerce")})
        k = k.dropna(subset=["timestamp"])
        # keep only what the 2014 DRSC archive does not already have for these lanes
        last_path = source_dir(NAME) / "files" / "drsc2014_last_timestamp.json"
        last = {kk: pd.Timestamp(v) for kk, v in json.loads(last_path.read_text()).items()} if last_path.exists() \
            else {}
        if not last:
            log.warning("[atena] miren: bundle2014 traffic not built yet; Kromberk kept after 2014-10-16 only")
        end = pd.Timestamp("2014-10-16 09:20", tz="UTC")
        cut = pd.to_datetime(k["lane_id"].map(lambda x: last.get(x, end)), utc=True)
        k = k[k["timestamp"] > cut]
        if len(k):
            save_frame(pd.DataFrame({"series_id": "atena:counter:" + k["lane_id"] + ":" + k["variable"],
                                     "timestamp": k["timestamp"], "value": k["value"]}),
                       NAME, "miren2014_kromberk_counters")
        log.info("[atena] miren: Kromberk %d values after the DRSC archive", len(k))


# --------------------------------------------------------------------------- #
def add_arguments(p):
    p.add_argument("--what", default=",".join(WHAT), help="comma list of " + ", ".join(WHAT))
    p.add_argument("--types", default=",".join(BUNDLE_TYPES), help="bundle2014: " + ", ".join(BUNDLE_TYPES))
    p.add_argument("--months", default=None, help="bundle2014: comma list of YYYY-MM (default 2014-01..10)")
    p.add_argument("--workers", type=int, default=3, help="parallel ssh extractions")
    p.add_argument("--refetch", action="store_true", help="re-run the extraction on atena")
    p.add_argument("--offline", action="store_true", help="build only from extracts already fetched")
    p.add_argument("--no-rebuild", action="store_true", help="goriva: do not rebuild goriva history")


def run(args):
    steps = {"goriva": run_goriva, "counters2020": run_counters2020, "bundle2014": run_bundle2014,
             "arso2020": run_arso2020, "miren": run_miren}
    for what in [w.strip() for w in args.what.split(",") if w.strip()]:
        log.info("[atena] === %s ===", what)
        steps[what](args)
