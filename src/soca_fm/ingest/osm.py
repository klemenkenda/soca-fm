"""OpenStreetMap: the points of interest of Slovenia, from the extract that Geofabrik makes every night.

``slovenia-latest-free.shp.zip`` holds every layer (0.8 GB). A zip keeps its table of contents at the
end, so the two layers of points of interest (one of points, one of outlines) are read with a few
requests for parts of the file, about 5 MB. They are kept as a small zip of their own under the date of
the extract: ``raw/osm/files/pois_<yyyymmdd>.zip``; a date on disk is not fetched again.

Attributes: ``osm_id``, ``fclass`` (the kind of place, e.g. ``fire_station``), ``name``. The importer
(``soca_fm.infra.stations``) reads the newest file. Used only where no official register is open
(D-101): the data are under the ODbL (share-alike) and must stay separable.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from typing import Any

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product

NAME = "osm"
DOMAIN = "static"
DESCRIPTION = "OpenStreetMap: points of interest of Slovenia (Geofabrik's extract)"
AUTH = None
PROVENANCE = dict(
    publisher="OpenStreetMap contributors; extract by Geofabrik GmbH",
    landing="https://download.geofabrik.de/europe/slovenia.html",
    endpoints=["https://download.geofabrik.de/europe/slovenia/slovenia-latest-free.shp.zip"],
    docs="https://download.geofabrik.de/osm-data-in-gis-formats-free.pdf",
    licence="Open Database License (ODbL) 1.0: attribution, and share-alike for a database made from it",
    licence_short="ODbL 1.0",
    licence_url="https://www.openstreetmap.org/copyright",
    attribution="© OpenStreetMap contributors (ODbL), https://www.openstreetmap.org/copyright",
    notes="Made by volunteers: places may be missing, out of date or slightly misplaced. What comes from it carries "
    "an origin that begins with 'osm:', so that it can be left out of what is given on under other terms: a "
    "database that holds these places must be offered under the ODbL.",
    watch=[],
    checked="2026-12-21",
)

URL = "https://download.geofabrik.de/europe/slovenia/slovenia-latest-free.shp.zip"
LAYERS = {"points": "gis_osm_pois_free_1", "areas": "gis_osm_pois_a_free_1"}
PARTS = (".shp", ".dbf")
_DATE = re.compile(r"slovenia-(\d{6})-free\.shp\.zip$")
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("pois", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: fetched by hand, when the places are wanted anew
    aliases=[Alias("--layers", to="only")],
)


class RemoteFile(io.RawIOBase):
    """A file on a server that answers requests for parts of it."""

    def __init__(self, session: Any, url: str, size: int):
        self.session, self.url, self.size, self.at = session, url, size, 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self.at = {io.SEEK_SET: 0, io.SEEK_CUR: self.at, io.SEEK_END: self.size}[whence] + offset
        return self.at

    def readinto(self, buffer: Any) -> int:
        last = min(self.size, self.at + len(buffer)) - 1
        if last < self.at:
            return 0
        r = self.session.get(self.url, headers={"Range": f"bytes={self.at}-{last}"}, timeout=120)
        r.raise_for_status()
        if r.status_code != 206 or len(r.content) != last - self.at + 1:
            raise RuntimeError(f"[{NAME}] the server does not send parts of the file (status {r.status_code})")
        buffer[: len(r.content)] = r.content
        self.at += len(r.content)
        return len(r.content)


def file_name(address: str) -> str:
    """The name on disk from the dated address that ``latest`` leads to."""
    m = _DATE.search(address)
    if not m:
        raise RuntimeError(f"[{NAME}] no date in the address of the extract: {address}")
    return f"pois_20{m[1]}.zip"


def cut(archive: zipfile.ZipFile) -> bytes:
    """A zip of the layers of points of interest alone. Reading a member checks its CRC."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for stem in LAYERS.values():
            for part in PARTS:
                z.writestr(stem + part, archive.read(stem + part))
    return out.getvalue()


def run(product: str, opts: Options) -> list[str]:
    """Fetch the layers if the newest extract is not on disk. Returns the file names written."""
    if opts.dry_run:
        return ["pois"]
    sess = get_session()
    head = sess.head(URL, allow_redirects=True, timeout=60)
    head.raise_for_status()
    name = file_name(head.url)
    if (source_dir(NAME) / "files" / name).exists():
        log.info("[%s] %s is on disk already", NAME, name)
        return []
    remote = RemoteFile(sess, head.url, int(head.headers["Content-Length"]))
    with zipfile.ZipFile(io.BufferedReader(remote, 1 << 20)) as z:
        data = cut(z)
    save_raw(data, NAME, name)
    log.info("[%s] %s, %.1f MB", NAME, name, len(data) / 1e6)
    return [name]
