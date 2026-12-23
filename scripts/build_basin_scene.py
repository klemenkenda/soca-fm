"""Paints the landscape of the dashboard "basin" (D-189): the Ljubljana basin from above Golovec, looking north.

The shape is computed from terrain heights (Copernicus DEM GLO-30, which we hold as part of the source ``static``).
Woods, fields, houses and snow are painted by slope, height and distance from the centre, so they are no map.

    python scripts/build_basin_scene.py crop <folder of the DEM tiles> heights.npz      # where the tiles are
    python scripts/build_basin_scene.py paint heights.npz web/src/dashboard/basin

Two pictures come out: ``land.webp`` with a transparent sky, and ``depth.png``, small and without loss: how high above
the sea each point is (red, green: metres) and how far away (blue: the logarithm). With it the page lays the haze.
Needs numpy and Pillow only.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from build_burja_scene import bilinear, noise, smooth, tile

TILE = "Copernicus_DSM_COG_10_N{}_00_E014_00_DEM.tif"
NORTH, WEST, CELL = 46.5, 14.15, 1 / 3600
DOWN = 111_200 * CELL
ACROSS = 111_320 * np.cos(np.radians(46.1)) * CELL

EYE = (46.012, 14.522, 1000.0)  # degrees and metres above the sea: in the air, above Golovec
LOOKS, WIDE = -2.5, 47.0  # degrees: the way we look, and how much is seen
WIDTH, HEIGHT, HORIZON = 1600, 720, 0.33
CENTRE = (46.0555, 14.508)  # of the city
SMALL = 3  # the depth is so many times smaller
PLACES = {
    "krvavec": (46.2973, 14.5333, 1742),
    "bezigrad": (46.0655, 14.5124, 299),
    "smarna": (46.1296, 14.4613, 669),
    "topol": (46.0941, 14.3713, 692),
}


def crop(folder: Path, to: Path) -> None:
    north, south = (tile(folder / TILE.format(n)) for n in (46, 45))
    np.savez_compressed(to, z=np.round(np.concatenate([north[1800:], south[:360]])[:, 540:3420]).astype("i2"))


def colour(*rgb: int) -> np.ndarray:
    return np.array(rgb, "f4") / 255


def paint(heights: Path, to: Path) -> None:
    from PIL import Image

    z = np.load(heights)["z"].astype("f4")
    gy, gx = np.gradient(z, DOWN, ACROSS)
    steep = np.degrees(np.arctan(np.hypot(gx, gy))).astype("f4")
    eye = EYE[2]

    def metres(lat: float, lon: float) -> tuple[float, float]:
        return (lon - EYE[1]) / CELL * ACROSS, (lat - EYE[0]) / CELL * DOWN

    def ground(x, y):  # metres east and north of the eye
        return (NORTH - EYE[0]) / CELL - y / DOWN, (EYE[1] - WEST) / CELL + x / ACROSS

    cx, cy = metres(*CENTRE)

    def town(x, y, r, c):
        """0 to 1: how closely houses stand. Close in the middle, along the roads out of it, and in villages."""
        away = np.hypot((x - cx) / 1.05, y - cy)
        angle = np.arctan2(y - cy, x - cx)
        arms = sum(
            np.exp(-(((angle - np.radians(a) + np.pi) % (2 * np.pi) - np.pi) ** 2) / 0.018)
            for a in (82, 128, 38, -5, 215)
        )
        core = 1 - smooth(2600, 6200, away + 1500 * (noise(x, y, 900) - 0.5) - 2600 * np.minimum(arms, 1))
        village = smooth(0.74, 0.82, noise(x + 333, y, 1100)) * 0.8
        return np.maximum(core, village) * (1 - smooth(4, 9, bilinear(steep, r, c))) * (bilinear(z, r, c) < 480)

    def wooded(x, y, r, c):
        s, h = bilinear(steep, r, c), bilinear(z, r, c)
        patch = 0.6 * noise(x, y, 420) + 0.4 * noise(x, y, 130)
        slope = smooth(4, 10, s + 8 * (patch - 0.5)) * (1 - smooth(36, 44, s) * smooth(900, 1300, h))
        return np.maximum(slope, smooth(0.62, 0.70, patch)) * (1 - smooth(1550, 1800, h + 220 * (patch - 0.5)))

    def house(x, y):
        """Blocks of houses: 0 is a street or a garden, more is the height of a roof in metres."""
        u, v = x * 0.97 + y * 0.24, y * 0.97 - x * 0.24
        i, j = np.floor(u / 34), np.floor(v / 46)
        own = noise(i * 91.7, j * 57.3, 1.0)
        tall = noise(i * 13.1 + 400, j * 77.7, 1.0)
        inside = (np.mod(u, 34) < 24) & (np.mod(v, 46) < 30) & (own > 0.42)
        return inside * (6 + 9 * own + 14 * (tall > 0.95)), own

    def surface(x, y):
        r, c = ground(x, y)
        close = town(x, y, r, c)
        w = wooded(x, y, r, c) * (1 - np.minimum(1, close * 1.4))
        crowns = 10 * noise(x, y, 17) + 6 * noise(x + 999, y, 8)
        roof, own = house(x, y)
        return bilinear(z, r, c) + w * crowns + roof * (close > 0.25 + 0.5 * own)

    focus = WIDTH / 2 / np.tan(np.radians(WIDE / 2))
    side = np.arctan((np.arange(WIDTH) + 0.5 - WIDTH / 2) / focus)[:, None]
    way, straight = np.radians(LOOKS) + side, np.cos(side)
    d = np.geomspace(900, 52_000, 2600)[None, :]
    x, y = d * np.sin(way), d * np.cos(way)
    r, c = ground(x, y)
    inside = (r > 1) & (r < z.shape[0] - 2) & (c > 1) & (c < z.shape[1] - 2)
    line = np.where(inside, focus * (surface(x, y) - eye - d * d / 1.5e7) / (d * straight), -1e9)
    top = np.maximum.accumulate(line, axis=1)
    rows = HORIZON * HEIGHT - (np.arange(HEIGHT) + 0.5)
    far = np.empty((HEIGHT, WIDTH), "f4")
    for i in range(WIDTH):
        n = np.searchsorted(top[i], rows)
        k = np.clip(n, 1, d.shape[1] - 1)
        a, b = top[i][k - 1], top[i][k]
        part = np.clip((rows - a) / np.maximum(b - a, 1e-6), 0, 1)
        far[:, i] = np.where(n >= d.shape[1], np.nan, d[0][k - 1] + (d[0][k] - d[0][k - 1]) * part)
    sky = np.isnan(far)
    far = np.where(sky, 1.0, far)
    x, y = far * np.sin(way.T), far * np.cos(way.T)
    r, c = ground(x, y)
    height = bilinear(z, r, c)

    # winter light from the south-west, behind the left shoulder
    e = np.maximum(6.0, far * 0.0012)
    here = surface(x, y)
    nx, ny = (here - surface(x + e, y)) / e, (here - surface(x, y + e)) / e
    sun = np.array([-0.62, -0.50, 0.60]) / np.linalg.norm([-0.62, -0.50, 0.60])
    light = np.clip((0.9 * nx * sun[0] + 0.9 * ny * sun[1] + sun[2]) / np.sqrt(nx**2 + ny**2 + 1), 0, 1)

    fine, broad = noise(x, y, 14)[..., None], noise(x, y, 260)[..., None]
    trees = (colour(48, 60, 42) * (1 - broad) + colour(104, 88, 62) * broad) * (0.72 + 0.5 * fine)
    rock = colour(150, 148, 143) * (0.7 + 0.4 * noise(x - y, height * 1.4, 60)[..., None])
    strip = np.floor((x * 0.9 + y * 0.42) / 130 + 2.5 * noise(x, y, 1500))
    lane = np.floor((y * 0.9 - x * 0.42) / 420 + 2 * noise(x + 50, y, 1700))
    kind = noise(strip * 17.3, lane * 41.9, 1.0)[..., None]
    field = np.where(
        kind < 0.5, colour(122, 128, 80), np.where(kind < 0.75, colour(154, 140, 100), colour(118, 98, 74))
    )
    field = field * (0.86 + 0.22 * fine)
    w = wooded(x, y, r, c)[..., None]
    bare = (smooth(33, 42, bilinear(steep, r, c)) * smooth(900, 1300, height))[..., None]
    land = w * trees + (1 - w) * (bare * rock + (1 - bare) * field)
    # snow lies on the mountains, thinner under the trees and off the steep walls
    snow = smooth(1050, 1500, height + 260 * (noise(x, y, 500) - 0.5))[..., None] * (1 - 0.62 * w) * (1 - 0.55 * bare)
    land = land * (1 - snow) + colour(238, 243, 250) * snow
    # the city
    close = town(x, y, r, c)
    roof, own = house(x, y)
    built = (roof > 0) & (close > 0.25 + 0.5 * own)
    tone = noise(np.floor((x * 0.97 + y * 0.24) / 34) * 7.7, np.floor((y * 0.97 - x * 0.24) / 46) * 3.3, 1.0)[..., None]
    roofs = np.where(
        tone < 0.5, colour(140, 100, 82), np.where(tone < 0.78, colour(176, 170, 160), colour(118, 112, 108))
    ) * (0.88 + 0.2 * broad)
    streets = colour(112, 116, 98) * (0.85 + 0.3 * fine)
    land = land * (1 - np.minimum(1, 1.3 * close)[..., None]) + streets * np.minimum(1, 1.3 * close)[..., None]
    land = np.where(built[..., None], roofs, land)

    land = land * (0.40 + 0.86 * light[..., None])
    haze = (1 - np.exp(-far / 62_000))[..., None]
    land = land * (1 - haze) + colour(168, 188, 214) * haze
    rgba = np.dstack([np.clip(land, 0, 1), np.where(sky, 0.0, 1.0)])
    Image.fromarray((rgba * 255).round().astype("u1"), "RGBA").save(to / "land.webp", quality=78, method=6)

    rows_, columns = np.arange(SMALL // 2, HEIGHT, SMALL), np.arange(SMALL // 2, WIDTH, SMALL)
    high = np.where(sky, 0, np.round(height)).astype("i4")[np.ix_(rows_, columns)]
    log = np.where(sky, 255, np.round(np.log(far / 900) / np.log(52_000 / 900) * 250)).astype("i4")[
        np.ix_(rows_, columns)
    ]
    Image.fromarray(np.dstack([high >> 8, high & 255, log]).astype("u1"), "RGB").save(to / "depth.png", optimize=True)

    for name, (lat, lon, h) in PLACES.items():
        px, py = metres(lat, lon)
        away, angle = np.hypot(px, py), np.arctan2(px, py) - np.radians(LOOKS)
        across = WIDTH / 2 + focus * np.tan(angle)
        up = HORIZON * HEIGHT - focus * (h - eye - away**2 / 1.5e7) / (away * np.cos(angle))
        print(name, round(float(across)), round(float(up)), "km", round(float(away) / 1000, 1))
    for f in ("land.webp", "depth.png"):
        print(f, (to / f).stat().st_size // 1000, "kB")


if __name__ == "__main__":
    {"crop": crop, "paint": paint}[sys.argv[1]](Path(sys.argv[2]), Path(sys.argv[3]))
