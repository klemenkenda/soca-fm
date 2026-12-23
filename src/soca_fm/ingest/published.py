"""Published research datasets with Slovenian time series (Zenodo / PANGAEA / S3).

Files are downloaded unchanged to raw/published/files/<key>/ with md5
verification where the repository publishes a checksum (Zenodo). Conversion of
each dataset to the tidy schema is done by per-dataset converters
(``--convert``) once the file layout has been inspected.

Provenance (D-021): every run writes ``provenance/published/records/<key>.json``
with the repository metadata as listed at that time (DOI, version, title,
creators, publication date, licence, record URL), every file with its size,
repository md5 and whether the local copy matched it, and a ready citation.
Each newly downloaded file also gets a retrieval record (common.record_retrieval).

Selection: ``--datasets core`` (default), ``all``, or comma-separated keys.
A dataset with ``members`` is a few tables inside a very large zip: only they are read, in ranges, and only
their rows for Slovenia are kept (``download_members``).

Licences are recorded per dataset; NC-licensed sets are excluded from 'core'.
"""

from __future__ import annotations

import codecs
import csv
import fnmatch
import hashlib
import io
import itertools
import json
import logging
import struct
import time
import zipfile
import zlib
from pathlib import Path

from .chunks import Chunk, run_chunks
from .common import (
    PROVENANCE_DIR,
    RateLimiter,
    get_session,
    record_retrieval,
    save_raw,
    source_dir,
    utcnow_iso,
    write_series_meta,
)
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta
from .meta import period as meta_period
from .textutil import slug
from .timeutil import local_to_utc

NAME = "published"
DOMAIN = "mixed"
DESCRIPTION = (
    "Published SI datasets: groundwater Ljubljana, SLOCLIM, energy, transformers, Telraam, Land Patch Samples, …"
)
AUTH = None
PROVENANCE = dict(
    publisher="Various authors; repositories Zenodo (CERN) and PANGAEA",
    landing="https://zenodo.org/",
    endpoints=["https://zenodo.org/api/records/<id>", "https://doi.pangaea.de/10.1594/PANGAEA.<id>"],
    licence="stated per dataset in its repository record; CC BY 4.0 for all core datasets",
    licence_short="CC BY 4.0 (per dataset)",
    licence_url="https://zenodo.org/",
    attribution="Published datasets, each with its authors and DOI on the page Data and licences",
    checked="2026-12-19",
)

