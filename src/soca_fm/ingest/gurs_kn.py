"""GURS real estate cadastre (Kataster nepremičnin): the buildings and their parts.

product     JGP composite product                    size             what is kept of it
buildings   "Stavbe za območje Slovenije"            694 -> 100 MB    a point per building with floors, dwellings,
                                                                      year; the parts of buildings with their use
                                                                      and area; the code lists

**The published archive also holds who owns and manages each part of a building, persons included. None of
that is written to disk**: the archive is read from a temporary file without a name, and only the members in
``KEEP`` are copied out of it, unchanged (the table of parts names the manager only by a number).

GURS prepares the file about weekly and offers it through its download application JGP (``jgp.py``).
A file is kept under the date in its name: ``raw/gurs_kn/files/buildings_<yyyymmdd>.zip``. The
importer (``soca_fm.infra.buildings``) reads the newest.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import IO

from . import jgp
from .common import get_session
from .contract import Alias, Connector, Options, Product

NAME = "gurs_kn"
DOMAIN = "static"
DESCRIPTION = "GURS real estate cadastre: buildings with their use and area, without owners"
AUTH = None
PROVENANCE = dict(
    publisher="Geodetska uprava Republike Slovenije (GURS)",
    landing="https://podatki.gov.si/dataset/kataster-nepremicnin",
    endpoints=[jgp.api(121)],
    docs="https://www.e-prostor.gov.si/podrocja/parcele-in-stavbe/kataster-nepremicnin/",
    licence="CC BY 4.0. GURS general terms: the data are public information, free to use, share and adapt, "
    "commercially or not, when the source is named with the type of data and the date of the database",
    licence_short="CC BY 4.0",
    licence_url="https://www.e-prostor.gov.si/en/access-to-geodetic-data/",
    attribution="Surveying and Mapping Authority of the Republic of Slovenia, Real estate cadastre, <date of the file>",
    notes="Grid D96/TM (EPSG:3794). Only the buildings, their parts and the code lists are kept; the tables of "
    "owners and managers in the same archive are never stored. Single buildings are not shown to the public.",
    watch=[],
    checked="2026-12-21",
)

API = jgp.api(121)  # group "Real estate cadastre"
PRODUCTS = {"buildings": 14}  # JGP's display id of "Stavbe za območje Slovenije"
KEEP = re.compile(
    r"^(KN_SLO_STAVBE_SLO_(stavbe_\d{8}\.zip|deli_stavb_\d{8}\.csv)|sifranti/VRSTE_DEJANSKIH_RAB_DEL_ST\.CSV)$"
)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("buildings", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: the register is fetched by hand, when it is wanted anew
    aliases=[Alias("--layers", to="only")],
)


def without_owners(archive: IO[bytes]) -> bytes:
    """A zip of the members in ``KEEP``, each unchanged."""
    out = io.BytesIO()
    with zipfile.ZipFile(archive) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as kept:
        members = [i for i in z.infolist() if KEEP.match(i.filename)]
        if len(members) != 3:
            raise RuntimeError(f"[{NAME}] the archive has changed: found {[i.filename for i in members]}")
        for i in members:
            info = zipfile.ZipInfo(i.filename, i.date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            with z.open(i) as src, kept.open(info, "w", force_zip64=True) as dst:
                while block := src.read(1 << 20):
                    dst.write(block)
    return out.getvalue()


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
    written = [jgp.fetch(sess, NAME, f"{API}{PRODUCTS[layer]}/", layer, without_owners) for layer in layers]
    return [x for x in written if x]
