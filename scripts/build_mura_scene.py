"""The bank of the Mura for the dashboard on its sinking bed, painted by rules alone (D-160).

    uv run --no-project --python 3.12 --with pillow --with numpy python scripts/build_mura_scene.py <folder>

Makes ``bank.webp``: sky, forest and a gravel bank, cut open in front. There is no photograph behind it, and no survey: the
form of the bank is invented. The page draws the water over it, and that alone follows the measurements.

The places are points of a picture of 1200 x 600; ``web/src/dashboard/bed/geometry.ts`` has the same numbers. A centimetre in
the plane of the cut is ``CM`` points. Whatever lies behind the plane runs towards the point ``FAR``, where the river ends.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1200, 600
K = 3  # drawn larger, then made smaller: smooth edges
CM = 1.25
FAR = (430.0, 187.0)
LINE = [(-60, 619), (0, 594), (140, 536), (300, 467), (430, 414), (560, 358), (700, 300), (800, 258), (868, 226), (915, 186), (965, 150), (1060, 131), (1200, 112), (1300, 100)]  # fmt: skip
rng = np.random.default_rng(1956)
LX, LY = np.array(LINE, float).T


def on_line(x):
    return np.interp(x, LX, LY)


def place(x, k):
    """A point of the bank: ``x`` along the cut, ``k`` how much smaller things are there (1 in the cut, 0 at the far end)."""
    return FAR[0] + (x - FAR[0]) * k, FAR[1] + (on_line(x) - FAR[1]) * k


def tint(colour, k, haze=(186, 204, 214)):
    """Colours fade with the distance."""
    f = 0.62 * (1 - k) ** 6
    return tuple(int(c * (1 - f) + h * f) for c, h in zip(colour, haze, strict=True))


def shade(colour, by):
    return tuple(int(np.clip(c * by, 0, 255)) for c in colour)


def sky():
    y = np.linspace(0, 1, H * K)[:, None, None]
    a, b = np.array([108, 158, 205.0]), np.array([226, 236, 240.0])
    img = np.broadcast_to(a + (b - a) * np.clip(y * H / 190, 0, 1) ** 0.8, (H * K, W * K, 3)).copy()
    noise = np.zeros((H * K, W * K))
    for n, w in ((5, 1.0), (10, 0.55), (22, 0.3), (48, 0.16), (100, 0.08)):  # clouds: noise of several sizes
        small = Image.fromarray((rng.random((max(2, n // 3), n)) * 255).astype("uint8"))
        noise += w * np.asarray(small.resize((W * K, H * K), Image.BICUBIC), float) / 255
    noise = (noise - noise.min()) / (noise.max() - noise.min())
    cloud = np.clip((noise - 0.52) / 0.3, 0, 1)[..., None] ** 1.3
    return Image.fromarray((img * (1 - 0.8 * cloud) + np.array([250, 250, 248]) * 0.8 * cloud).astype("uint8"))


def dot(d, x, y, rx, ry, colour):
    d.ellipse([(x - rx) * K, (y - ry) * K, (x + rx) * K, (y + ry) * K], fill=colour)


def tree(d, x, base, tall, colour, k, leaves=420):
    """A crown of many leaves: lighter towards the sun in the upper left, darker below."""
    wide = tall * rng.uniform(0.26, 0.36)
    for side in (0, *rng.uniform(-0.5, 0.5, 2)):
        d.line(
            [(x * K, base * K), ((x + side * wide) * K, (base - tall * 0.72) * K)],
            fill=tint((74, 62, 48), k),
            width=max(1, int(tall * 0.02 * K)),
        )
    lumps = [(rng.uniform(-0.75, 0.75), rng.uniform(0.3, 1.0), rng.uniform(0.3, 0.52)) for _ in range(13)]
    lumps.sort(key=lambda q: q[1])
    for lx, ly, r in lumps:
        lx *= 1 - max(0, ly - 0.62) * 1.5
        for _ in range(leaves // 13):
            a, q = rng.uniform(0, 2 * np.pi), np.sqrt(rng.random())
            ux, uy = q * np.cos(a), q * np.sin(a)
            light = 0.78 + 0.34 * (-0.55 * ux - 0.8 * uy) * q + 0.2 * (ly - 0.6) + rng.uniform(-0.09, 0.09)
            size = min(tall * rng.uniform(0.012, 0.03), rng.uniform(1.6, 3.4))
            dot(
                d,
                x + (lx + ux * r) * wide + rng.normal(0, 0.03) * wide,
                base - tall * ly * 0.93 + uy * r * wide,
                size * 1.25,
                size,
                tint(shade(colour, light), k),
            )


GREENS = [(98, 128, 62), (84, 116, 60), (116, 140, 72), (74, 104, 58), (126, 146, 88)]


def forest(d):
    # the other bank, 60 m away, from the far end of the river towards us
    for k in np.geomspace(0.004, 0.066, 74):
        x = FAR[0] - 7500 * k + rng.normal(0, 3)
        base = FAR[1] + 70 * CM * k
        tree(d, x, base + 1, rng.uniform(1300, 2100) * CM * k, GREENS[rng.integers(5)], k * 6, 300)
    d.polygon(
        [
            (FAR[0] * K, FAR[1] * K),
            (-10 * K, (FAR[1] + 1.5) * K),
            (-10 * K, (FAR[1] + 7) * K),
            (FAR[0] * K, (FAR[1] + 0.6) * K),
        ],
        fill=(96, 112, 66),
    )
    # and ours, along the upper edge of the bank
    for k in np.geomspace(0.006, 0.3, 46):
        side = rng.uniform(700, 1500)
        x, base = FAR[0] + side * CM * k, FAR[1] + (on_line(1060) - FAR[1]) * k
        tree(
            d,
            x,
            base + 2,
            rng.uniform(1100, 1900) * CM * k,
            GREENS[rng.integers(5)],
            min(1, 0.35 + k * 2.2),
            int(420 + 42000 * k**1.5),
        )


def bank(d):
    """The ground behind the cut, from far to near: earth, then stones below and grass above."""
    xs = np.linspace(-60, 1300, 340)
    for k in np.linspace(0.02, 1, 170):
        for a, b in zip(xs[:-1], xs[1:], strict=True):
            y = on_line(a)
            grass = np.clip((232 - y) / 16, 0, 1)
            colour = np.array([166, 158, 138]) * (1 - grass) + np.array([112, 132, 62]) * grass
            (x0, y0), (x1, y1), k2 = place(a, k), place(b, k), min(1, k + 0.012)
            (x2, y2), (x3, y3) = place(b, k2), place(a, k2)
            d.polygon(
                [(x0 * K, y0 * K), (x1 * K, y1 * K), (x2 * K, y2 * K), (x3 * K, y3 * K)],
                fill=tint(tuple(colour * rng.uniform(0.97, 1.03)), min(1, 0.4 + k)),
            )
    stones = np.sort(1 / (1 + rng.uniform(0, 1, 26000) ** 1.6 * 14))
    for k in stones:
        x = rng.uniform(-60, 905)
        if on_line(x) < 236 + rng.normal(0, 7):
            continue
        r = np.clip(rng.lognormal(1.25, 0.5), 1.5, 14) * CM * k
        px, py = place(x, k)
        stone(d, px, py, r, r * rng.uniform(0.42, 0.62), min(1, 0.4 + k))
    blades = np.sort(1 / (1 + rng.uniform(0, 1, 30000) ** 1.5 * 12))
    for k in blades:
        x = rng.uniform(842, 1290)
        if on_line(x) > 240 - abs(rng.normal(0, 9)):
            continue
        px, py = place(x, k)
        blade(d, px, py, rng.uniform(12, 38) * CM * k, k)


def stone(d, x, y, rx, ry, k):
    base = [(176, 170, 156), (150, 147, 138), (192, 184, 166), (134, 132, 128), (168, 152, 130), (206, 202, 190)][
        rng.integers(6)
    ]
    base = tint(shade(base, rng.uniform(0.88, 1.08)), k)
    dot(d, x + rx * 0.12, y + ry * 0.35, rx * 1.05, ry, shade(base, 0.56))
    dot(d, x, y, rx, ry, base)
    if rx > 1.4:
        dot(d, x - rx * 0.18, y - ry * 0.26, rx * 0.62, ry * 0.5, shade(base, 1.13))


def blade(d, x, y, tall, k):
    colour = tint(
        shade(
            [(126, 148, 66), (104, 130, 56), (148, 160, 86), (88, 116, 52)][rng.integers(4)], rng.uniform(0.82, 1.14)
        ),
        min(1, 0.4 + k),
    )
    lean = rng.normal(0.12, 0.28) * tall
    d.line(
        [(x * K, y * K), ((x + lean * 0.4) * K, (y - tall * 0.6) * K), ((x + lean) * K, (y - tall) * K)],
        fill=colour,
        width=max(1, int(1.1 * k * K)),
    )


def cut(img):
    """The ground in the plane of the cut: gravel in sand, dark earth under the grass."""
    face = Image.new("RGB", img.size, (122, 108, 86))
    d = ImageDraw.Draw(face)
    for _ in range(9000):
        x, y = rng.uniform(-10, W + 10), rng.uniform(90, H + 10)
        r = np.clip(rng.lognormal(1.3, 0.55), 1.4, 17)
        flat = r * rng.uniform(0.5, 0.8)
        c = shade(
            [(150, 138, 116), (132, 122, 106), (164, 152, 128), (112, 102, 88), (142, 122, 98)][rng.integers(5)],
            rng.uniform(0.86, 1.06),
        )
        dot(d, x, y + flat * 0.25, r, flat, shade(c, 0.66))
        dot(d, x, y, r, flat, c)
    a = np.asarray(face, float).copy()
    yy = np.arange(H * K)[:, None] / K
    deep = yy - on_line(np.arange(W * K) / K)[None, :]  # points below the surface
    a *= (1 - 0.34 * np.clip(deep / 330, 0, 1))[..., None]
    humus = np.clip((on_line(np.arange(W * K) / K) * -1 + 236) / 20, 0, 1)[None, :] * np.clip(
        1 - (deep - 26) / 16, 0, 1
    )
    speck = (
        np.asarray(
            Image.fromarray((rng.random((H, W)) * 255).astype("uint8")).resize((W * K, H * K), Image.BICUBIC), float
        )
        / 255
    )
    a = (
        a * (1 - 0.9 * humus[..., None])
        + (np.array([74, 58, 42]) * (0.75 + 0.5 * speck[..., None])) * 0.9 * humus[..., None]
    )
    a *= (1 - 0.35 * np.exp(-np.clip(deep, 0, None) / 3))[..., None]
    out = np.where((deep >= 0)[..., None], a, np.asarray(img, float))
    return Image.fromarray(np.clip(out, 0, 255).astype("uint8"))


def main(folder):
    img = sky()
    d = ImageDraw.Draw(img)
    forest(d)
    img = img.filter(ImageFilter.GaussianBlur(0.35 * K))
    bank(ImageDraw.Draw(img))
    img = cut(img)
    d = ImageDraw.Draw(img)
    for _ in range(1500):  # grass and stones on the edge of the cut
        x = rng.uniform(-5, W + 5)
        y = on_line(x)
        if y < 234 - abs(rng.normal(0, 5)):
            blade(d, x, y + 2, rng.uniform(10, 34) * CM, 1)
        elif rng.random() < 0.6:
            r = np.clip(rng.lognormal(1.4, 0.5), 2, 12) * CM * 0.8
            stone(d, x, y, r, r * 0.6, 1)
    img.resize((W * 3 // 2, H * 3 // 2), Image.LANCZOS).save(Path(folder) / "bank.webp", quality=74, method=6)


if __name__ == "__main__":
    main(sys.argv[1])