# key -> dict(repo, id, include/exclude globs, licence, core, note)
DATASETS = {
    "gw_ljubljana": dict(
        repo="zenodo",
        id="21789430",
        lic="CC-BY-4.0",
        core=True,
        note="Groundwater levels, 53 piezometers Ljubljansko polje/barje, 2015–2026",
    ),
    "energy_ljubljana": dict(
        repo="zenodo",
        id="7624644",
        lic="CC-BY-4.0",
        core=True,
        note="Hourly electricity/heat/water of office, waterpark, warehouse + 900 kW PV",
    ),
    "stream_transformers": dict(
        repo="zenodo",
        id="20927130",
        lic="CC-BY-4.0",
        core=True,
        note="15-min P/Q of 16 MV/LV transformers, Ajdovščina, 2025",
    ),
    "stream_transformer_params": dict(
        repo="zenodo", id="20927801", lic="CC-BY-4.0", core=True, note="parameters for stream_transformers"
    ),
    "uremovic_sparse": dict(
        repo="zenodo",
        id="17091212",
        lic="CC-BY-4.0",
        core=True,
        note="ARSO weather, DARS motorway counters, ARSO AQ (7z, 2 parts) — ESWA 2025",
    ),
    "hydro_inflows": dict(
        repo="zenodo",
        id="15853524",
        lic="CC-BY-4.0",
        core=True,
        note="daily run-of-river hydropower inflow per country incl. SI, 2020–2071 scenarios",
    ),
    "telraam_nova_gorica": dict(
        repo="zenodo",
        id="21977130",
        lic="CC-BY-4.0",
        core=True,
        note="Telraam traffic, 26 segments, 15-min, 2025-05..2026-04",
    ),
    "telraam_ljubljana": dict(
        repo="zenodo",
        id="20276042",
        lic="CC-BY-4.0",
        core=True,
        note="Telraam traffic Ljubljana 2021 (WeCount), hourly",
    ),
    "household_load": dict(
        repo="zenodo", id="19183126", lic="CC-BY-4.0", core=True, note="one SI household, 15-min electricity 2024–2025"
    ),
    "s5p_grid_si": dict(
        repo="zenodo",
        id="15207219",
        lic="CC-BY-4.0",
        core=True,
        include=["*.csv"],
        note="S5P 1 km yearly AQ grid; model files (*.joblib) excluded",
    ),
    "grqa_rivers": dict(
        repo="zenodo",
        id="15335450",
        lic="CC-BY-4.0",
        core=True,
        include=["GRQA_source_data_v1.4.zip"],
        members=["NO3N", "NH4N", "TN", "TP", "BOD5", "TOC", "TSS"],
        note="GRQA 1.4: water quality of 24 river stations in Slovenia, 1995-2021, reported to the EEA (Waterbase)",
    ),
    "land_patch_samples": dict(
        repo="pangaea",
        id="914271",
        lic="CC-BY-4.0",
        core=True,
        note="Šircelj, Kenda, Koprivec 2020: S2 2017 temporal features, 24 LPIS classes (1.4 GB ARFF)",
    ),
    "sloclim_v2": dict(
        repo="zenodo",
        id="20661640",
        lic="CC-BY-4.0",
        core=True,
        exclude=["*_unc.nc"],
        note="SLOCLIM v2 daily 500 m P/Tmax/Tmin 1950–2024 (~16 GB without uncertainty files)",
    ),
    "sloclim_v2_uncertainty": dict(
        repo="zenodo",
        id="20661640",
        lic="CC-BY-4.0",
        core=False,
        include=["*_unc.nc"],
        note="SLOCLIM v2 uncertainty fields (~14 GB)",
    ),
    "grassland_mowing": dict(
        repo="zenodo",
        id="23801219",
        lic="CC-BY-4.0",
        core=False,
        note="national S2 mowing events 2017–2025 (GeoTIFF, 3.2 GB)",
    ),
    "greendatai_water": dict(
        repo="zenodo",
        id="17650117",
        lic="CC-BY-4.0",
        core=False,
        note="GREEN.DAT.AI smart-water bundle: S2 L2A + ARSO meteo/hydro (4.9 GB)",
    ),
    "pm_exposure_ljubljana": dict(
        repo="zenodo", id="10401258", lic="CC-BY-4.0", core=False, note="1-min personal PM exposure, 18 people, 2020"
    ),
    "ashcroft_rescued_obs": dict(
        repo="pangaea",
        id="887091",
        lic="CC-BY-NC-3.0",
        core=False,
        note="rescued sub-daily SI station obs 1950–1977 (NON-COMMERCIAL)",
    ),
    "eolearn_si2019_sample": dict(
        repo="url",
        lic="unstated (Sinergise)",
        core=False,
        urls=["https://s3.eu-central-1.amazonaws.com/eo-learn.sentinel-hub.com/eopatches_slovenia_2019_sample.zip"],
        note="eo-learn EOPatches Slovenia 2019 sample (10 GB; full set 375 GB in bucket)",
    ),
}
log = logging.getLogger(__name__)

# ``download`` keeps the files of the repositories under raw/published/files/<key>/ (an identical copy is not
# fetched again, so a run goes on where the last one stopped); ``convert`` turns them into tidy series,
# one frame per dataset (``--force`` converts again).
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("download", mode="backfill", chunked=False), Product("convert", mode="import")],
    options=[Opt("--list", action="store_true", help="download: list the datasets and their files/sizes")],
    aliases=[
        Alias("--datasets", to="only"),  # core | all | comma-separated keys (default core)
        Alias("--convert", to="product", value="convert", takes_value=False),
    ],
    default=("download",),
    # the commands of the scheduler's download queue
    downloads=[
        Download("--datasets core", queue="noauth:published"),
        Download("--datasets grassland_mowing,greendatai_water,pm_exposure_ljubljana", queue="noauth:published"),
        Download("--convert --datasets core", queue="noauth:published"),
        Download("--datasets grqa_rivers", queue="noauth:published"),  # D-182
        Download("--convert --datasets grqa_rivers", queue="noauth:published"),
    ],
)


def doi_of(ds: dict) -> str | None:
    """DOI of a dataset in the registry (Zenodo and PANGAEA DOIs follow from the record id)."""
    if ds["repo"] == "zenodo":
        return f"10.5281/zenodo.{ds['id']}"
    if ds["repo"] == "pangaea":
        return f"10.1594/PANGAEA.{ds['id']}"
    return None


def zenodo_record(sess, rid: str) -> tuple[dict, list[dict]]:
    """(record metadata, files) of a Zenodo record, as listed now."""
    r = sess.get(f"https://zenodo.org/api/records/{rid}", timeout=60)
    r.raise_for_status()
    js = r.json()
    m, links = js.get("metadata", {}), js.get("links", {})
    meta = {
        "doi": js.get("doi") or m.get("doi"),
        "concept_doi": js.get("conceptdoi"),
        "title": m.get("title"),
        "creators": [c.get("name") for c in m.get("creators", [])],
        "version": m.get("version"),
        "publication_date": m.get("publication_date"),
        "repository_licence": (m.get("license") or {}).get("id"),
        "record_url": links.get("self_html") or f"https://zenodo.org/records/{rid}",
        "latest_url": links.get("latest_html"),
        "record_modified": js.get("modified"),
    }
    return meta, _zenodo_file_list(js, rid)


