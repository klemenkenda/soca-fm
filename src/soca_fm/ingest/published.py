"""Published research datasets with Slovenian time series (Zenodo / PANGAEA / S3).

Files are downloaded unchanged to raw/published/files/<key>/ with md5
verification where the repository publishes a checksum (Zenodo). Conversion of
each dataset to the tidy schema is done by per-dataset converters
(``--convert``) once the file layout has been inspected.

Selection: ``--datasets core`` (default), ``all``, or comma-separated keys.
Licences are recorded per dataset; NC-licensed sets are excluded from 'core'.
"""
from __future__ import annotations

import fnmatch
import hashlib
import logging

from .common import get_session, source_dir, write_series_meta

NAME = "published"
DOMAIN = "mixed"
DESCRIPTION = "Published SI datasets: groundwater Ljubljana, SLOCLIM, energy, transformers, Telraam, Land Patch Samples, …"
AUTH = None

# key -> dict(repo, id, include/exclude globs, licence, core, note)
DATASETS = {
    "gw_ljubljana": dict(repo="zenodo", id="21789430", lic="CC-BY-4.0", core=True,
                         note="Groundwater levels, 53 piezometers Ljubljansko polje/barje, 2015–2026"),
    "energy_ljubljana": dict(repo="zenodo", id="7624644", lic="CC-BY-4.0", core=True,
                             note="Hourly electricity/heat/water of office, waterpark, warehouse + 900 kW PV"),
    "stream_transformers": dict(repo="zenodo", id="20927130", lic="CC-BY-4.0", core=True,
                                note="15-min P/Q of 16 MV/LV transformers, Ajdovščina, 2025"),
    "stream_transformer_params": dict(repo="zenodo", id="20927801", lic="CC-BY-4.0", core=True,
                                      note="parameters for stream_transformers"),
    "uremovic_sparse": dict(repo="zenodo", id="17091212", lic="CC-BY-4.0", core=True,
                            note="ARSO weather, DARS motorway counters, ARSO AQ (7z, 2 parts) — ESWA 2025"),
    "hydro_inflows": dict(repo="zenodo", id="15853524", lic="CC-BY-4.0", core=True,
                          note="daily run-of-river hydropower inflow per country incl. SI, 2020–2071 scenarios"),
    "telraam_nova_gorica": dict(repo="zenodo", id="21977130", lic="CC-BY-4.0", core=True,
                                note="Telraam traffic, 26 segments, 15-min, 2025-05..2026-04"),
    "telraam_ljubljana": dict(repo="zenodo", id="20276042", lic="CC-BY-4.0", core=True,
                              note="Telraam traffic Ljubljana 2021 (WeCount), hourly"),
    "household_load": dict(repo="zenodo", id="19183126", lic="CC-BY-4.0", core=True,
                           note="one SI household, 15-min electricity 2024–2025"),
    "s5p_grid_si": dict(repo="zenodo", id="15207219", lic="CC-BY-4.0", core=True,
                        include=["*.csv"], note="S5P 1 km yearly AQ grid; model files (*.joblib) excluded"),
    "land_patch_samples": dict(repo="pangaea", id="914271", lic="CC-BY-4.0", core=True,
                               note="Šircelj, Kenda, Koprivec 2020: S2 2017 temporal features, 24 LPIS classes (1.4 GB ARFF)"),
    "sloclim_v2": dict(repo="zenodo", id="20661640", lic="CC-BY-4.0", core=True,
                       exclude=["*_unc.nc"],
                       note="SLOCLIM v2 daily 500 m P/Tmax/Tmin 1950–2024 (~16 GB without uncertainty files)"),
    "sloclim_v2_uncertainty": dict(repo="zenodo", id="20661640", lic="CC-BY-4.0", core=False,
                                   include=["*_unc.nc"], note="SLOCLIM v2 uncertainty fields (~14 GB)"),
    "grassland_mowing": dict(repo="zenodo", id="23801219", lic="CC-BY-4.0", core=False,
                             note="national S2 mowing events 2017–2025 (GeoTIFF, 3.2 GB)"),
    "greendatai_water": dict(repo="zenodo", id="17650117", lic="CC-BY-4.0", core=False,
                             note="GREEN.DAT.AI smart-water bundle: S2 L2A + ARSO meteo/hydro (4.9 GB)"),
    "pm_exposure_ljubljana": dict(repo="zenodo", id="10401258", lic="CC-BY-4.0", core=False,
                                  note="1-min personal PM exposure, 18 people, 2020"),
    "ashcroft_rescued_obs": dict(repo="pangaea", id="887091", lic="CC-BY-NC-3.0", core=False,
                                 note="rescued sub-daily SI station obs 1950–1977 (NON-COMMERCIAL)"),
    "eolearn_si2019_sample": dict(repo="url", lic="unstated (Sinergise)", core=False,
                                  urls=["https://s3.eu-central-1.amazonaws.com/eo-learn.sentinel-hub.com/eopatches_slovenia_2019_sample.zip"],
                                  note="eo-learn EOPatches Slovenia 2019 sample (10 GB; full set 375 GB in bucket)"),
}
log = logging.getLogger(__name__)


