"""DRSV hydrography (Hidrografija, the state water cadastre): watercourses and what is built on them.

layer          file of the publisher        size    what
lines          DRSV_HIDRO5_LIN_PV.zip     170 MB    surface waters as lines: 407 thousand segments of
                                                    watercourses and relief channels, 130 thousand of ditches
points         DRSV_HIDRO5_TC.zip           1 MB    springs, sinks, waterfalls, weirs, sluices as points
line_objects   DRSV_HIDRO5_LIN_OBJ.zip      2 MB    weirs, dams, embankments, steps as lines
areas          DRSV_HIDRO5_OBM_PV.zip      45 MB    surface waters as areas (wide rivers, lakes, reservoirs)
area_objects   DRSV_HIDRO5_OBM_OBJ.zip      3 MB    built objects as areas
flood_q10      DRSV_IKPN_Q10.zip           61 MB    integral flood hazard map: areas flooded at the
flood_q100     DRSV_IKPN_Q100.zip          88 MB    10-, 100- and 500-year flow (polygons)
flood_q500     DRSV_IKPN_Q500.zip          93 MB
flood_valid    DRSV_IKP_OVR.zip             2 MB    the areas where the flood map's results are valid
landslide      DRSV_Opk_Plazovi_skupna.zip 60 MB    where slides, rock falls and debris flows may start, in
                                                    six grades (GeoZS, raster of 5 m, not a shapefile)
catchments_1   DRSV_HGO_I.zip             0.4 MB    hydrographic areas in four levels: 6 river basins,
   … _4        DRSV_HGO_IV.zip              1 MB    then 31, 154 and 583 areas within them

Each file but the landslide map is a zip of ESRI shapefiles in D96/TM (EPSG:3794), text in UTF-8, replaced whole by the
publisher when the register changes (about weekly). It is kept as it came, under the date the
server gives for it: ``raw/drsv_hidro/files/<layer>_<yyyymmdd>.zip``. A file of that date on disk
is not fetched again, so nothing on disk is ever overwritten; the importer
(``soca_fm.infra.rivers``, for the flood layers ``soca_fm.infra.hazards``, then ``landslides`` and ``catchments`` there) reads the newest.

Of ``lines`` the importer uses the part ``HIDRO5_LIN_PV_TIPTV1_2`` (watercourses and relief
channels). Each segment is drawn in the direction of flow and ends exactly where the next begins;
``VODE_ID`` is the watercourse (``1`` the Sava, ``1-19683`` the Ljubljanica), ``HMZ_ID`` the
hydrographic area, ``IME`` the name where the source map had one.

The server answers on http only (2026-12-20); the files are public data, nothing is sent.
"""

from __future__ import annotations

import datetime as dt
import logging
from email.utils import parsedate_to_datetime

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product

NAME = "drsv_hidro"
DOMAIN = "static"
DESCRIPTION = "DRSV hydrography: watercourses with direction of flow, water areas, objects on waters"
AUTH = None
PROVENANCE = dict(
    publisher="Direkcija Republike Slovenije za vode (DRSV)",
    landing="https://podatki.gov.si/dataset/hidrografija1",
    endpoints=["http://www.statika.evode.gov.si/fileadmin/vodkat/"],
    docs="https://eprostor.gov.si/imps/srv/slv/catalog.search#/metadata/ff894543-ed72-4e7e-aa48-914bbb741fa7",
    licence="CC BY 4.0, as stated in the dataset's record on the national open data portal (OPSI): "
    "publicly accessible, free to use and reuse when the source is named",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="Direkcija Republike Slovenije za vode, Hidrografija[, <date:areas,area_objects,lines,catchments>]; "
    "landslide map: Geološki zavod Slovenije and Direkcija Republike Slovenije za vode[, <date:landslide>]",
    credit="Direkcija Republike Slovenije za vode, Hidrografija[, <date:areas,area_objects,lines,catchments>]",
    notes="Grid D96/TM (EPSG:3794), kept as published. The flood layers are the dataset 'Integralna karta "
    "poplavne nevarnosti (IKPN)' on OPSI, same publisher and licence. The landslide map (made by Geološki zavod "
    "Slovenije) and the hydrographic areas fall under DRSV's general terms, CC BY 4.0 "
    "(http://www.evode.gov.si/index.php?id=141). The map service of the same data (geohub.gov.si) "
    "refuses automated clients and is not used.",
    watch=[],
    checked="2026-12-20",
)

BASE = "http://www.statika.evode.gov.si/fileadmin/vodkat/"
LAYERS = {
    "lines": "DRSV_HIDRO5_LIN_PV.zip",
    "points": "DRSV_HIDRO5_TC.zip",
    "line_objects": "DRSV_HIDRO5_LIN_OBJ.zip",
    "areas": "DRSV_HIDRO5_OBM_PV.zip",
    "area_objects": "DRSV_HIDRO5_OBM_OBJ.zip",
    "flood_q10": "DRSV_IKPN_Q10.zip",
    "flood_q100": "DRSV_IKPN_Q100.zip",
    "flood_q500": "DRSV_IKPN_Q500.zip",
    "flood_valid": "DRSV_IKP_OVR.zip",
    "landslide": "DRSV_Opk_Plazovi_skupna.zip",
    "catchments_1": "DRSV_HGO_I.zip",
    "catchments_2": "DRSV_HGO_II.zip",
    "catchments_3": "DRSV_HGO_III.zip",
    "catchments_4": "DRSV_HGO_IV.zip",
}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    # whole files of a register, not tidy tables: no chunks
    products=[Product("hydrography", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: the register is fetched by hand, when it is wanted anew
    aliases=[Alias("--layers", to="only")],
)


def file_name(layer: str, published: dt.date) -> str:
    return f"{layer}_{published:%Y%m%d}.zip"


def published(headers) -> dt.date:
    """The day the server says the file was last changed (UTC)."""
    stamp = headers.get("Last-Modified")
    if not stamp:
        raise RuntimeError(f"[{NAME}] the server gives no date for the file")
    return parsedate_to_datetime(stamp).astimezone(dt.UTC).date()


def run(product: str, opts: Options) -> list[str]:
    """Download the layers whose published version is not on disk. Returns the file names written
    (in a dry run: the layers that would be asked for)."""
    layers = opts.items(LAYERS)
    unknown = [x for x in layers if x not in LAYERS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(LAYERS)})")
    if opts.dry_run:
        return layers
    sess = get_session()
    folder = source_dir(NAME) / "files"
    written: list[str] = []
    for layer in layers:
        with sess.get(BASE + LAYERS[layer], stream=True, timeout=600) as r:
            r.raise_for_status()
            name = file_name(layer, published(r.headers))
            if (folder / name).exists():
                log.info("[%s] %s: %s is on disk already", NAME, layer, name)
                continue
            data = b"".join(r.iter_content(1 << 20))  # the largest file is 170 MB: it fits in memory
            announced = r.headers.get("Content-Length")
            if announced and int(announced) != len(data):
                raise RuntimeError(f"[{NAME}] {layer}: {len(data)} bytes read, {announced} announced")
        save_raw(data, NAME, name)
        log.info("[%s] %s: %s, %.1f MB", NAME, layer, name, len(data) / 1e6)
        written.append(name)
    return written