def zenodo_files(sess, rid: str) -> list[dict]:
    return zenodo_record(sess, rid)[1]


def _zenodo_file_list(js: dict, rid: str) -> list[dict]:
    out = []
    for f in js.get("files", []):
        out.append(
            {
                "name": f["key"],
                "size": f.get("size"),
                "md5": (f.get("checksum") or "").replace("md5:", "") or None,
                "url": f.get("links", {}).get("self")
                or f"https://zenodo.org/api/records/{rid}/files/{f['key']}/content",
            }
        )
    return out


def pangaea_files(sess, rid: str) -> list[dict]:
    # ?format=textfile redirects to the static data file
    url = f"https://doi.pangaea.de/10.1594/PANGAEA.{rid}?format=textfile"
    r = sess.head(url, allow_redirects=True, timeout=60)
    name = r.url.rsplit("/", 1)[-1].split("?")[0] or f"PANGAEA_{rid}.tab"
    if "format=textfile" in name or not name.strip():
        name = f"PANGAEA_{rid}.tab"
    return [{"name": name, "size": int(r.headers.get("Content-Length", 0)) or None, "md5": None, "url": r.url}]


def pangaea_record(sess, rid: str) -> tuple[dict, list[dict]]:
    files = pangaea_files(sess, rid)
    r = sess.get(f"https://doi.pangaea.de/10.1594/PANGAEA.{rid}?format=citation_text", timeout=60)
    meta = {
        "doi": f"10.1594/PANGAEA.{rid}",
        "record_url": f"https://doi.pangaea.de/10.1594/PANGAEA.{rid}",
        "citation": r.text.strip() if r.ok else None,
    }
    return meta, files


def repository_record(sess, ds: dict) -> tuple[dict, list[dict]]:
    """(metadata, all files) of a registry entry from its repository, as listed now."""
    if ds["repo"] == "zenodo":
        return zenodo_record(sess, ds["id"])
    if ds["repo"] == "pangaea":
        return pangaea_record(sess, ds["id"])
    return (
        {"record_url": ds["urls"][0]},
        [{"name": u.rsplit("/", 1)[-1], "size": None, "md5": None, "url": u} for u in ds["urls"]],
    )


def citations(raw: Path) -> list[str]:
    """How to cite each dataset whose files are in ``raw``, from the records of the repositories beside it."""
    out = []
    for f in sorted((raw.parent / "provenance" / NAME / "records").glob("*.json")):
        text = json.loads(f.read_text(encoding="utf-8")).get("citation_text")
        if text and any((raw / NAME / "files" / f.stem).glob("*")):
            out.append(text)
    return sorted(out)


def citation(meta: dict, ds: dict) -> str:
    """Data citation: Creators (year). Title (version). Repository. https://doi.org/<doi>"""
    if meta.get("citation"):  # PANGAEA formats its own
        return meta["citation"]
    who = "; ".join(meta.get("creators") or []) or "Unknown"
    year = (meta.get("publication_date") or "")[:4] or "n.d."
    ver = f" (version {meta['version']})" if meta.get("version") else ""
    repo = {"zenodo": "Zenodo", "pangaea": "PANGAEA"}.get(ds["repo"], ds["repo"])
    doi = meta.get("doi") or doi_of(ds)
    link = f"https://doi.org/{doi}" if doi else meta.get("record_url", "")
    return f"{who} ({year}). {meta.get('title') or ds.get('note')}{ver} [dataset]. {repo}. {link}"


def write_dataset_record(key: str, ds: dict, meta: dict, files: list[dict], local: dict[str, dict]) -> None:
    """provenance/published/records/<key>.json (one file per dataset: concurrent runs cannot clobber it)."""
    d = PROVENANCE_DIR / NAME / "records"
    d.mkdir(parents=True, exist_ok=True)
    rec = {
        "dataset": key,
        "repo": ds["repo"],
        "record": ds.get("id"),
        "doi": meta.get("doi") or doi_of(ds),
        **meta,
        "licence_registry": ds["lic"],
        "core": ds["core"],
        "description": ds["note"],
        "citation_text": citation(meta, ds),
        "listed_at": utcnow_iso(),
        "files": [
            {**f, "local": f"raw/{NAME}/files/{key}/{f['name'].replace('/', '_')}", **local.get(f["name"], {})}
            for f in files
        ],
    }
    tmp = d / f"{key}.json.part"
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(d / f"{key}.json")


