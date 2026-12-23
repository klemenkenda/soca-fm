"""The valley of the dashboard on sun, water and the price of electricity, painted by rules alone (D-156).

    uv run --no-project --python 3.12 --with pillow --with numpy python scripts/build_sun_price_scene.py <folder>

Makes ``valley.webp``: hills, a village, a river with a power plant and a field of solar panels, by day and without a sky.
It is no real place and there is no photograph behind it. The page draws the sky, the night, the light on the panels, the
water below the plant and the current on the line over it; ``web/src/dashboard/sun/valley.ts`` has the same points.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1600, 760
K = 2  # drawn larger, then made smaller: smooth edges
rng = np.random.default_rng(1956)


def noise(cells, blur=0.0):
    """Smooth random numbers from 0 to 1 over the picture; ``cells``: how many across."""
    out = np.zeros((H * K, W * K))
    weight, total = 1.0, 0.0
    while cells < W * K / 2:
        small = rng.random((max(2, int(cells * H / W)) + 1, int(cells) + 1)).astype(np.float32)
        out += weight * np.asarray(Image.fromarray(small).resize((W * K, H * K), Image.BICUBIC))
        total += weight
        weight, cells = weight * 0.55, cells * 2.3
    out /= total
    return np.clip((out - out.min()) / (out.max() - out.min()), 0, 1)


def mask(points):
    im = Image.new("L", (W * K, H * K))
    ImageDraw.Draw(im).polygon([(x * K, y * K) for x, y in points], fill=255)
    return np.asarray(im.filter(ImageFilter.GaussianBlur(0.7 * K))) / 255.0


def mix(a, b, t):
    return np.asarray(a, float) * (1 - t) + np.asarray(b, float) * t


rgb = np.zeros((H * K, W * K, 3))
alpha = np.zeros((H * K, W * K))
Y, X = np.mgrid[0 : H * K, 0 : W * K] / K
fine, coarse, grain = noise(60), noise(7), noise(420)


def lay(where, colour):
    global rgb, alpha
    rgb = rgb * (1 - where[..., None]) + colour * where[..., None]
    alpha = np.maximum(alpha, where)


def ridge(base, waves, seed):
    x = np.linspace(-20, W + 20, 260)
    r = np.random.default_rng(seed)
    y = np.full_like(x, base, dtype=float)
    for amplitude, length in waves:
        y += amplitude * np.sin(x / length + r.random() * 6.3)
    return list(zip(x, y, strict=True))


def hill(line, light, dark, rough):
    where = mask([*line, (W + 20, H), (-20, H)])
    top = np.interp(X[0], *np.array(line).T)
    down = np.clip((Y - top) / 120, 0, 1)
    slope = np.gradient(np.interp(X[0], *np.array(line).T))
    shade = np.clip(0.55 - slope * 2.2, 0, 1)[None, :] * (1 - down) + 0.5 * down
    t = np.clip(shade * 0.55 + rough[0] * coarse + rough[1] * grain, 0, 1)[..., None]
    lay(where, mix(dark, light, t))


# three rows of hills: the farther, the paler
hill(ridge(250, [(44, 210), (18, 74), (5, 23)], 3), (163, 184, 200), (128, 154, 176), (0.3, 0.1))
hill(ridge(305, [(34, 170), (15, 61), (4, 17)], 8), (117, 150, 140), (72, 108, 106), (0.35, 0.25))
hill(ridge(352, [(22, 190), (9, 47), (3, 12)], 14), (98, 134, 82), (42, 78, 48), (0.3, 0.5))

# the floor of the valley: fields that get narrower with the distance
FAR = 384
floor = mask([(-20, FAR), (400, FAR - 4), (900, FAR + 3), (W + 20, FAR - 2), (W + 20, H), (-20, H)])
deep = np.clip((Y - FAR) / (H - FAR), 0.004, 1)
u, v = (X - 760) / (deep + 0.12) / 330, np.log(deep + 0.05) * 5.2
patch = (np.floor(u + 0.35 * np.sin(v)) * 7 + np.floor(v) * 13).astype(int) % 5
greens = np.array([(126, 158, 74), (146, 170, 84), (112, 146, 68), (168, 172, 98), (134, 163, 78)], float)
ground = greens[patch] * (0.78 + 0.26 * fine[..., None] + 0.16 * grain[..., None])
ground *= (0.9 + 0.14 * coarse)[..., None]
lay(floor, ground)


def tree(d, x, y, size, r):
    trunk = size * 0.09
    d.rectangle([(x - trunk) * K, (y - size * 0.4) * K, (x + trunk) * K, y * K], fill=(72, 58, 44))
    n = 16 if size < 32 else 150
    for i in range(n):
        a, far = r.random() * 6.28, r.random() ** 0.6 * size * (0.36 if n == 16 else 0.42)
        cx, cy = x + np.cos(a) * far, y - size * 0.68 + np.sin(a) * far * 0.9
        s = size * (0.17 + 0.1 * r.random()) * (1 if n == 16 else 0.42)
        light = np.clip(0.5 - (cy - (y - size * 0.68)) / size - (cx - x) / size * 0.6, 0, 1) + i * 0.16 / n + (0 if n == 16 else 0.3 * r.random() - 0.15)
        c = tuple(int(v) for v in mix((38, 70, 34), (112, 146, 62), np.clip(light, 0, 1)))
        d.ellipse([(cx - s) * K, (cy - s) * K, (cx + s) * K, (cy + s) * K], fill=c)


def draw(paint):
    """What ``paint`` draws with hard edges, laid over the picture."""
    layer = Image.new("RGBA", (W * K, H * K))
    paint(ImageDraw.Draw(layer))
    a = np.asarray(layer).astype(float)
    lay(a[..., 3] / 255, a[..., :3])


# the river: from behind the hills to the dam, and below it to the front at the right
UP = [(842, 384), (850, 392), (902, 407), (985, 424), (1062, 452), (1312, 452), (1150, 420), (1010, 401), (905, 390), (868, 384)]
DOWN = [(1062, 506), (1312, 506), (1390, 560), (1500, 640), (1640, 770), (1010, 770), (1012, 690), (1030, 600), (1046, 545)]
for shape, light, dark in ((UP, (150, 188, 205), (84, 128, 146)), (DOWN, (122, 164, 172), (52, 92, 102))):
    bank = mask([(x + (6 if x > 1180 else -6), y + 1) for x, y in shape])
    lay(bank * 0.75, mix((150, 142, 110), (112, 104, 78), fine[..., None]))
    ripple = 0.5 + 0.5 * np.sin(Y * 1.7 + 9 * fine + X * 0.02)
    lay(mask(shape), mix(dark, light, np.clip(0.55 * fine + 0.35 * ripple * grain + 0.2, 0, 1)[..., None]))


def plant(d):
    def box(x0, y0, x1, y1, c):
        d.rectangle([x0 * K, y0 * K, x1 * K, y1 * K], fill=c)

    box(1050, 446, 1324, 512, (150, 150, 146))  # the wall
    box(1050, 446, 1324, 452, (196, 196, 190))
    for i in range(5):  # openings, from which the page lets the water out
        x = 1066 + i * 37
        box(x, 458, x + 25, 512, (58, 66, 70))
        box(x + 25, 436, x + 33, 512, (176, 176, 170))
        box(x + 24, 432, x + 34, 438, (206, 206, 200))
    box(1254, 398, 1330, 512, (206, 202, 190))  # the powerhouse
    box(1254, 398, 1264, 512, (178, 174, 162))
    d.polygon([(1248 * K, 400 * K), (1336 * K, 400 * K), (1326 * K, 386 * K), (1258 * K, 386 * K)], fill=(122, 78, 62))
    for i in range(4):
        box(1271 + i * 14, 414, 1280 + i * 14, 440, (70, 92, 108))


draw(plant)


def house(d, x, y, s, wall, roof):
    """A house from its corner: a gable to the front, a long side to the right."""
    w, long, h, top, back = s * 0.8, s * 1.25, s * 0.62, s * 0.5, s * 0.16
    side = tuple(int(c * 0.78) for c in wall)
    d.polygon([(p * K, q * K) for p, q in ((x, y), (x + w, y), (x + w, y - h), (x + w / 2, y - h - top), (x, y - h))], fill=wall)
    d.polygon([(p * K, q * K) for p, q in ((x + w, y), (x + w + long, y - back), (x + w + long, y - back - h), (x + w, y - h))], fill=side)
    e = s * 0.09
    d.polygon([(p * K, q * K) for p, q in ((x + w + e, y - h + e), (x + w / 2, y - h - top - e), (x + w / 2 + long, y - h - top - back - e), (x + w + long + e, y - back - h + e))], fill=roof)
    d.polygon([(p * K, q * K) for p, q in ((x - e, y - h + e), (x + w / 2, y - h - top - e), (x + w / 2 + e, y - h - top - e), (x, y - h + e * 1.8))], fill=tuple(int(c * 0.7) for c in roof))
    glass = (64, 78, 92)
    n = s * 0.13
    for p, q in ((0.22, 0.42), (0.62, 0.42)):
        d.rectangle([(x + w * p) * K, (y - h * q - n) * K, (x + w * p + n) * K, (y - h * q + n * 0.3) * K], fill=glass)
    for p in (0.2, 0.5, 0.8):
        a, b = x + w + long * p, y - back * p - h * 0.42
        d.rectangle([a * K, (b - n) * K, (a + n) * K, (b + n * 0.3) * K], fill=glass)


HOUSES = [(612, 398, 15), (660, 396, 14), (560, 402, 16), (705, 401, 16), (508, 408, 18), (640, 410, 19), (585, 416, 20), (745, 412, 19),
          (690, 422, 22), (530, 428, 23), (780, 430, 23), (610, 436, 25), (700, 446, 27), (850, 440, 22)]  # fmt: skip


def village(d):
    r = np.random.default_rng(5)
    d.polygon([(p * K, q * K) for p, q in ((655, 396), (668, 396), (668, 356), (661.5, 326), (655, 356))], fill=(226, 220, 206))
    d.polygon([(p * K, q * K) for p, q in ((653, 357), (670, 357), (661.5, 322))], fill=(92, 72, 66))
    for x, y, s in HOUSES:
        wall = [(236, 230, 214), (226, 212, 186), (240, 238, 230), (222, 200, 170)][r.integers(4)]
        house(d, x, y, s, wall, [(170, 82, 58), (150, 70, 52), (182, 98, 68), (122, 74, 60)][r.integers(4)])
        if r.random() < 0.75:
            tree(d, x - s * 0.5, y + 2, s * 1.1, r)


draw(village)


def trees(d):
    r = np.random.default_rng(11)
    for x in np.arange(-10, W + 10, 9.0):  # the edge of the wood
        if not 560 < x < 760 and not 850 < x < 1010:
            tree(d, x + r.random() * 8, FAR + 5 + r.random() * 5, 17 + r.random() * 11, r)
    for x, y, s in ((1012, 470, 46), (1024, 520, 60), (992, 560, 74), (1372, 470, 50), (1420, 500, 66), (1500, 540, 84), (1568, 590, 108), (1452, 462, 44),
                    (420, 432, 44), (380, 440, 52), (300, 430, 42), (60, 440, 56), (110, 432, 46), (930, 440, 34), (960, 448, 40)):  # fmt: skip
        tree(d, x, y, s, r)


draw(trees)

# the solar field: rows of tables in the perspective of a point far behind
ROWS = [(742, 700), (672, 640), (616, 591), (571, 551), (535, 519), (506, 493)]


def field(d):
    for low, high in reversed(ROWS):
        s = (low - 384) / 358
        left, right = 250 - 330 * s, 700 + 210 * s
        tilt = 26 * s
        d.polygon([(p * K, q * K) for p, q in ((left, low + 9 * s), (right, low + 9 * s), (right + 30 * s, low + 22 * s), (left + 30 * s, low + 22 * s))], fill=(74, 98, 46, 150))
        n = 11
        for i in range(n):
            a, b = left + (right - left) * i / n, left + (right - left) * (i + 0.95) / n
            for q in (a + 8 * s, b - 12 * s):
                d.line([(q * K, (low + 14 * s) * K), ((q + tilt * 0.5) * K, (high + 12 * s) * K)], fill=(150, 154, 156), width=max(1, int(3.4 * s * K)))
            d.polygon([(p * K, q * K) for p, q in ((a, low), (b, low), (b + tilt, high), (a + tilt, high))], fill=(205, 212, 218))
            e = 1.4 * s + 0.4
            for c in range(4):
                for g in range(2):
                    f0, f1, g0, g1 = c / 4, (c + 1) / 4, g / 2, (g + 1) / 2
                    corner = [(a + (b - a) * f + tilt * h, low + (high - low) * h) for f, h in ((f0, g0), (f1, g0), (f1, g1), (f0, g1))]
                    mid = np.mean(corner, axis=0)
                    inner = [((p + (mid[0] - p) * e / 12) * K, (q + (mid[1] - q) * e / 9) * K) for p, q in corner]
                    blue = tuple(int(v) for v in mix((24, 44, 84), (52, 84, 134), 0.25 + 0.5 * g + 0.2 * rng.random()))
                    d.polygon(inner, fill=blue)


draw(field)


# the line of pylons that goes out of the picture to the right: over it comes the exchange with the neighbours
PYLONS = [(1190, 384, 62), (1286, 378, 96), (1436, 400, 160), (1640, 470, 270)]


def line(d):
    for x, y, s in PYLONS[:3]:
        w = s * 0.13
        for a, b in (((x - w, y), (x - w * 0.18, y - s)), ((x + w, y), (x + w * 0.18, y - s))):
            d.line([(a[0] * K, a[1] * K), (b[0] * K, b[1] * K)], fill=(98, 106, 112), width=max(2, int(s * 0.022 * K)))
        for i in range(6):
            q, p = y - s * i / 6, y - s * (i + 1) / 6
            i0, i1 = w * (1 - 0.82 * i / 6), w * (1 - 0.82 * (i + 1) / 6)
            for z in (1, -1):
                d.line([((x - z * i0) * K, q * K), ((x + z * i1) * K, p * K)], fill=(112, 120, 126), width=max(1, int(s * 0.012 * K)))
        for up, arm in ((0.97, 0.2), (0.82, 0.3), (0.67, 0.24)):
            d.line([((x - s * arm) * K, (y - s * up) * K), ((x + s * arm) * K, (y - s * up) * K)], fill=(98, 106, 112), width=max(2, int(s * 0.024 * K)))


draw(line)

out = np.dstack([np.clip(rgb, 0, 255), alpha * 255]).astype(np.uint8)
picture = Image.fromarray(out, "RGBA").resize((W, H), Image.LANCZOS)
path = Path(sys.argv[1]) / "valley.webp"
picture.save(path, quality=84, alpha_quality=90, method=6)
print(path, path.stat().st_size // 1024, "kB")
