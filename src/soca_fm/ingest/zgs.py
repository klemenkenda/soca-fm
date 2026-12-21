"""Slovenia Forest Service (ZGS): how prone each forest is to fire.

layer       layer of the publisher                    size    what
fire_risk   pregledovalnik:pozarna_ogrozenost         90 MB   53,679 forest sections (polygons) with one of four
                                                              degrees of fire risk, 1 very high to 4 low, by the
                                                              method of the Rules on forest protection (UL RS 114/2009)

The layer comes from the public web feature service as a zip of an ESRI shapefile in D96/TM (EPSG:3794) and is
kept as it came: ``raw/zgs/files/<layer>_<yyyymmdd>.zip``, under the day it was fetched (the service gives no date
of its own). A file of that day on disk is not fetched again. ``soca_fm.infra.wildfire`` reads the newest.

The degree is part of the forest management plans, renewed every ten years: it says how a forest is, not how dry it is
today.
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import zipfile

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product

NAME = "zgs"
DOMAIN = "static"
DESCRIPTION = "Slovenia Forest Service: degree of fire risk of every forest section"
AUTH = None
PROVENANCE = dict(
    publisher="Zavod za gozdove Slovenije (ZGS)",
    landing="https://prostor.zgs.gov.si/pregledovalnik/",
    endpoints=["https://prostor.zgs.gov.si/geoserver/wfs"],
    docs="https://prostor.zgs.gov.si/pregledovalnik/viewer/GetHelp",
    licence="No licence is named. The viewer's manual says that the data are public, also through the public web "
    "services (WFS, WMS, WMTS), and that whoever uses them must name the source; the service states no fees and no "
    "access constraints",
    licence_url="https://prostor.zgs.gov.si/pregledovalnik/viewer/GetHelp",
    licence_short="Public web service, source to be named",
    attribution="Zavod za gozdove Slovenije, Javni spletni servisi, požarna ogroženost gozdov, <date of the file>",
    notes="Grid D96/TM (EPSG:3794), kept as published. The dataset is 'Požarno ogroženi gozdovi' on OPSI.",
    watch=[],
    checked="2026-12-21",
)

URL = "https://prostor.zgs.gov.si/geoserver/wfs"
LAYERS = {"fire_risk": "pregledovalnik:pozarna_ogrozenost"}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("forest", mode="backfill", chunked=False)],
    aliases=[Alias("--layers", to="only")],
)


def file_name(layer: str, day: dt.date) -> str:
    return f"{layer}_{day:%Y%m%d}.zip"


def check(data: bytes) -> None:
    """The service answers an error, too, with status 200: only a whole zip with a shapefile is kept."""
    if not data.startswith(b"PK"):
        raise RuntimeError(f"[{NAME}] the service sent no zip but: {data[:200]!r}")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        bad = z.testzip()
        if bad or not any(n.endswith(".shp") for n in z.namelist()):
            raise RuntimeError(f"[{NAME}] the zip is damaged or holds no shapefile ({bad or z.namelist()})")


def run(product: str, opts: Options) -> list[str]:
    """Download the layers not fetched today. Returns the file names written (in a dry run: the layers asked for)."""
    layers = opts.items(LAYERS)
    unknown = [x for x in layers if x not in LAYERS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(LAYERS)})")
    if opts.dry_run:
        return layers
    written: list[str] = []
    for layer in layers:
        name = file_name(layer, dt.datetime.now(dt.UTC).date())
        if (source_dir(NAME) / "files" / name).exists():
            log.info("[%s] %s: %s is on disk already", NAME, layer, name)
            continue
        query = {"service": "WFS", "version": "1.0.0", "request": "GetFeature", "typeName": LAYERS[layer],
                 "outputFormat": "SHAPE-ZIP"}  # fmt: skip
        with get_session() as sess, sess.get(URL, params=query, timeout=600) as r:
            r.raise_for_status()
            data = r.content
        check(data)
        save_raw(data, NAME, name)
        log.info("[%s] %s: %s, %.1f MB", NAME, layer, name, len(data) / 1e6)
        written.append(name)
    return written
