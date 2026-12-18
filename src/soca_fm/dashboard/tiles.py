"""Background map tiles from GURS (Geodetska uprava RS), cached on disk.

GURS publishes its national maps as WMS (EPSG:3857 supported) but the service often
answers 504 after 30 s. The dashboard therefore fetches each 256 px tile once (with
retries), stores it under data/dashboard/tiles/<map>/<z>/<x>/<y>.jpg and serves it from
there; a background job pre-fetches the country at low zoom levels, gently.

Map "gurs-topo" picks the GURS layer by zoom: DPK 2500 → 1000 → 500 → 250 → DTK 50.
Only tiles over Slovenia are served. Data: © GURS, CC BY 4.0.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path

import requests

from ..ingest.common import DATA_DIR

WMS = "https://ipi.eprostor.gov.si/wms-si-gurs-dts/wms"
CACHE = DATA_DIR / "dashboard" / "tiles"
HEADERS = {"User-Agent": "soca-fm-dashboard/0.1 (research data portal, tile cache)"}
SI = (13.2, 45.3, 16.75, 46.98)   # lon/lat bbox with a margin
MAX_Z = 17
log = logging.getLogger(__name__)
_upstream = threading.BoundedSemaphore(4)   # be gentle with the GURS server


def layer_for(name: str, z: int) -> str | None:
    if name != "gurs-topo":
        return None
    # each overview map renders only within its scale range (z8 ≈ 1:2.2M, z9 ≈ 1:1.1M)
    if z <= 8:
        return "SI.GURS.DK:DPK2500"
    if z == 9:
        return "SI.GURS.DK:DPK1000"
    if z == 10:
        return "SI.GURS.DK:DPK500"
    if z <= 12:
        return "SI.GURS.DK:DPK250"
    return "SI.GURS.DK:DTK50"


def _tile_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """EPSG:3857 bbox of an XYZ tile."""
    r = 20037508.342789244
    size = 2 * r / (1 << z)
    return -r + x * size, r - (y + 1) * size, -r + (x + 1) * size, r - y * size


def _lonlat(z: int, x: float, y: float) -> tuple[float, float]:
    n = 1 << z
    lon = x / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lon, lat


def in_slovenia(z: int, x: int, y: int) -> bool:
    w, n = _lonlat(z, x, y)
    e, s = _lonlat(z, x + 1, y + 1)
    return not (e < SI[0] or w > SI[2] or n < SI[1] or s > SI[3])


def tile(name: str, z: int, x: int, y: int) -> bytes | None:
    """Cached tile bytes; None if outside the served area or upstream failed."""
    layer = layer_for(name, z)
    if layer is None or not (0 <= z <= MAX_Z) or not in_slovenia(z, x, y):
        return None
    path = CACHE / name / str(z) / str(x) / f"{y}.jpg"
    if path.exists():
        return path.read_bytes()
    bbox = ",".join(f"{v:.3f}" for v in _tile_bounds(z, x, y))
    params = {"service": "WMS", "request": "GetMap", "version": "1.3.0", "layers": layer, "styles": "",
              "crs": "EPSG:3857", "bbox": bbox, "width": 256, "height": 256, "format": "image/jpeg"}
    for attempt in range(3):
        with _upstream:
            try:
                r = requests.get(WMS, params=params, headers=HEADERS, timeout=40)
            except requests.RequestException as e:
                log.debug("GURS %s z%d: %s", layer, z, e)
                r = None
        if r is not None and r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(r.content)
            tmp.replace(path)
            return r.content
        time.sleep(1 + attempt * 2)
    return None


def prefetch(name: str = "gurs-topo", zooms=range(8, 13), pause_s: float = 0.8) -> None:
    """Fill the cache for the whole country at overview zooms (runs once per start, skips cached tiles)."""
    def xy(z, lon, lat):
        n = 1 << z
        x = int((lon + 180) / 360 * n)
        y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
        return x, y
    done = failed = 0
    for z in zooms:
        x0, y0 = xy(z, SI[0], SI[3])
        x1, y1 = xy(z, SI[2], SI[1])
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                if (CACHE / name / str(z) / str(x) / f"{y}.jpg").exists():
                    continue
                if tile(name, z, x, y) is None:
                    failed += 1
                else:
                    done += 1
                time.sleep(pause_s)
    log.info("GURS tiles prefetched: %d new, %d failed", done, failed)
