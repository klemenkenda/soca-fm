"""RIZDDZ, the register of providers of health care (Register izvajalcev zdravstvene dejavnosti),
as ZZZS publishes it every night for NIJZ: every provider and each of its locations, with the
kind of provider (general hospital, special hospital, clinic, primary care, pharmacy, social
care home, …), legal status (public institute or private), address and municipality.

The page ``https://api.zzzs.si/ZZZS/pao/bpi.nsf/index`` names the date of the data ("Podatki so
po stanju RIZDDZ na dan: 20.12.2026") and links ``bpi.zip`` (about 0.5 MB; one file ``BPI.XML``,
schema ``bpi.xsd``). A file is kept under that date: ``raw/zzzs_rizddz/files/rizddz_<yyyymmdd>.zip``;
a date on disk is not fetched again. The importer (``soca_fm.infra.health``) reads the newest.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from urllib.parse import urljoin

from .common import save_raw, source_dir
from .contract import Alias, Connector, Options, Product
from .http import calm_session

NAME = "zzzs_rizddz"
DOMAIN = "static"
DESCRIPTION = "RIZDDZ: the register of health care providers and their locations (ZZZS for NIJZ)"
AUTH = None
PROVENANCE = dict(
    publisher="Zavod za zdravstveno zavarovanje Slovenije (ZZZS), for Nacionalni inštitut za javno zdravje (NIJZ)",
    landing="https://api.zzzs.si/ZZZS/pao/bpi.nsf/index",
    endpoints=["https://api.zzzs.si/ZZZS/pao/bpi.nsf/index"],
    docs="https://api.zzzs.si/bpi/bpi.xsd",
    licence="Not stated. The register is public by law (Zakon o zbirkah podatkov s področja zdravstvenega "
    "varstva); the page of the electronic publication says '©2012 ZZZS Vse pravice pridržane'.",
    licence_short="not stated",
    licence_url="https://api.zzzs.si/ZZZS/pao/bpi.nsf/index",
    attribution="ZZZS and NIJZ, Register izvajalcev zdravstvene dejavnosti (RIZDDZ)[, <date>]",
    notes="Addresses as text, no coordinates; the importer places them with GURS's register of addresses.",
    watch=["licence of the electronic publication: ask ZZZS or NIJZ"],
    checked="2026-12-21",
)

INDEX = "https://api.zzzs.si/ZZZS/pao/bpi.nsf/index"
LAYERS = ("providers",)
_DATE = re.compile(r"na dan:(?:\s|&nbsp;)*(\d{1,2})\.(\d{1,2})\.(\d{4})")
_LINK = re.compile(r'href="([^"]*bpi\.zip)"', re.I)
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("providers", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: ``infra again health`` fetches and imports it (D-194)
    aliases=[Alias("--layers", to="only")],
)


def file_name(published: str) -> str:
    return f"rizddz_{published}.zip"


def published(page: str) -> tuple[str, str]:
    """(the date of the data as yyyymmdd, the address of bpi.zip) from the index page."""
    d, link = _DATE.search(page), _LINK.search(page)
    if not d or not link:
        raise RuntimeError(f"[{NAME}] the index page names no date or no bpi.zip")
    return f"{d[3]}{int(d[2]):02d}{int(d[1]):02d}", urljoin(INDEX, link[1])


def run(product: str, opts: Options) -> list[str]:
    """Download the register if its date is not on disk. Returns the file names written (in a dry
    run: the layers that would be asked for)."""
    unknown = [x for x in opts.items(LAYERS) if x not in LAYERS]
    if unknown:
        raise SystemExit(f"{NAME}: unknown layer {unknown[0]!r} (known: {', '.join(LAYERS)})")
    if opts.dry_run:
        return list(LAYERS)
    sess = calm_session()
    r = sess.get(INDEX, timeout=60)
    r.raise_for_status()
    date, url = published(r.text)
    name = file_name(date)
    if (source_dir(NAME) / "files" / name).exists():
        log.info("[%s] %s is on disk already", NAME, name)
        return []
    f = sess.get(url, timeout=300)
    f.raise_for_status()
    data = f.content
    try:
        members = zipfile.ZipFile(io.BytesIO(data)).namelist()
    except zipfile.BadZipFile as e:
        raise RuntimeError(f"[{NAME}] bpi.zip is not a zip file ({len(data)} bytes)") from e
    if "BPI.XML" not in members:
        raise RuntimeError(f"[{NAME}] bpi.zip holds no BPI.XML ({members})")
    save_raw(data, NAME, name)
    log.info("[%s] %s, %.1f MB", NAME, name, len(data) / 1e6)
    return [name]
