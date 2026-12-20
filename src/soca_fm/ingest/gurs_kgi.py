"""GURS cadastre of public infrastructure (Zbirni kataster gospodarske javne infrastrukture, ZK GJI):
the whole country's files as GURS prepares them for download.

product   JGP composite product            size    what
roads     "Ceste za območje Slovenije"    100 MB    every public road and path as lines (164 thousand:
                                                    motorways to forest roads, with class and section),
                                                    and the structures on them: bridges, viaducts, tunnels

GURS prepares the files about weekly and offers them through its download application JGP
(https://ipi.eprostor.gov.si/jgp/). The application's own interface is used as the application
uses it: ``.../result`` names the prepared file and its date, ``.../file`` gives a short-lived
address of it. The WFS of the same cadastre refuses whole-country requests and points to JGP.

A file is kept under the date in its name: ``raw/gurs_kgi/files/roads_<yyyymmdd>.zip``. A file
of that date on disk is not fetched again, so nothing on disk is overwritten. The zip holds a
GeoPackage of the lines in D96/TM (EPSG:3794), CSV tables, and the code lists (``sifranti/``).
The importer (``soca_fm.infra.roads``) reads the newest.
"""

from __future__ import annotations

import logging
import re

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product

NAME = "gurs_kgi"
DOMAIN = "static"
DESCRIPTION = "GURS cadastre of public infrastructure: the public roads and the structures on them"
AUTH = None
PROVENANCE = dict(
    publisher="Geodetska uprava Republike Slovenije (GURS)",
    landing="https://podatki.gov.si/dataset/zbirni-kataster-gospodarske-javne-infrastrukture",
    endpoints=["https://ipi.eprostor.gov.si/jgp-service-api/display-views/groups/301/composite-products/"],
    docs="https://www.e-prostor.gov.si/podrocja/gospodarska-javna-infrastruktura/zbirni-kataster-gji/",
    licence="CC BY 4.0. GURS general terms: the data are public information, free to use, share and adapt, "
    "commercially or not, when the source is named with the type of data and the date of the database",
    licence_short="CC BY 4.0",
    licence_url="https://www.e-prostor.gov.si/en/access-to-geodetic-data/",
    attribution="Surveying and Mapping Authority of the Republic of Slovenia, Cadastre of public infrastructure, "
    "<date of the file>",
    notes="Grid D96/TM (EPSG:3794), kept as published. The managers of the roads report them to the cadastre; "
    "position accuracy varies by manager and is given per line.",
    watch=[],
    checked="2026-12-20",
)

API = "https://ipi.eprostor.gov.si/jgp-service-api/display-views/groups/301/composite-products/"
PRODUCTS = {"roads": 221}  # JGP's display id of the composite product "Ceste za območje Slovenije"
FILTER = {"filterParam": "DRZAVA", "filterValue": "1"}  # the whole country
_DATE = re.compile(r"_(\d{8})\.zip$")
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    # whole files of a register, not tidy tables: no chunks
    products=[Product("infrastructure", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: the register is fetched by hand, when it is wanted anew
    aliases=[Alias("--layers", to="only")],
)


def file_name(layer: str, published: str) -> str:
    return f"{layer}_{published}.zip"


def prepared(sess, layer: str) -> tuple[str, int | None]:
    """(the date in the name of the file GURS has prepared, its size in bytes)."""
    r = sess.get(API + f"{PRODUCTS[layer]}/result", params=FILTER, timeout=120)
    r.raise_for_status()
    js = r.json()
    name = str((js.get("file") or {}).get("name") or "")
    m = _DATE.search(name)
    if js.get("statusText") != "OK" or not m:
        raise RuntimeError(f"[{NAME}] {layer}: no prepared file ({js.get('statusText')!r}, {name!r})")
    size = js.get("fileSize")
    return m.group(1), int(size) if size else None


def run(product: str, opts: Options) -> list[str]:
    """Download the layers whose prepared file is not on disk. Returns the file names written (in
    a dry run: the layers that would be asked for)."""
    layers = opts.items(PRODUCTS)
    unknown = [x for x in layers if x not in PRODUCTS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(PRODUCTS)})")
    if opts.dry_run:
        return layers
    sess = get_session()
    folder = source_dir(NAME) / "files"
    written: list[str] = []
    for layer in layers:
        published, size = prepared(sess, layer)
        name = file_name(layer, published)
        if (folder / name).exists():
            log.info("[%s] %s: %s is on disk already", NAME, layer, name)
            continue
        r = sess.get(API + f"{PRODUCTS[layer]}/file", params=FILTER, timeout=120)
        r.raise_for_status()
        url = r.json()["url"]
        with sess.get(url, stream=True, timeout=900) as f:
            f.raise_for_status()
            data = b"".join(f.iter_content(1 << 20))  # about 100 MB: it fits in memory
        if size is not None and size != len(data):
            raise RuntimeError(f"[{NAME}] {layer}: {len(data)} bytes read, {size} announced")
        save_raw(data, NAME, name)
        log.info("[%s] %s: %s, %.1f MB", NAME, layer, name, len(data) / 1e6)
        written.append(name)
    return written
