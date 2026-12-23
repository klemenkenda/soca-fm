"""Paints the landscape of the dashboard "burja" (D-150): the wall of Nanos as it stands before ARSO's station at Podnanos.

No photograph: the shape is computed from terrain heights (Copernicus DEM GLO-30, which we hold as part of the source
``static``); woods, rock and fields are painted by slope and height, so they are not a map of what grows where.

    python scripts/build_burja_scene.py crop <folder of the DEM tiles> heights.npz    # where the tiles are
    python scripts/build_burja_scene.py paint heights.npz web/src/dashboard/burja/nanos.webp

The sky is left transparent, for the page to draw. Needs numpy and Pillow only.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import numpy as np

TILE = "Copernicus_DSM_COG_10_N45_00_E0{}_00_DEM.tif"
NORTH, WEST, CELL = 46.0, 13.80, 1 / 3600
ROWS, COLUMNS = 1152, (2880, 4212)  # of the two tiles side by side
DOWN = 111_200 * CELL  # metres from one row to the next
ACROSS = 111_320 * np.cos(np.radians(45.8)) * CELL

STATION = (45.80454, 13.96592)
EYE = 9.0  # metres above the ground
LOOKS, WIDE = 14.0, 76.0  # degrees: the way we look, and how much is seen
WIDTH, HEIGHT, HORIZON = 1600, 720, 0.62


def tile(path: Path) -> np.ndarray:
    """A tile of the Copernicus DEM: a TIFF of deflated squares with the predictor for floating point numbers."""
    data = path.read_bytes()
    (start,) = struct.unpack("<I", data[4:8])
    (count,) = struct.unpack("<H", data[start : start + 2])
    kinds = {3: "H", 4: "I"}
    tags: dict[int, tuple[int, ...]] = {}
    for i in range(count):
        at = start + 2 + 12 * i
        tag, kind, n = struct.unpack("<HHI", data[at : at + 8])
        if kind in kinds:
            form = f"<{n}{kinds[kind]}"
            size = struct.calcsize(form)
            place = at + 8 if size <= 4 else struct.unpack("<I", data[at + 8 : at + 12])[0]
            tags[tag] = struct.unpack(form, data[place : place + size])
    width, height, w, h = (tags[t][0] for t in (256, 257, 322, 323))
    out = np.zeros((height, width), "f4")
    for i, (at, size) in enumerate(zip(tags[324], tags[325], strict=True)):
        raw = np.frombuffer(zlib.decompress(data[at : at + size]), "u1").reshape(h, w * 4)
        planes = np.cumsum(raw, axis=1, dtype="u1").reshape(h, 4, w)
        square = np.moveaxis(planes, 1, 2).copy().view(">f4").reshape(h, w)
        y, x = i // -(-width // w) * h, i % -(-width // w) * w
        out[y : y + h, x : x + w] = square[: height - y, : width - x]
    return out


def crop(folder: Path, to: Path) -> None:
    both = np.concatenate([tile(folder / TILE.format(e)) for e in (13, 14)], axis=1)
    np.savez_compressed(to, z=np.round(both[:ROWS, slice(*COLUMNS)]).astype("i2"))


def bilinear(a: np.ndarray, r: np.ndarray, c: np.ndarray) -> np.ndarray:
    r, c = np.clip(r, 0, a.shape[0] - 1.01), np.clip(c, 0, a.shape[1] - 1.01)
    i, j = r.astype("i4"), c.astype("i4")
    f, g = r - i, c - j
    return (a[i, j] * (1 - f) + a[i + 1, j] * f) * (1 - g) + (a[i, j + 1] * (1 - f) + a[i + 1, j + 1] * f) * g


GRID = np.random.default_rng(150).random((512, 512)).astype("f4")


def noise(x: np.ndarray, y: np.ndarray, size: float) -> np.ndarray:
    """Soft random values, 0 to 1, with bumps of about ``size`` metres."""
    u, v = np.mod(x / size + 7000.3, 510), np.mod(y / size + 9000.7, 510)
    i, j = u.astype("i4"), v.astype("i4")
    f, g = u - i, v - j
    f, g = f * f * (3 - 2 * f), g * g * (3 - 2 * g)
    return (GRID[i, j] * (1 - f) + GRID[i + 1, j] * f) * (1 - g) + (GRID[i, j + 1] * (1 - f) + GRID[i + 1, j + 1] * f) * g


def smooth(a: float, b: float, v: np.ndarray) -> np.ndarray:
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def paint(heights: Path, to: Path) -> None:
    from PIL import Image

    z = np.load(heights)["z"].astype("f4")
    gy, gx = np.gradient(z, DOWN, ACROSS)
    steep = np.degrees(np.arctan(np.hypot(gx, gy))).astype("f4")
    r0, c0 = (NORTH - STATION[0]) / CELL, (STATION[1] - WEST) / CELL
    eye = float(bilinear(z, np.array([r0]), np.array([c0]))[0]) + EYE

    def ground(x, y):  # metres east and north of the station
        return r0 - y / DOWN, c0 + x / ACROSS

    def wooded(x, y, r, c):
        """0 to 1: slopes are wooded where they are not too steep, the valley floor only in patches."""
        s, h = bilinear(steep, r, c), bilinear(z, r, c)
        patch = noise(x, y, 170) * 0.6 + noise(x, y, 60) * 0.4
        slope = smooth(5, 12, s + 9 * (patch - 0.5)) * (1 - smooth(29, 39, s + 16 * (noise(x, y, 45) - 0.5)))
        return np.maximum(slope * smooth(140, 190, h), smooth(0.70, 0.76, patch) * (np.hypot(x, y) > 420))

    def surface(x, y):
        r, c = ground(x, y)
        w = wooded(x, y, r, c)
        crowns = 9 * noise(x, y, 11) + 5 * noise(x + 999, y, 5)
        rock = 7 * noise(x, y, 26) * smooth(26, 36, bilinear(steep, r, c))
        return bilinear(z, r, c) + w * (4 + crowns) + (1 - w) * rock

    focus = WIDTH / 2 / np.tan(np.radians(WIDE / 2))
    side = np.arctan((np.arange(WIDTH) + 0.5 - WIDTH / 2) / focus)[:, None]
    way, straight = np.radians(LOOKS) + side, np.cos(side)
    d = np.geomspace(16, 24_000, 1900)[None, :]
    x, y = d * np.sin(way), d * np.cos(way)
    r, c = ground(x, y)
    inside = (r > 1) & (r < z.shape[0] - 2) & (c > 1) & (c < z.shape[1] - 2)
    # how high on the picture each point of each ray stands; the earth is round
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

    # the light: low winter sun from the south-west, on the real slopes and on the crowns
    e = np.maximum(3.0, far * 0.0016)
    here = surface(x, y)
    nx, ny = (here - surface(x + e, y)) / e, (here - surface(x, y + e)) / e
    length = np.sqrt(nx**2 + ny**2 + 1)
    sun = np.array([-0.62, -0.50, 0.60]) / np.linalg.norm([-0.62, -0.50, 0.60])
    light = np.clip((0.85 * nx * sun[0] + 0.85 * ny * sun[1] + sun[2]) / length, 0, 1)

    def colour(*rgb):
        return np.array(rgb, "f4") / 255

    w = wooded(x, y, r, c)[..., None]
    s = bilinear(steep, r, c)
    fine, broad = noise(x, y, 7)[..., None], noise(x, y, 90)[..., None]
    trees = colour(58, 66, 42) * (1 - broad) + colour(112, 88, 56) * broad  # evergreens among bare oaks
    trees = trees * (0.72 + 0.55 * fine)
    # limestone: grey, darker in the gullies that run down the wall, with bushes on its ledges
    height = bilinear(z, r, c)
    gully = noise((x - y) * 0.7, height * 0.12, 9)[..., None]
    ledge = noise((x - y) * 0.25, height * 1.1, 12)[..., None]
    rock = colour(158, 151, 139) * (0.62 + 0.42 * gully + 0.16 * ledge)
    bush = smooth(0.56, 0.72, 0.55 * noise(x, y, 16) + 0.45 * noise(x, y, 48))[..., None]
    rock = rock * (1 - 0.75 * bush) + colour(88, 84, 56) * 0.75 * bush
    scrub = colour(134, 124, 88) * (0.8 + 0.35 * fine)
    bare = smooth(27, 36, s + 14 * (noise(x, y, 38) - 0.5))[..., None]
    # fields lie in strips along the valley
    strip = np.floor((x * 0.86 + y * 0.5) / 95 + 3 * noise(x, y, 700))
    lane = np.floor((y * 0.86 - x * 0.5) / 240 + 2 * noise(x + 50, y, 900))
    kind = GRID[(strip.astype("i4") * 7 + lane.astype("i4") * 31) % 511, 5][..., None]
    field = np.where(kind < 0.55, colour(116, 128, 66), np.where(kind < 0.8, colour(150, 136, 88), colour(122, 98, 70)))
    grass = 0.5 * noise(x * 2.2, y * 0.8, 0.5) + 0.3 * noise(x, y, 1.7) + 0.2 * noise(x, y, 6)
    field = field * (0.80 + 0.34 * grass[..., None] + 0.1 * broad)
    open_land = np.where((bilinear(z, r, c) > 215)[..., None], scrub, field)
    land = w * trees + (1 - w) * (bare * rock + (1 - bare) * open_land)
    land = land * (0.42 + 0.82 * light[..., None])
    haze = (1 - np.exp(-far / 21_000))[..., None]
    land = land * (1 - haze) + colour(172, 190, 212) * haze

    rgba = np.dstack([np.clip(land, 0, 1), np.where(sky, 0.0, 1.0)])
    image = Image.fromarray((rgba * 255).round().astype("u1"), "RGBA")

    image.save(to, quality=80, method=6)
    ridge = np.argmax(~sky, axis=0) / HEIGHT
    print(to.name, to.stat().st_size // 1000, "kB; the ridge, every 5 % of the width:", [round(float(v), 3) for v in ridge[:: WIDTH // 20]])


if __name__ == "__main__":
    {"crop": crop, "paint": paint}[sys.argv[1]](Path(sys.argv[2]), Path(sys.argv[3]))
