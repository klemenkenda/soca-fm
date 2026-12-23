"""OpenStreetMap: the points of interest of Slovenia, from the extract that Geofabrik makes every night.

``slovenia-latest-free.shp.zip`` holds every layer (0.8 GB). A zip keeps its table of contents at the
end, so the two layers of points of interest (one of points, one of outlines) are read with a few
requests for parts of the file, about 5 MB. They are kept as a small zip of their own under the date of
the extract: ``raw/osm/files/pois_<yyyymmdd>.zip``; a date on disk is not fetched again.

Attributes: ``osm_id``, ``fclass`` (the kind of place, e.g. ``fire_station``), ``name``. The importer
(``soca_fm.infra.stations``) reads the newest file. Used only where no official register is open
(D-101): the data are under the ODbL (share-alike) and must stay separable.

Product ``power``: power plants and airfields, which the shapefiles lack. They are only in the whole extract
(``slovenia-latest.osm.pbf``, 0.3 GB, checked against its MD5), which is read once and thrown away, at most once a month; what is kept is
``raw/osm/files/power_<yyyymmdd>.jsonl`` (about 0.5 MB): kind of object, id, a few tags, the middle and how far
the outline reaches from it. The tag ``operator`` is left out: for small plants it is often a person. Needs the
extra ``osm`` (``pip install -e ".[osm]"``). The importer is ``soca_fm.infra.plants``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import logging
import math
import re
import tempfile
import zipfile
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from .common import get_session, save_raw, source_dir
from .contract import Alias, Connector, Options, Product

NAME = "osm"
DOMAIN = "static"
DESCRIPTION = "OpenStreetMap: points of interest, power plants and airfields of Slovenia (Geofabrik's extract)"
AUTH = None
PROVENANCE = dict(
    publisher="OpenStreetMap contributors; extract by Geofabrik GmbH",
    landing="https://download.geofabrik.de/europe/slovenia.html",
    endpoints=[
        "https://download.geofabrik.de/europe/slovenia/slovenia-latest-free.shp.zip",
        "https://download.geofabrik.de/europe/slovenia-latest.osm.pbf",
    ],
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
PBF = "https://download.geofabrik.de/europe/slovenia-latest.osm.pbf"
MONTH = dt.timedelta(days=30)  # the least age of the plants and airfields on disk before 0.3 GB are fetched again
TAGS = re.compile(r"(plant|generator)(:.*)?|power|aeroway|name|location|disused|abandoned|icao")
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
    products=[Product("pois", mode="backfill", chunked=False), Product("power", mode="backfill", chunked=False)],
    # not in the scheduler's download queue: ``infra again stations`` and ``again plants`` fetch and import (D-194)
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


def wanted(tags: dict[str, str]) -> bool:
    return tags.get("power") in ("plant", "generator") or tags.get("aeroway") in ("aerodrome", "airstrip")


def read_power(path: Path) -> list[dict[str, Any]]:
    """Plants, generators and airfields: {id, tags, lon, lat, reach in metres}. Three passes, so that only the
    positions that are needed are held in memory."""
    import osmium

    found: list[tuple[str, int, dict[str, str], Any]] = []
    ways: dict[int, list[int]] = {}
    for o in osmium.FileProcessor(str(path)).with_filter(osmium.filter.KeyFilter("power", "aeroway")):
        tags = dict(o.tags)
        if not wanted(tags):
            continue
        kind = o.type_str()
        if kind == "n":
            shape: Any = [(o.location.lon, o.location.lat)]
        elif kind == "w":
            shape = [n.ref for n in o.nodes]
        else:
            shape = [m.ref for m in o.members if m.type == "w" and m.role != "inner"]
            ways.update((w, []) for w in shape)
        found.append((kind, o.id, {k: v for k, v in tags.items() if TAGS.fullmatch(k)}, shape))
    if ways:
        for w in osmium.FileProcessor(str(path), osmium.osm.WAY).with_filter(osmium.filter.IdFilter(ways)):
            ways[w.id] = [n.ref for n in w.nodes]
    need = {n for kind, _i, _t, shape in found if kind == "w" for n in shape} | {n for w in ways.values() for n in w}
    at: dict[int, tuple[float, float]] = {}
    if need:
        for n in osmium.FileProcessor(str(path), osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need)):
            at[n.id] = (n.location.lon, n.location.lat)
    out = []
    for kind, number, tags, shape in found:
        if kind == "r":
            shape = [n for w in shape for n in ways[w]]
        points = shape if kind == "n" else [at[n] for n in dict.fromkeys(shape) if n in at]
        if not points:
            continue
        lon, lat = (sum(p[i] for p in points) / len(points) for i in (0, 1))
        k = 111_200 * math.cos(math.radians(lat))
        reach = max(math.hypot((x - lon) * k, (y - lat) * 111_200) for x, y in points)
        out.append({"id": f"{kind}{number}", "tags": tags, "lon": round(lon, 6), "lat": round(lat, 6), "reach": round(reach)})
    return out


def run_power(force: bool = False) -> list[str]:
    """Not when the newest file is younger than ``MONTH`` (then nothing is asked at all), nor when the server has
    no newer extract than the one on disk. ``--force`` fetches in any case."""
    held = max((p.name for p in (source_dir(NAME) / "files").glob("power_*.jsonl")), default=None)
    if held and not force:
        age = dt.datetime.now(dt.UTC) - dt.datetime.strptime(held, "power_%Y%m%d.jsonl").replace(tzinfo=dt.UTC)
        if age < MONTH:
            log.info("[%s] %s is %d days old: a new one after %d", NAME, held, age.days, MONTH.days)
            return []
    sess = get_session()
    import osmium  # noqa: F401  before 0.3 GB are fetched for nothing

    head = sess.head(PBF, allow_redirects=True, timeout=60)
    head.raise_for_status()
    day = parsedate_to_datetime(head.headers["Last-Modified"]).astimezone(dt.UTC)
    name = f"power_{day:%Y%m%d}.jsonl"
    if (source_dir(NAME) / "files" / name).exists() and not force:
        log.info("[%s] %s is on disk already", NAME, name)
        return []
    r = sess.get(PBF + ".md5", timeout=60)
    r.raise_for_status()
    digest = hashlib.md5(usedforsecurity=False)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "slovenia.osm.pbf"
        with sess.get(PBF, stream=True, timeout=120) as answer, path.open("wb") as f:
            answer.raise_for_status()
            for block in answer.iter_content(1 << 20):
                digest.update(block)
                f.write(block)
        if digest.hexdigest() != r.text.split()[0]:
            raise RuntimeError(f"[{NAME}] the extract does not have the checksum that is given for it")
        rows = read_power(path)
    data = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows).encode()
    save_raw(data, NAME, name)
    log.info("[%s] %s, %d objects", NAME, name, len(rows))
    return [name]


def run(product: str, opts: Options) -> list[str]:
    """Fetch the layers if the newest extract is not on disk. Returns the file names written."""
    if opts.dry_run:
        return [product]
    if product == "power":
        return run_power(opts.force)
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