def select(files, ds) -> list[dict]:
    inc, exc = ds.get("include"), ds.get("exclude", [])
    return [
        f
        for f in files
        if (not inc or any(fnmatch.fnmatch(f["name"], p) for p in inc))
        and not any(fnmatch.fnmatch(f["name"], p) for p in exc)
    ]


def download(sess, f: dict, target, key: str = "") -> dict:
    """Fetch one file unless an identical copy exists; returns its local status."""
    if target.exists() and (f["size"] is None or target.stat().st_size == f["size"]):
        if not f["md5"] or _md5(target) == f["md5"]:
            log.info("ok (exists) %s", target.name)
            return {"present": True, "md5_verified": True if f["md5"] else None, "verified_at": utcnow_iso()}
    tmp = target.with_name(target.name + ".part")
    h = hashlib.md5()
    with sess.get(f["url"], stream=True, timeout=600) as r:
        r.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in r.iter_content(1 << 22):
                fh.write(chunk)
                h.update(chunk)
    if f["md5"] and h.hexdigest() != f["md5"]:
        tmp.unlink()
        raise IOError(f"md5 mismatch for {target.name}")
    tmp.replace(target)
    log.info("downloaded %s (%s bytes)%s", target.name, f["size"], " md5 ok" if f["md5"] else "")
    record_retrieval(
        NAME,
        target,
        chunk=f"files/{key}/{target.name}",
        dataset=key,
        repository_md5=f["md5"],
        md5_verified=bool(f["md5"]),
    )
    return {
        "present": True,
        "md5_verified": True if f["md5"] else None,
        "verified_at": utcnow_iso(),
        "retrieved_at": utcnow_iso(),
    }


ZENODO_PAUSE = 10.0  # seconds between requests: the Crawl-delay of zenodo.org/robots.txt
ZIP_END = 300_000  # bytes at the end of the zip that hold its list of files


def _range(sess, lim, url: str, start: int, end: int):
    """The answer for the bytes ``start`` to ``end`` (without it); never the whole file."""
    with lim:
        r = sess.get(url, headers={"Range": f"bytes={start}-{end - 1}"}, stream=True, timeout=600)
    if r.status_code != 206:
        r.close()
        raise IOError(f"HTTP {r.status_code} in place of a part of the file")
    return r


def _unpacked(chunks, info: zipfile.ZipInfo):
    """The text of one deflated member as it arrives (local header first); its checksum is verified at the end."""
    chunks, buf = iter(chunks), b""
    for chunk in chunks:
        buf += chunk
        if len(buf) >= 30 and len(buf) >= (skip := 30 + sum(struct.unpack("<HH", buf[26:30]))):
            break
    else:
        raise IOError(f"{info.filename}: cut short")
    unzip, text, crc = zlib.decompressobj(-15), codecs.getincrementaldecoder("utf-8")(), 0
    for chunk in itertools.chain([buf[skip:]], chunks):
        data = unzip.decompress(chunk)
        crc = zlib.crc32(data, crc)
        yield text.decode(data)
        if unzip.eof:
            break
    if not unzip.eof or crc != info.CRC:
        raise IOError(f"{info.filename}: checksum does not match")


def _lines(parts):
    rest = ""
    for part in parts:
        *whole, rest = (rest + part).split("\n")
        yield from (x + "\n" for x in whole)
    if rest:
        yield rest


def download_members(sess, f: dict, ds: dict, key: str, pause: float = ZENODO_PAUSE) -> dict:
    """The rows for Slovenia of the ``members`` of a large zip, one CSV each; a table on disk is not asked again."""
    held = source_dir(NAME) / "files" / key
    missing = [m for m in ds["members"] if not (held / f"{m}_SI.csv").exists()]
    if missing:
        lim = RateLimiter(pause)
        time.sleep(pause)  # the record itself was asked just now
        first = max(0, f["size"] - ZIP_END)
        with _range(sess, lim, f["url"], first, f["size"]) as r:
            end = r.content
        tables = {}
        # zipfile takes what stands before the list of files for something put before the zip: offsets are moved back
        with zipfile.ZipFile(io.BytesIO(end)) as z:
            for i in z.infolist():
                if i.filename.endswith("_WATERBASE.csv") and "/processed/" in f"/{i.filename}":
                    tables[i.filename.rsplit("/", 1)[-1].split("_")[0]] = i
    for m in missing:
        i = tables[m]
        start = i.header_offset + first
        with _range(sess, lim, f["url"], start, min(f["size"], start + i.compress_size + 2000)) as r:
            rows = csv.reader(_lines(_unpacked(r.iter_content(1 << 20), i)))
            head = next(rows)
            country = head.index("site_country")
            out = io.StringIO()
            w = csv.writer(out, lineterminator="\n")
            w.writerow(head)
            n = 0
            for row in rows:
                if row[country] == "SI":
                    w.writerow(row)
                    n += 1
        if not n:
            raise ValueError(f"{key}: no row for Slovenia in {m}")
        save_raw(out.getvalue(), NAME, f"{key}/{m}_SI.csv")
        log.info("%s: %s, %d rows", key, m, n)
    return {
        "present": True,
        "md5_verified": None,
        "local": f"raw/{NAME}/files/{key}/<table>_SI.csv",
        "kept": "rows for Slovenia of " + ", ".join(ds["members"]) + "; CRC-32 of each table verified",
        "verified_at": utcnow_iso(),
    }


