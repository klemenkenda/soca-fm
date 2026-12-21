"""GURS register of addresses (Register naslovov): every address of the country with its point.

product     JGP composite product                          size    what
addresses   "Register naslovov za območje Slovenije"      110 MB   one CSV, a row per address (house
                                                                    number, and flat where there are
                                                                    flats): street, settlement, postal
                                                                    code, municipality, E and N in D96/TM

GURS prepares the file about weekly and offers it through its download application JGP (``jgp.py``).
A file is kept under the date in its name: ``raw/gurs_rn/files/addresses_<yyyymmdd>.zip``.
The importer of the health register (``soca_fm.infra.health``) reads the newest to place an
address on the map; the addresses are not written to the database.
"""

from __future__ import annotations

from . import jgp
from .common import get_session
from .contract import Alias, Connector, Options, Product

NAME = "gurs_rn"
DOMAIN = "static"
DESCRIPTION = "GURS register of addresses: every address with its point"
AUTH = None
PROVENANCE = dict(
    publisher="Geodetska uprava Republike Slovenije (GURS)",
    landing="https://podatki.gov.si/dataset/register-naslovov",
    endpoints=[jgp.api(120)],
    docs="https://www.e-prostor.gov.si/podrocja/prostorske-enote-in-naslovi/register-naslovov/",
    licence="CC BY 4.0. GURS general terms: the data are public information, free to use, share and adapt, "
    "commercially or not, when the source is named with the type of data and the date of the database",
    licence_short="CC BY 4.0",
    licence_url="https://www.e-prostor.gov.si/en/access-to-geodetic-data/",
    attribution="Surveying and Mapping Authority of the Republic of Slovenia, Register of addresses, <date of the file>",
    notes="Grid D96/TM (EPSG:3794), kept as published. A row per address; a house number with flats has a row per flat.",
    watch=[],
    checked="2026-12-21",
)

API = jgp.api(120)  # group "Addresses"
PRODUCTS = {"addresses": 281}  # JGP's display id of "Register naslovov za območje Slovenije"

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("addresses", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: the register is fetched by hand, when it is wanted anew
    aliases=[Alias("--layers", to="only")],
)


def run(product: str, opts: Options) -> list[str]:
    """Download the file if the prepared one is not on disk. Returns the file names written (in a
    dry run: the layers that would be asked for)."""
    layers = opts.items(PRODUCTS)
    unknown = [x for x in layers if x not in PRODUCTS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(PRODUCTS)})")
    if opts.dry_run:
        return layers
    sess = get_session()
    written = [jgp.fetch(sess, NAME, f"{API}{PRODUCTS[layer]}/", layer) for layer in layers]
    return [x for x in written if x]
