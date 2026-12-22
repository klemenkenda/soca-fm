"""GURS register of spatial units (Register prostorskih enot, RPE): the official outlines.

layer                 RPE type            features  what
municipalities        OBCINE                   212  občine, with the official code (SIFRA)
admin_units           UPRAVNE_ENOTE             58  upravne enote
statistical_regions   STATISTICNE_REGIJE        12  statistične regije (NUTS 3), at full detail
settlements           NASELJA                6,035  naselja, each naming its municipality

Service: the open WFS 2.0 of GURS (no login). Features are asked for as GeoJSON in the service's
own grid, D96/TM (EPSG:3794), sorted by FEATUREID and in pages, and kept as they came:
``raw/gurs_rpe/files/<layer>.geojson.gz`` is one FeatureCollection per layer. The importer
(``soca_fm.infra.units``) transforms them in the database.

The identifier of a unit is its ``EID_…``, 18 digits; digits 10 to 17 of a municipality's are
the older eight-digit identifier (MID) that the 112 reports still carry.

A layer on disk is not fetched again without ``--force``: outlines change a few times a year
(``DATUM_SYS`` of a feature says when).
"""

from __future__ import annotations

import gzip
import json
import logging

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product

NAME = "gurs_rpe"
DOMAIN = "static"
DESCRIPTION = "GURS register of spatial units: municipalities, administrative units, statistical regions, settlements"
AUTH = None
PROVENANCE = dict(
    publisher="Geodetska uprava Republike Slovenije (GURS)",
    landing="https://www.e-prostor.gov.si/podrocja/drzavni-prostorski-koordinatni-sistem/register-prostorskih-enot/",
    endpoints=["https://ipi.eprostor.gov.si/wfs-si-gurs-rpe/wfs"],
    docs="https://ipi.eprostor.gov.si/jgp/",
    licence="CC BY 4.0. GURS general terms: the data are public information, free to use, share and adapt, "
    "commercially or not, when the source is named with the type of data and the date of the database",
    licence_short="CC BY 4.0",
    licence_url="https://www.e-prostor.gov.si/en/access-to-geodetic-data/",
    attribution="Surveying and Mapping Authority of the Republic of Slovenia, Register of Spatial Units, <date of download>",
    notes="Grid D96/TM (EPSG:3794), kept as served. The service pages at most a few thousand features a request.",
    watch=[],
    checked="2026-12-20",
)

URL = "https://ipi.eprostor.gov.si/wfs-si-gurs-rpe/wfs"
LAYERS = {
    "municipalities": "OBCINE",
    "admin_units": "UPRAVNE_ENOTE",
    "statistical_regions": "STATISTICNE_REGIJE",
    "settlements": "NASELJA",
}
PAGE = 500
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    # whole layers, not tidy tables: no chunks, a layer on disk is not fetched again
    products=[Product("units", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: the register is fetched by hand, when it is wanted anew
    aliases=[Alias("--layers", to="only")],
)


def file_name(layer: str) -> str:
    return f"{layer}.geojson.gz"


def fetch(sess, layer: str, page: int = PAGE) -> dict:
    """All features of one layer as one FeatureCollection, in the service's grid."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "outputFormat": "application/json",
        "typeNames": f"SI.GURS.RPE:{LAYERS[layer]}",
        "sortBy": "FEATUREID",
        "count": page,
    }
    features: list[dict] = []
    crs, total = None, None
    while True:
        r = sess.get(URL, params={**params, "startIndex": len(features)}, timeout=300)
        r.raise_for_status()
        js = r.json()
        got = js.get("features") or []
        crs = crs or js.get("crs")
        total = js.get("numberMatched", js.get("totalFeatures", total))
        features += got
        if len(got) < page or (isinstance(total, int) and len(features) >= total):
            break
    ids = {f["properties"]["FEATUREID"] for f in features}
    if len(ids) != len(features) or (isinstance(total, int) and len(features) != total):
        raise RuntimeError(
            f"[{NAME}] {layer}: {len(features)} features read, {len(ids)} different, "
            f"{total} announced: the pages do not add up"
        )
    if not features:
        raise RuntimeError(f"[{NAME}] {layer}: the service returned no features")
    return {"type": "FeatureCollection", "crs": crs, "numberMatched": total, "features": features}


def run(product: str, opts: Options) -> list[str]:
    """Download the layers that are not on disk. Returns the layers written (in a dry run: those
    that would be)."""
    layers = opts.items(LAYERS)
    unknown = [x for x in layers if x not in LAYERS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(LAYERS)})")
    todo = [x for x in layers if opts.force or not (source_dir(NAME) / "files" / file_name(x)).exists()]
    if opts.dry_run:
        return todo
    sess = get_session()
    written: list[str] = []
    for layer in todo:
        fc = fetch(sess, layer)
        data = gzip.compress(json.dumps(fc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0)
        save_raw(data, NAME, file_name(layer))
        log.info("[%s] %s: %d features, %.1f MB", NAME, layer, len(fc["features"]), len(data) / 1e6)
        written.append(layer)
    return written