def _md5(path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def dataset_keys(opts: Options) -> list[str]:
    """The datasets asked for: ``--only`` (``--datasets``) as keys, ``core`` (default) and ``all`` as groups."""
    keys: list[str] = []
    for k in opts.items(["core"]):
        keys += [x for x, d in DATASETS.items() if d["core"]] if k == "core" else list(DATASETS) if k == "all" else [k]
    return list(dict.fromkeys(keys))


def plan(product: str, opts: Options) -> list[Chunk]:
    """``convert``: one frame per dataset that has a converter, named by its key."""
    return [Chunk(k, item=k) for k in dataset_keys(opts) if k in CONVERTERS]


def run(product: str, opts: Options) -> list[str]:
    keys = dataset_keys(opts)
    if product == "convert":
        return _convert(opts)
    unknown = [k for k in keys if k not in DATASETS]
    if unknown:
        raise KeyError(f"published: unknown dataset(s) {unknown}; known: {', '.join(DATASETS)}")
    if opts.dry_run:
        return [f"files/{k}" for k in keys]
    sess = get_session()
    failed = written = 0
    for key in keys:
        ds = DATASETS[key]
        try:
            meta, files = repository_record(sess, ds)
        except Exception as e:  # the repository of one dataset may be down; the others go on
            failed += 1
            log.error("%s: listing failed: %s", key, e)
            continue
        files = select(files, ds)
        if opts.get("list"):
            tot = sum(f["size"] or 0 for f in files)
            print(f"{key:<26} {ds['repo']}:{ds.get('id', '')} {ds['lic']:<14} {tot / 1e9:7.2f} GB  {ds['note']}")
            for f in files:
                print(f"    {f['name']}  {(f['size'] or 0) / 1e6:.1f} MB")
            continue
        d = source_dir(NAME) / "files" / key
        d.mkdir(parents=True, exist_ok=True)
        local = {}
        for f in files:
            try:
                if ds.get("members"):
                    local[f["name"]] = download_members(sess, f, ds, key)
                else:
                    local[f["name"]] = download(sess, f, d / f["name"].replace("/", "_"), key)
            except Exception as e:
                failed += 1
                log.error("%s/%s: %s", key, f["name"], e)
                local[f["name"]] = {"present": False, "error": str(e)[:200]}
        write_dataset_record(key, ds, meta, files, local)
        written += 1
    if failed and not written:
        raise RuntimeError(f"published: {failed} listing(s) or file(s) failed and nothing was written")
    return [f"files/{k}" for k in keys] if written else []


# --------------------------------------------------------------------------- #
# Converters: raw files → tidy frames (series_id, timestamp, value[, quality_flag])
# --------------------------------------------------------------------------- #
import io as _io
import re as _re
import zipfile as _zip

import pandas as _pd

from .common import source_dir as _sdir


def _slug(s) -> str:
    return slug(s, letters="sl")


def _local(ts: _pd.Series, fmt: str | None = None) -> _pd.Series:
    """Local Slovenian wall-clock time → UTC. The repeated autumn hour and the skipped spring hour become NaT."""
    if fmt is None:
        iso = ts.astype(str).str.match(r"^\d{4}-\d{2}-\d{2}").all()
        t = _pd.to_datetime(ts, format="ISO8601" if iso else None, dayfirst=not iso, errors="coerce")
    else:
        t = _pd.to_datetime(ts, format=fmt, errors="coerce")
    return local_to_utc(t, ambiguous="NaT", nonexistent="NaT")


def conv_gw_ljubljana(d):
    frames, meta = [], []
    with _zip.ZipFile(d / "data.zip") as z:
        for n in z.namelist():
            if not n.endswith(".xlsx") or "groundwater-level" not in n:
                continue
            area, site = _re.match(r".*/(lj\w+?)_(.+?)_groundwater-level", n).groups()
            df = _pd.read_excel(_io.BytesIO(z.read(n)))
            col = next(c for c in df.columns if str(c).strip().lower() == "groundwater level")
            sid = f"published:gw_ljubljana:{area}:{_slug(site)}:gw_level_m_asl"
            frames.append(
                _pd.DataFrame(
                    {
                        "series_id": sid,
                        "timestamp": _pd.to_datetime(df["date"], format="%d.%m.%Y %H:%M:%S", errors="coerce"),
                        "value": df[col],
                    }
                )
            )
            meta.append(
                SeriesMeta(
                    sid,
                    domain="hydro",
                    station_name=site,
                    aliases={"site": "station_name"},
                    unit="m a.s.l.",
                    period=meta_period("1D"),
                    time_source="feed",
                    extra={"dataset": "gw_ljubljana", "aquifer": area, "freq": "1D", "licence": "CC-BY-4.0"},
                )
            )
    return _pd.concat(frames), meta


def conv_energy_ljubljana(d):
    e = _pd.read_csv(d / "Energy data.csv")
    e["series_id"] = (
        "published:energy_ljubljana:"
        + e["LOCATION"].map(_slug)
        + ":"
        + e["ENERGY_SOURCE"].map(_slug)
        + ":"
        + e["MEASURE"].map(_slug)
    )
    out = _pd.DataFrame(
        {"series_id": e["series_id"], "timestamp": _local(e["TIMESTAMP"], "%d.%m.%Y %H:%M"), "value": e["VALUE"]}
    )
    pv = _pd.read_excel(d / "Solar Plant.xlsx")
    out = _pd.concat(
        [
            out,
            _pd.DataFrame(
                {
                    "series_id": "published:energy_ljubljana:pv_plant_900kw:energy_kwh",
                    "timestamp": _local(pv["timestamp"]),
                    "value": pv.iloc[:, 1],
                }
            ),
        ]
    )
    units = e.drop_duplicates("series_id").set_index("series_id")["UNIT_OF_MEASURE"].to_dict()
    meta = [
        SeriesMeta(
            s,
            domain="energy",
            unit=units.get(s, "kWh"),
            period=meta_period("1h"),
            time_source="feed",
            extra={
                "dataset": "energy_ljubljana",
                "freq": "1h",
                "licence": "CC-BY-4.0",
                "time_note": "local time → UTC (hour label as published)",
            },
        )
        for s in out["series_id"].unique()
    ]
    return out, meta


def conv_stream_transformers(d):
    frames = []
    for pq in ("P", "Q"):
        w = _pd.read_csv(d / f"control_measurements_{pq}_2025.csv")
        long = w.melt(id_vars="timestamp", var_name="tr", value_name="value")
        long["series_id"] = f"published:stream:" + long["tr"] + f":{pq}"
        long["timestamp"] = _pd.to_datetime(long["timestamp"], utc=True)
        frames.append(long[["series_id", "timestamp", "value"]])
    out = _pd.concat(frames)
    meta = [
        SeriesMeta(
            s,
            domain="energy",
            variable="active power" if s.endswith(":P") else "reactive power",
            period=meta_period("15min"),
            time_source="feed",
            extra={
                "dataset": "stream_transformers",
                "transformer": s.split(":")[2],
                "freq": "15min",
                "licence": "CC-BY-4.0",
            },
        )
        for s in out["series_id"].unique()
    ]
    return out, meta


def conv_household_load(d):
    frames = []
    with _zip.ZipFile(d / "Electricity_Consumption_dataset.zip") as z:
        for n in z.namelist():
            if n.endswith(".csv"):
                df = _pd.read_csv(_io.BytesIO(z.read(n)))
                frames.append(
                    _pd.DataFrame(
                        {
                            "series_id": "published:household_load:h1:energy_a_plus_kwh",
                            "timestamp": _pd.to_datetime(df["Timestamp"], utc=True),
                            "value": df["Energy_A_plus"],
                        }
                    )
                )
    return _pd.concat(frames), [
        SeriesMeta(
            "published:household_load:h1:energy_a_plus_kwh",
            domain="energy",
            unit="kWh",
            period=meta_period("15min"),
            time_source="feed",
            extra={"dataset": "household_load", "freq": "15min", "licence": "CC-BY-4.0"},
        )
    ]


# parameter -> (variable, unit). The values are those that Slovenia reported: nitrate as NO3 and ammonium as NH4,
# as in the limits for drinking water, where GRQA itself converts both to nitrogen.
GRQA = {
    "NO3N": ("nitrate", "mg/L", "mg{NO3}/L"),
    "NH4N": ("ammonium", "mg/L", "mg{NH4}/L"),
    "TN": ("total_nitrogen", "mg/L", "mg{N}/L"),
    "TP": ("total_phosphorus", "mg/L", "mg{P}/L"),
    "BOD5": ("bod5", "mg/L", "mg{O2}/L"),
    "TOC": ("organic_carbon", "mg/L", "mg{C}/L"),
    "TSS": ("suspended_solids", "g/m3", "mg/L"),
}
# The names in the source are in capitals and without č, š and ž.
GRQA_SITES = {
    "SIV1010": ("Mura", "Ceršak"),
    "SIV1082": ("Mura", "Mota"),
    "SIV2005": ("Drava", "Tribej"),
    "SIV2010": ("Drava", "Dravograd"),
    "SIV2199": ("Drava", "Ormož most"),
    "SIV3530": ("Sava", "Medno"),
    "SIV3729": ("Sava", "Podkraj"),
    "SIV3860": ("Sava", "Jesenice na Dolenjskem"),
    "SIV4360": ("Kamniška Bistrica", "izvir"),
    "SIV4750": ("Sotla", "Rakovec"),
    "SIV4753": ("Sotla", "Rigonce"),
    "SIV4818": ("Kolpa", "Osilnica"),
    "SIV4862": ("Kolpa", "Radoviči (Metlika)"),
    "SIV5110": ("Ljubljanica", "Zalog"),
    "SIV6030": ("Savinja", "Luče"),
    "SIV6210": ("Savinja", "Veliko Širje"),
    "SIV7190": ("Krka", "Krška vas"),
    "SIV8010": ("Soča", "Trenta"),
    "SIV8012": ("Soča", "Spodnja Trenta"),
    "SIV8200": ("Soča", "Solkanski jez"),
    "SIV8600": ("Vipava", "Miren"),
    "SIV8730": ("Nadiža", "Robič"),
    "SIV9050": ("Reka", "Cerkvenikov mlin"),
    "SIV9300": ("Dragonja", "Dragonja"),
}


def conv_grqa_rivers(d):
    frames, meta = [], {}
    for p, (variable, unit, written) in GRQA.items():
        df = _pd.read_csv(d / f"{p}_SI.csv", dtype=str, keep_default_na=False)
        if set(df["source_unit"]) != {written}:
            raise ValueError(f"grqa_rivers {p}: unit {sorted(set(df['source_unit']))}, expected {written}")
        df["series_id"] = "published:grqa_rivers:" + df["site_id"] + ":" + variable
        frames.append(
            _pd.DataFrame(
                {
                    "series_id": df["series_id"],
                    "timestamp": _local(df["obs_date"], "%Y-%m-%d"),
                    "value": df["source_obs_value"].astype(float),
                    "quality_flag": df["detection_limit_flag"].map({"<": "below_detection"}),
                }
            )
        )
        for r in df.drop_duplicates("series_id").itertuples():
            river, place = GRQA_SITES.get(r.site_id, (None, r.site_name))
            meta[r.series_id] = SeriesMeta(
                r.series_id,
                domain="hydro",
                station_id=r.site_id,
                station_name=f"{river}, {place}" if river else place,
                lat=float(r.lat_wgs84),
                lon=float(r.lon_wgs84),
                variable=variable,
                unit=unit,
                time_label="local_day",
                time_source="feed",
                extra={"dataset": "grqa_rivers", "site": r.site_id, "river": river, "licence": "CC-BY-4.0"},
            )
    return _pd.concat(frames, ignore_index=True), list(meta.values())


_TELRAAM_COLS = {
    "Pedestrian Total": "pedestrian",
    "Bike Total": "bike",
    "Car Total": "car",
    "Large vehicle Total": "large_vehicle",
    "Speed V85 km/h": "speed_v85_kmh",
}


def _telraam(zpath, key, time_col_options):
    frames, meta = [], []
    with _zip.ZipFile(zpath) as z:
        for n in z.namelist():
            if not n.endswith(".csv") or "/." in n:
                continue
            df = _pd.read_csv(_io.BytesIO(z.read(n)))
            tcol = next((c for c in time_col_options if c in df.columns), None)
            if tcol is None or "Segment ID" not in df.columns and "Segment Id" not in df.columns:
                continue
            seg = str(df.get("Segment ID", df.get("Segment Id")).iloc[0])
            ts = _local(df[tcol])
            for c, v in _TELRAAM_COLS.items():
                if c in df.columns:
                    sid = f"published:{key}:{seg}:{v}"
                    frames.append(
                        _pd.DataFrame(
                            {
                                "series_id": sid,
                                "timestamp": ts,
                                "value": df[c],
                                "quality_flag": df["Uptime"].astype(str) if "Uptime" in df else None,
                            }
                        )
                    )
                    meta.append(
                        SeriesMeta(
                            sid,
                            domain="mobility",
                            variable=v,
                            time_source="feed",
                            extra={
                                "dataset": key,
                                "segment": seg,
                                "street": df["Street"].iloc[0] if "Street" in df else None,
                                "city": df["City"].iloc[0] if "City" in df else None,
                                "licence": "CC-BY-4.0",
                                "quality_flag": "Telraam uptime",
                            },
                        )
                    )
    out = _pd.concat(frames).drop_duplicates(["series_id", "timestamp"])
    return out, list({m.series_id: m for m in meta}.values())


def conv_telraam_ljubljana(d):
    return _telraam(next(d.glob("*.zip")), "telraam_ljubljana", ["Date"])


def conv_telraam_nova_gorica(d):
    return _telraam(next(d.glob("*.zip")), "telraam_nova_gorica", ["Date and Time (Local)"])


def conv_hydro_inflows(d):
    df = _pd.read_parquet(d / "aggregate_hydropower_inflows.pq")
    df = df[df["country"].astype(str).isin(["Slovenia", "SI"])].copy()
    df["series_id"] = "published:hydro_inflows:si:" + df["rcp"].astype(str) + ":" + df["model"].astype(str).map(_slug)
    out = _pd.DataFrame(
        {"series_id": df["series_id"], "timestamp": _pd.to_datetime(df["DateTime"]), "value": df["value"]}
    )
    meta = [
        SeriesMeta(
            s,
            domain="energy",
            unit="MWh/day",
            period=meta_period("1D"),
            time_source="feed",
            extra={
                "dataset": "hydro_inflows",
                "freq": "1D",
                "kind": "climate scenario projection (not observation)",
                "licence": "CC-BY-4.0",
            },
        )
        for s in out["series_id"].unique()
    ]
    return out, meta


def conv_sloclim_v2(d, points="towns,regions,grid:0.1"):
    """Extract SLOCLIM daily grids at the standard point sets (nearest 500 m cell)."""
    import xarray as xr

    from .geo import resolve_points

    pts = resolve_points(points)
    frames, meta = [], []
    for f in sorted(d.glob("sloclim_v2_*.nc")):
        if f.name.endswith("_unc.nc"):
            continue
        var = f.stem.replace("sloclim_v2_", "")
        ds = xr.open_dataset(f, chunks={})
        dv = next(v for v in ds.data_vars if ds[v].ndim == 3)
        latn = next(c for c in ds.coords if c.lower().startswith("lat"))
        lonn = next(c for c in ds.coords if c.lower().startswith("lon"))
        sel = (
            ds[dv]
            .sel(
                {
                    latn: xr.DataArray([p.lat for p in pts], dims="pt"),
                    lonn: xr.DataArray([p.lon for p in pts], dims="pt"),
                },
                method="nearest",
            )
            .load()
        )
        tname = next(c for c in sel.dims if c != "pt")
        for i, p in enumerate(pts):
            sid = f"published:sloclim_v2:{p.id}:{var}"
            frames.append(
                _pd.DataFrame(
                    {"series_id": sid, "timestamp": _pd.to_datetime(sel[tname].values), "value": sel.isel(pt=i).values}
                )
            )
            meta.append(
                SeriesMeta(
                    sid,
                    domain="meteo",
                    station_id=p.id,
                    station_name=p.name,
                    aliases={"point_id": "station_id", "point_name": "station_name"},
                    lat=p.lat,
                    lon=p.lon,
                    variable=var,
                    unit=str(ds[dv].attrs.get("units", "")),
                    period=meta_period("1D"),
                    time_source="feed",
                    extra={"dataset": "sloclim_v2", "freq": "1D", "licence": "CC-BY-4.0"},
                )
            )
    return _pd.concat(frames), meta


CONVERTERS = {k[5:]: v for k, v in dict(globals()).items() if k.startswith("conv_")}


def _convert(opts: Options) -> list[str]:
    """Convert the downloaded files of each dataset that has a converter. A dataset whose frame is on disk is
    not converted again unless ``--force`` says so (a changed converter); one not downloaded yet is skipped."""
    found: dict[str, list] = {}

    def fetch_one(c: Chunk):
        d = _sdir(NAME) / "files" / c.item
        if not d.exists():
            log.info("convert %s: nothing downloaded yet", c.item)
            return None
        df, found[c.name] = CONVERTERS[c.item](d)
        return df

    def after(c: Chunk, df) -> None:
        write_series_meta(NAME, found.pop(c.name))

    return run_chunks(NAME, plan("convert", opts), fetch_one, opts, mark_empty=False, after=after)
