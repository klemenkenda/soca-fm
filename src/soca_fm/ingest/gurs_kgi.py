"""GURS cadastre of public infrastructure (Zbirni kataster gospodarske javne infrastrukture, ZK GJI):
the whole country's files as GURS prepares them for download.

product   JGP composite product            size    what
roads     "Ceste za območje Slovenije"    100 MB    every public road and path as lines (164 thousand:
                                                    motorways to forest roads, with class and section),
                                                    and the structures on them: bridges, viaducts, tunnels
power     "Električna energija …"          254 MB    lines, stations, poles of the electricity networks
gas       "Zemeljski plin …"               69 MB    pipelines and stations, transmission and distribution
sewage    "Kanalizacija …"                110 MB    sewers and wastewater treatment plants
airports  "Letališča …"                   0.5 MB    airport areas, runways, navigation objects

GURS prepares the files about weekly and offers them through its download application JGP
(https://ipi.eprostor.gov.si/jgp/). How the files are asked for is in ``jgp.py``. The WFS of the same cadastre refuses whole-country requests and points to JGP.

A file is kept under the date in its name: ``raw/gurs_kgi/files/roads_<yyyymmdd>.zip``. A file
of that date on disk is not fetched again, so nothing on disk is overwritten. The zip holds a
GeoPackage of the lines in D96/TM (EPSG:3794), CSV tables, and the code lists (``sifranti/``).
The importers (``soca_fm.infra.roads``, for the other layers ``soca_fm.infra.utilities``) read the newest.
"""

from __future__ import annotations

import logging

from . import jgp
from .common import get_session
from .contract import Alias, Connector, Options, Product

NAME = "gurs_kgi"
DOMAIN = "static"
DESCRIPTION = "GURS cadastre of public infrastructure: roads, power, gas, sewage, airports"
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

API = jgp.api(301)  # group "Graphical and attribute data on public infrastructure"
# JGP's display id of the composite product "<theme> za območje Slovenije"
PRODUCTS = {"roads": 221, "power": 232, "gas": 231, "sewage": 227, "airports": 235}
FILTER = jgp.FILTER
file_name = jgp.file_name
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
    written = [jgp.fetch(sess, NAME, f"{API}{PRODUCTS[layer]}/", layer) for layer in layers]
    return [x for x in written if x]
