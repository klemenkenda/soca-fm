"""Geography helpers: Slovenia bbox, the 12 statistical regions (NUTS3),
key towns/stations, and a regular point grid clipped to the country border.

Boundaries come from Eurostat GISCO (NUTS 2021, 1:20M, EPSG:4326) and are cached.
No shapely dependency: a small ray-casting point-in-polygon is used.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

from .common import cached_download

# lon_min, lat_min, lon_max, lat_max
SI_BBOX = (13.37, 45.42, 16.61, 46.88)

NUTS3_URL = ("https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/"
             "NUTS_RG_20M_2021_4326_LEVL_3.geojson")


@dataclass(frozen=True)
class Point:
    id: str
    name: str
    lat: float
    lon: float
    elevation: float | None = None


# Representative locations: regional capitals + climatologically distinct sites
# (alpine, karst, coast, Pannonian plain). Coordinates rounded to ~1 km.
TOWNS: list[Point] = [
    Point("ljubljana", "Ljubljana", 46.056, 14.508, 295),
    Point("maribor", "Maribor", 46.554, 15.646, 275),
    Point("celje", "Celje", 46.236, 15.268, 240),
    Point("kranj", "Kranj", 46.239, 14.356, 385),
    Point("koper", "Koper", 45.548, 13.730, 3),
    Point("novo_mesto", "Novo mesto", 45.804, 15.169, 200),
    Point("murska_sobota", "Murska Sobota", 46.662, 16.166, 190),
    Point("nova_gorica", "Nova Gorica", 45.956, 13.648, 92),
    Point("slovenj_gradec", "Slovenj Gradec", 46.510, 15.080, 410),
    Point("trbovlje", "Trbovlje", 46.155, 15.053, 300),
    Point("krsko", "Krško", 45.959, 15.492, 165),
    Point("postojna", "Postojna", 45.775, 14.214, 555),
    Point("kredarica", "Kredarica (Triglav)", 46.379, 13.849, 2514),
    Point("ratece", "Rateče-Planica", 46.497, 13.713, 864),
    Point("bilje", "Bilje", 45.896, 13.624, 55),
    Point("kocevje", "Kočevje", 45.643, 14.863, 467),
    Point("crnomelj", "Črnomelj", 45.572, 15.189, 157),
    Point("bovec", "Bovec", 46.338, 13.552, 452),
    Point("velenje", "Velenje", 46.359, 15.111, 396),
    Point("ptuj", "Ptuj", 46.420, 15.870, 225),
]


@lru_cache(maxsize=1)
def nuts3_regions() -> dict[str, dict]:
    """{NUTS_ID: {"name": str, "polygons": [[ring, ...], ...]}} for Slovenia."""
    path = cached_download(NUTS3_URL, "NUTS_RG_20M_2021_4326_LEVL_3.geojson")
    gj = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for f in gj["features"]:
        p = f["properties"]
        if p.get("CNTR_CODE") != "SI":
            continue
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        out[p["NUTS_ID"]] = {"name": p["NAME_LATN"], "polygons": polys}
    return out


def region_geojson(nuts_id: str) -> dict:
    """GeoJSON geometry (MultiPolygon) of one region — for zonal-stat APIs."""
    return {"type": "MultiPolygon", "coordinates": nuts3_regions()[nuts_id]["polygons"]}


COUNTRY_URL = ("https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/"
               "NUTS_RG_03M_2021_4326_LEVL_0.geojson")


def country_outline() -> dict:
    """Slovenia's border (NUTS0, 1:3M, EPSG:4326) as a GeoJSON geometry — for map display."""
    import json
    path = cached_download(COUNTRY_URL, "NUTS_RG_03M_2021_4326_LEVL_0.geojson")
    for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
        if f["properties"].get("NUTS_ID") == "SI":
            return f["geometry"]
    return country_geojson()


def outline_bands(distances_km=(10, 13, 17, 22, 28, 35, 44, 55, 70)) -> dict:
    """Rounded buffers around Slovenia for the map's fading veil:
    {"border": geometry, "bands": [{"km": d, "geometry": ...}, ...]} (GeoJSON, EPSG:4326).
    Buffers are computed in a local equal-distance plane centred on Slovenia (error << 1 % here)."""
    import math
    from shapely.geometry import mapping, shape
    from shapely.ops import transform
    lon0, lat0 = 14.8, 46.1
    kx, ky = 111.32 * math.cos(math.radians(lat0)), 110.57
    fwd = lambda x, y, z=None: ((x - lon0) * kx, (y - lat0) * ky)
    inv = lambda x, y, z=None: (x / kx + lon0, y / ky + lat0)
    border = country_outline()
    si = transform(fwd, shape(border)).buffer(0)
    bands = []
    for d in distances_km:
        g = si.buffer(d, quad_segs=24).simplify(0.25)   # round joins, ~250 m vertex tolerance
        bands.append({"km": d, "geometry": mapping(transform(inv, g))})
    return {"border": border, "bands": bands}


def country_geojson() -> dict:
    polys = [p for r in nuts3_regions().values() for p in r["polygons"]]
    return {"type": "MultiPolygon", "coordinates": polys}