def zenodo_files(sess, rid: str) -> list[dict]:
    r = sess.get(f"https://zenodo.org/api/records/{rid}", timeout=60)
    r.raise_for_status()
    js = r.json()
    out = []
    for f in js.get("files", []):
        out.append({"name": f["key"], "size": f.get("size"),
                    "md5": (f.get("checksum") or "").replace("md5:", "") or None,
                    "url": f.get("links", {}).get("self") or
                           f"https://zenodo.org/api/records/{rid}/files/{f['key']}/content"})
    return out


def pangaea_files(sess, rid: str) -> list[dict]:
    # ?format=textfile redirects to the static data file
    url = f"https://doi.pangaea.de/10.1594/PANGAEA.{rid}?format=textfile"
    r = sess.head(url, allow_redirects=True, timeout=60)
    name = r.url.rsplit("/", 1)[-1].split("?")[0] or f"PANGAEA_{rid}.tab"
    if "format=textfile" in name or not name.strip():
        name = f"PANGAEA_{rid}.tab"
    return [{"name": name, "size": int(r.headers.get("Content-Length", 0)) or None, "md5": None, "url": r.url}]


def select(files, ds) -> list[dict]:
    inc, exc = ds.get("include"), ds.get("exclude", [])
    return [f for f in files
            if (not inc or any(fnmatch.fnmatch(f["name"], p) for p in inc))
            and not any(fnmatch.fnmatch(f["name"], p) for p in exc)]


def download(sess, f: dict, target) -> None:
    if target.exists() and (f["size"] is None or target.stat().st_size == f["size"]):
        if not f["md5"] or _md5(target) == f["md5"]:
            log.info("ok (exists) %s", target.name)
            return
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


def _md5(path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def add_arguments(p):
    p.add_argument("--datasets", default="core", help="core | all | comma-separated keys")
    p.add_argument("--list", action="store_true", help="list datasets and their files/sizes")


def run(args):
    sess = get_session()
    keys = ([k for k, d in DATASETS.items() if d["core"]] if args.datasets == "core" else
            list(DATASETS) if args.datasets == "all" else args.datasets.split(","))
    for key in keys:
        ds = DATASETS[key]
        try:
            files = (zenodo_files(sess, ds["id"]) if ds["repo"] == "zenodo" else
                     pangaea_files(sess, ds["id"]) if ds["repo"] == "pangaea" else
                     [{"name": u.rsplit("/", 1)[-1], "size": None, "md5": None, "url": u} for u in ds["urls"]])
        except Exception as e:
            log.error("%s: listing failed: %s", key, e)
            continue
        files = select(files, ds)
        if args.list:
            tot = sum(f["size"] or 0 for f in files)
            print(f"{key:<26} {ds['repo']}:{ds.get('id', '')} {ds['lic']:<14} {tot / 1e9:7.2f} GB  {ds['note']}")
            for f in files:
                print(f"    {f['name']}  {(f['size'] or 0) / 1e6:.1f} MB")
            continue
        d = source_dir(NAME) / "files" / key
        d.mkdir(parents=True, exist_ok=True)
        for f in files:
            try:
                download(sess, f, d / f["name"].replace("/", "_"))
            except Exception as e:
                log.error("%s/%s: %s", key, f["name"], e)
        write_series_meta(NAME, [{"series_id": f"published:{key}", "dataset": key, "repo": ds["repo"],
                                  "record": ds.get("id"), "licence": ds["lic"], "description": ds["note"],
                                  "files": [f["name"] for f in files]}])
