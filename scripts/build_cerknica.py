"""The area and the outline of Lake Cerknica by the level at Dolenje Jezero (D-143, docs/studies/cerknica.md).

    uv run --no-project --with rasterio --with scikit-learn --with shapely --with pandas --with requests \
        python scripts/build_cerknica.py levels.csv <folder for the scenes>

``levels.csv``: ``date,level`` (cm at 5680) of the days to use, October to April, clear over the lake. Scenes that the
folder holds are not fetched again; the rest come from the open copy of Sentinel-2 at Microsoft Planetary Computer
(no login), only the window of the lake. Written: ``src/soca_fm/infra/assets/cerknica.json`` (curve with its range)
and ``cerknica_outlines.geojson`` (the largest extent and the outline every 10 cm from ``CERTAIN`` on), and for the
browser ``web/src/dashboard/lake/floor.png`` with ``floor.json`` (the level from which each pixel is water).

Water is a pixel dark in the infrared: B11 < 0.08 and B08 < 0.12. The range holds 9 of 10 errors on years that were
not used for the fit, among the ``NEAR`` dates nearest in level; its upper end reaches at least to the area that an
independent map gives (``MAP``), which is larger than ours at every level.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests
from sklearn.isotonic import IsotonicRegression

API = "https://planetarycomputer.microsoft.com/api"
BOX = (14.315, 45.705, 14.425, 45.79)
GRID = 10  # m, the pixel
TOP = 480  # cm: above it no scene was seen
CERTAIN = 250  # cm: below it the lake is scattered water and its outline is poor
NEAR = 15
# ha at 0, 20, ... 480 cm: M. Blatnik (2026), Porocilo o analizi velikosti Cerkniskega jezera, ZRC SAZU, table 2
MAP = [0, 0, 61, 62, 64, 68, 122, 193, 274, 303, 335, 415, 527, 689, 970, 1177, 1332, 1558, 1701, 1790, 1843, 1910, 1996,
       2069, 2135]  # fmt: skip
BAD = [0, 1, 3, 8, 9, 10, 11]  # classes of the scene map: no data, cloud, shadow, snow
ASSETS = Path(__file__).parent.parent / "src" / "soca_fm" / "infra" / "assets"
FLOOR = Path(__file__).parent.parent / "web" / "src" / "dashboard" / "lake"


def window(href: str, smooth: bool = False) -> tuple[Any, Any]:
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds

    with rasterio.open(href) as r:
        w, s, e, n = (round(v / 20) * 20 for v in transform_bounds("EPSG:4326", r.crs, *BOX))
        shape = (int((n - s) / GRID), int((e - w) / GRID))
        how = Resampling.bilinear if smooth else Resampling.nearest
        a = r.read(1, window=from_bounds(w, s, e, n, r.transform), out_shape=shape, resampling=how)
        return a, rasterio.transform.from_origin(w, n, GRID, GRID)


def fetch(day: str, out: Path) -> None:
    token = requests.get(f"{API}/sas/v1/token/sentinel-2-l2a", timeout=30).json()["token"]
    ask = {"collections": ["sentinel-2-l2a"], "bbox": [14.36, 45.74, 14.38, 45.76], "limit": 10,
           "datetime": f"{day}T00:00:00Z/{day}T23:59:59Z"}  # fmt: skip
    found = requests.post(f"{API}/stac/v1/search", json=ask, timeout=60).json()["features"]
    scenes = [(window(f["assets"]["SCL"]["href"] + "?" + token)[0], f) for f in found if "T33TVL" in f["id"]]
    scl, f = min(scenes, key=lambda s: float((s[0] == 0).mean()))
    offset = 1000 if float(f["properties"]["s2:processing_baseline"]) >= 4 else 0
    bands = {n: window(f["assets"][b]["href"] + "?" + token, b == "B11")[0].astype("i4") - offset
             for b, n in (("B03", "green"), ("B08", "nir"), ("B11", "swir16"))}  # fmt: skip
    np.savez(out, scl=scl.astype("u1"), **{n: a.clip(0, 20000).astype("u2") for n, a in bands.items()})


def floor(green: Any, nir: Any, bad: Any) -> Any:
    """The lake floor: the largest connected patch that was water at least twice, its holes filled."""
    from scipy import ndimage as ni

    wet = ni.binary_opening((((green - nir) / (green + nir + 1.0) > 0) & ~bad).sum(0) >= 2)
    label, _ = ni.label(ni.binary_closing(wet, iterations=4))
    size = np.bincount(label.ravel())
    size[0] = 0
    return ni.binary_fill_holes(label == size.argmax())


def shapes_of(mask: Any, transform: Any, least: float) -> dict[str, Any]:
    from rasterio.features import shapes
    from rasterio.warp import transform_geom
    from shapely.geometry import MultiPolygon, Polygon, mapping, shape
    from shapely.ops import unary_union

    parts = [shape(g) for g, _ in shapes(mask.astype("u1"), mask=mask, transform=transform)]
    whole = unary_union([p.simplify(GRID) for p in parts if p.area >= least]).buffer(0)
    kept = [Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area >= least])
            for p in getattr(whole, "geoms", [whole]) if p.area >= least]  # fmt: skip
    geom = mapping(MultiPolygon(kept))
    return dict(transform_geom("EPSG:32633", "EPSG:4326", geom, precision=5))


def picture(at: Any, grid: Any) -> None:
    """The level from which each pixel is water, as one grey picture for the browser: cm / 5, 255 outside the lake.
    From ``CERTAIN`` on without patches and holes under 1 ha, like the outlines."""
    import rasterio
    from rasterio.features import sieve
    from rasterio.warp import transform

    clean = np.where(at < CERTAIN, at, np.inf)
    for s in range(CERTAIN, TOP + 1, 5):
        wet = sieve((at <= s).astype("u1"), 100, connectivity=4).astype(bool)
        clean[wet & np.isinf(clean)] = s
    lake = np.isfinite(at)
    grey = np.where(np.isfinite(clean) & lake, clean / 5, 255).astype("u1")
    FLOOR.mkdir(parents=True, exist_ok=True)
    h, w = grey.shape
    about = {"driver": "PNG", "height": h, "width": w, "count": 1, "dtype": "uint8"}
    with rasterio.open(FLOOR / "floor.png", "w", **about) as out:
        out.write(grey, 1)
    (FLOOR / "floor.png.aux.xml").unlink(missing_ok=True)
    x, y = zip(*(grid * p for p in ((0, 0), (w, 0), (w, h), (0, h))), strict=True)
    lon, lat = transform("EPSG:32633", "EPSG:4326", x, y)
    corners = [[round(a, 6), round(b, 6)] for a, b in zip(lon, lat, strict=True)]
    note = {"corners": corners, "order": "top left, top right, bottom right, bottom left", "width": w, "height": h,
            "crs": "EPSG:32633", "origin": [grid.c, grid.f], "pixel_m": GRID, "cm_per_step": 5, "outside": 255}  # fmt: skip
    (FLOOR / "floor.json").write_text(json.dumps(note, indent=1) + "\n", encoding="utf-8", newline="\n")


def main(levels: str, folder: str) -> None:
    table = pd.read_csv(levels, dtype={"date": str}).sort_values("date")
    held = Path(folder)
    for day in table["date"]:
        if not (held / f"{day}.npz").exists():
            fetch(day, held / f"{day}.npz")
    scenes = [np.load(held / f"{d}.npz") for d in table["date"]]
    green, nir, swir = (np.array([z[k] for z in scenes], "i4") for k in ("green", "nir", "swir16"))
    bad = np.isin(np.array([z["scl"] for z in scenes]), BAD)
    lake = floor(green, nir, bad)
    water, seen = (((swir < 800) & (nir < 1200)) & ~bad)[:, lake], ~bad[:, lake]
    h, area = table["level"].to_numpy(float), water.sum(1) / 100 / seen.mean(1)
    year = table["date"].str[:4].to_numpy()

    def curve(use: Any) -> Any:
        return IsotonicRegression(out_of_bounds="clip").fit(h[use], area[use])

    error = np.zeros(len(h))
    for y in np.unique(year):
        error[year == y] = area[year == y] - curve(year != y).predict(h[year == y])
    x = np.arange(0, TOP + 1, 10)
    mid = np.convolve(np.pad(curve(slice(None)).predict(x), 1, "edge"), [0.25, 0.5, 0.25], "valid")
    near = [error[np.argsort(np.abs(h - v))[:NEAR]] for v in x]
    most = lake.sum() / 100
    low = np.maximum.accumulate((mid + [min(np.quantile(e, 0.05), 0) for e in near]).clip(0))
    high = np.maximum.accumulate((mid + [max(np.quantile(e, 0.95), 0) for e in near]).clip(None, most))
    np.minimum(low, mid, out=low), np.maximum(high, mid, out=high)
    high = np.maximum(high, np.interp(x, np.arange(len(MAP)) * 20, MAP))
    rows = [[int(a), *(round(float(v)) for v in r)] for a, *r in zip(x, mid, low, high, strict=True)]
    about = {"dates": len(h), "first": table["date"].iloc[0], "last": table["date"].iloc[-1], "extent_ha": round(float(most)),
             "mean_error_ha": round(float(np.abs(error).mean())), "certain_from_cm": CERTAIN, "top_cm": TOP}  # fmt: skip
    ASSETS.mkdir(exist_ok=True)
    text = json.dumps({**about, "columns": ["level_cm", "area_ha", "low_ha", "high_ha"]}, indent=1)
    lines = ",\n  ".join(json.dumps(r) for r in rows)
    (ASSETS / "cerknica.json").write_text(f'{text[:-2]},\n "curve": [\n  {lines}\n ]\n}}\n', encoding="utf-8", newline="\n")

    # the level from which each pixel is water: the one that contradicts the fewest scenes
    steps = np.arange(0, TOP + 1, 10)
    cost = np.array([((water != (h[:, None] >= s)) & seen).sum(0) for s in steps])
    floods = (steps[cost.argmin(0)] + steps[len(steps) - 1 - cost[::-1].argmin(0)]) / 2
    at = np.full(lake.shape, np.inf)
    at[lake] = floods
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds

    w, _, _, n = transform_bounds("EPSG:4326", "EPSG:32633", *BOX)
    grid = from_origin(round(w / 20) * 20, round(n / 20) * 20, GRID, GRID)
    out = [{"type": "Feature", "properties": {"level_cm": None}, "geometry": shapes_of(lake, grid, 10_000)}]
    out += [{"type": "Feature", "properties": {"level_cm": int(s)}, "geometry": shapes_of(at <= s, grid, 10_000)}
            for s in range(CERTAIN, TOP + 1, 10)]  # fmt: skip
    body = ",\n".join(json.dumps(f, separators=(",", ":")) for f in out)
    path = ASSETS / "cerknica_outlines.geojson"
    path.write_text(f'{{"type":"FeatureCollection","features":[\n{body}\n]}}\n', encoding="utf-8", newline="\n")
    picture(at, grid)
    print(json.dumps(about), f"{path.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    main(*sys.argv[1:])