def _in_ring(lon: float, lat: float, ring) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-300) + xi:
            inside = not inside
        j = i
    return inside


def point_region(lon: float, lat: float) -> str | None:
    """NUTS3 id containing the point, or None if outside Slovenia."""
    for rid, r in nuts3_regions().items():
        for poly in r["polygons"]:
            if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                return rid
    return None


def _ring_centroid(ring):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    a *= 0.5
    return (cx / (6 * a), cy / (6 * a), abs(a)) if a else (ring[0][0], ring[0][1], 0.0)


def region_centroids() -> list[Point]:
    """Area-weighted centroid of each statistical region (outer rings)."""
    pts = []
    for rid, r in sorted(nuts3_regions().items()):
        tot = sx = sy = 0.0
        for poly in r["polygons"]:
            x, y, a = _ring_centroid([tuple(c[:2]) for c in poly[0]])
            sx += x * a
            sy += y * a
            tot += a
        pts.append(Point(rid, r["name"], round(sy / tot, 4), round(sx / tot, 4)))
    return pts


def grid_points(step_deg: float = 0.25) -> list[Point]:
    """Regular lat/lon grid clipped to Slovenia (0.25° ≈ 28 km → ~35 points;
    0.1° ≈ 200 points)."""
    lon0, lat0, lon1, lat1 = SI_BBOX
    pts = []
    i = 0
    lat = lat0 + step_deg / 2
    while lat < lat1:
        lon = lon0 + step_deg / 2
        while lon < lon1:
            rid = point_region(lon, lat)
            if rid:
                pts.append(Point(f"g{step_deg:g}_{lat:.3f}_{lon:.3f}", rid,
                                 round(lat, 4), round(lon, 4)))
                i += 1
            lon += step_deg
        lat += step_deg
    return pts


def resolve_points(spec: str) -> list[Point]:
    """CLI helper. spec ∈ {'towns', 'regions', 'grid:0.25', 'all', '<town id>',
    '<NUTS3 id>'} or a comma-separated combination."""
    out: list[Point] = []
    for part in spec.split(","):
        part = part.strip()
        if part == "towns":
            out += TOWNS
        elif part == "regions":
            out += region_centroids()
        elif part.startswith("grid"):
            step = float(part.split(":", 1)[1]) if ":" in part else 0.25
            out += grid_points(step)
        elif part == "all":
            out += TOWNS + region_centroids() + grid_points(0.25)
        elif part in {t.id for t in TOWNS}:
            out += [t for t in TOWNS if t.id == part]
        elif part.startswith("SI0"):
            out += [c for c in region_centroids() if c.id == part]
        else:
            raise ValueError(f"unknown point set {part!r} (towns|regions|grid[:step]|all|<town id>|<NUTS3 id>)")
    return out


def grid_to_wgs84(north, east, old: bool):
    """Slovenian national grid -> lat, lon. ``old``: D48/GK (EPSG:3912), else D96/TM (EPSG:3794)."""
    import numpy as np

    a, f = (6377397.155, 1 / 299.1528128) if old else (6378137.0, 1 / 298.257222101)
    e2 = f * (2 - f); ep = e2 / (1 - e2)
    x, m = (np.asarray(east, float) - 5e5) / .9999, (np.asarray(north, float) + 5e6) / .9999
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - (1 - e2) ** .5) / (1 + (1 - e2) ** .5)
    p = (mu + (1.5 * e1 - 27 * e1 ** 3 / 32) * np.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * np.sin(4 * mu)
         + 151 * e1 ** 3 / 96 * np.sin(6 * mu))
    s, c, t = np.sin(p), np.cos(p), np.tan(p)
    n, r = a / np.sqrt(1 - e2 * s * s), a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    T, C, D = t * t, ep * c * c, x / n
    la = p - n * t / r * (D ** 2 / 2 - (5 + 3 * T + 10 * C - 4 * C * C - 9 * ep) * D ** 4 / 24)
    lo = np.radians(15) + (D - (1 + 2 * T + C) * D ** 3 / 6) / c
    if not old:                                                # D96 is ETRS89: same as GPS for a map
        return np.degrees(la), np.degrees(lo)
    n = a / np.sqrt(1 - e2 * np.sin(la) ** 2)                  # to geocentric, seven-parameter shift, and back
    g = np.array([n * np.cos(la) * np.cos(lo), n * np.cos(la) * np.sin(lo), n * (1 - e2) * np.sin(la)])
    rx, ry, rz = np.radians(np.array([3.085957, 5.469110, -11.020289]) / 3600)
    X, Y, Z = (np.array([[409.545], [72.164], [486.872]])
               + (1 + 17.919665e-6) * np.array([[1, -rz, ry], [rz, 1, -rx], [-ry, rx, 1]]) @ g.reshape(3, -1))
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f); h = np.hypot(X, Y)
    la = np.arctan2(Z, h * (1 - e2))
    for _ in range(3):
        la = np.arctan2(Z + e2 * a / np.sqrt(1 - e2 * np.sin(la) ** 2) * np.sin(la), h)
    return np.degrees(la), np.degrees(np.arctan2(Y, X))
