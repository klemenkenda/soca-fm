"""The old town of Kostanjevica na Krki on its island, seen from the south at a slant, painted by rules alone (D-157).

    uv run --no-project --python 3.12 --with pillow --with numpy python scripts/build_kostanjevica_scene.py <places.json> <folder>

Makes ``town.webp``. True are the courses of the rivers, where the bridges and the larger roads run, where each building stands,
how large it is and how many floors it has: they come from our store (watercourses of the DRSV, buildings and bridges of the
GURS, both CC BY 4.0). Drawn are the form and direction of the houses, the roofs, the width of the water, the fields and the trees.
No photograph and no water level is behind it. ``places.json`` holds what the store has within 531700-534200 / 77400-79700 (kept out of the repository):

    {"buildings": [[x, y, footprint in m2, floors, use]], "rivers": [[name, [[x, y]]]], "bridges": [[[x, y]]], "roads": [[[x, y]]]}

in metres of EPSG:3794.
"""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1800, 900
K = 2  # drawn larger, then made smaller: smooth edges
EYE = np.array([532628.0, 77846.0, 290.0])
TURN = np.radians(-1.5)  # to the right of north
PITCH = np.radians(17.3)  # downwards
F = H / 2 / np.tan(np.radians(17.2))  # points
rng = np.random.default_rng(1252)  # the town is first named in this year
HAZE = np.array([205, 217, 222.0])


def see(x, y, z=0.0):
    """Where a point of the world is in the picture, and how far."""
    dx, dy, dz = np.asarray(x, float) - EYE[0], np.asarray(y, float) - EYE[1], np.asarray(z, float) - EYE[2]
    right = dx * np.cos(TURN) - dy * np.sin(TURN)
    ahead = dx * np.sin(TURN) + dy * np.cos(TURN)
    deep = ahead * np.cos(PITCH) - dz * np.sin(PITCH)
    up = ahead * np.sin(PITCH) + dz * np.cos(PITCH)
    return W / 2 + F * right / deep, H / 2 - F * up / deep, deep


def hazy(colour, deep):
    f = 0.8 * (1 - np.exp(-np.maximum(0, np.asarray(deep, float) - 500) / 5200))
    return np.asarray(colour, float) * (1 - f[..., None] if np.ndim(f) else 1 - f) + HAZE * (
        f[..., None] if np.ndim(f) else f
    )


def rgb(colour):
    return tuple(int(v) for v in np.clip(colour, 0, 255))


def smooth(line, times=3):
    p = np.array(line, float)
    for _ in range(times):
        a, b = p[:-1], p[1:]
        p = np.vstack([p[:1], np.stack([0.75 * a + 0.25 * b, 0.25 * a + 0.75 * b], 1).reshape(-1, 2), p[-1:]])
    return p


class Ground:
    """The land from straight above, to be laid under the eye."""

    def __init__(self, x0, y0, x1, y1, step):
        self.x0, self.y1, self.step = x0, y1, step
        self.size = int((x1 - x0) / step), int((y1 - y0) / step)
        self.img = Image.new("RGB", self.size, (134, 152, 88))
        self.water = Image.new("L", self.size, 0)

    def at(self, pts):
        return [((x - self.x0) / self.step, (self.y1 - y) / self.step) for x, y in pts]

    def line(self, layer, pts, wide, colour):
        d, q, w = ImageDraw.Draw(layer), self.at(pts), wide / self.step
        d.line(q, fill=colour, width=max(1, round(w)))
        for x, y in q:
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=colour)

    def fields(self, n, long, keep):
        d = ImageDraw.Draw(self.img)
        w, h = self.size
        colours = [
            (150, 160, 92),
            (122, 146, 78),
            (172, 166, 108),
            (138, 156, 84),
            (108, 134, 72),
            (158, 142, 102),
            (186, 178, 122),
            (130, 150, 84),
        ]
        for _ in range(n):
            cx, cy = rng.uniform(0, w) * self.step + self.x0, self.y1 - rng.uniform(0, h) * self.step
            if not keep(cx, cy):
                continue
            # strips lie side by side in blocks, as they do on this plain
            a = 0.35 * np.sin(cx / 900) + 0.5 * np.cos(cy / 700) + rng.normal(0, 0.05)
            u, v = np.array([np.sin(a), np.cos(a)]), np.array([np.cos(a), -np.sin(a)])
            tall, wide = long * rng.uniform(0.6, 1.4), long * rng.uniform(0.1, 0.24)
            for i in range(rng.integers(3, 8)):
                c = np.array([cx, cy]) + v * wide * i
                box = [c + u * tall / 2 * s + v * wide / 2 * r for s, r in ((1, -1), (1, 1), (-1, 1), (-1, -1))]
                d.polygon(self.at(box), fill=rgb(np.array(colours[rng.integers(8)]) * rng.uniform(0.94, 1.06)))

    def sample(self, x, y):
        i, j = ((x - self.x0) / self.step).astype(int), ((self.y1 - y) / self.step).astype(int)
        ok = (i >= 0) & (j >= 0) & (i < self.size[0]) & (j < self.size[1])
        i, j = np.where(ok, i, 0), np.where(ok, j, 0)
        return (
            np.asarray(self.img)[j, i].astype(float),
            np.asarray(self.water)[j, i] / 255.0,
            np.asarray(self.deep)[j, i] / 255.0,
            ok,
        )


def noise(w, h, cells):
    small = Image.fromarray((rng.random((max(2, int(cells * h / w)), cells)) * 255).astype("uint8"))
    return np.asarray(small.resize((w, h), Image.BICUBIC), float) / 255


WIDE = {"Krka": 42, "Studena": 8, "Obrh": 7, "Sajevec": 7, "Orehovski potok": 4}


def land(places):
    near = Ground(531500, 77900, 533900, 80300, 0.5)
    far = Ground(525000, 78000, 541000, 96000, 6)
    far.fields(5200, 420, lambda x, y: True)
    ImageDraw.Draw(far.img).rectangle([0, 0, far.size[0], (96000 - 80500) / 6], fill=(78, 100, 56))
    houses = np.array([b[:2] for b in places["buildings"]], float)
    near.fields(520, 190, lambda x, y: np.min(np.hypot(*(houses - (x, y)).T)) > 75)
    # where houses stand close, gardens and yards instead of fields
    town = Image.new("L", near.size, 0)
    for x, y, area, *_ in places["buildings"]:
        near.line(town, [(x, y)], 34 + area**0.5, 255)
    town = np.asarray(town.filter(ImageFilter.GaussianBlur(14)), float)[..., None] / 255
    garden = 0.5 + 0.5 * np.sin(6 * noise(*near.size, 120)[..., None])
    a = np.asarray(near.img, float)
    lawn = np.array([128, 152, 84]) * (1 - 0.35 * garden) + np.array([182, 174, 150]) * 0.35 * garden
    a = a * (1 - town) + lawn * town
    a *= (0.93 + 0.14 * noise(*near.size, 400))[..., None]
    near.img = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
    for wide, colour in ((8.5, (162, 162, 146)), (6.2, (188, 186, 178))):
        for r in places["roads"]:
            near.line(near.img, smooth(r, 2), wide, colour)
    for ground in (far, near):
        for name, pts in places["rivers"]:
            if name in WIDE:
                p, w = smooth(pts), WIDE[name]
                ground.line(ground.img, p, w * 1.0 + 11, (112, 128, 70))
                ground.line(ground.img, p, w * 1.0 + 4, (134, 126, 96))
                ground.line(ground.water, p, w, 255)
    near.deep = Image.fromarray(
        (np.asarray(near.water.filter(ImageFilter.GaussianBlur(13)), float) * (np.asarray(near.water) > 0)).astype(
            "uint8"
        )
    )
    far.deep = far.water
    near.water = near.water.filter(ImageFilter.GaussianBlur(1))
    return near, far


def shadows(ground, buildings, trees):
    """The sun stands in the south-west, a third of the way up."""
    dark = Image.new("L", ground.size, 0)
    d = ImageDraw.Draw(dark)
    for b in buildings:
        base, off = b["base"], np.array([0.62, 0.78]) * b["tall"] * 1.1
        pts = np.vstack([base, base + off])
        d.polygon(ground.at(hull(pts)), fill=120)
    for x, y, tall in trees:
        for q in np.linspace(0.3, 1, 4):
            ground_x, ground_y = ground.at([(x + 0.62 * tall * q * 0.9, y + 0.78 * tall * q * 0.9)])[0]
            r = tall * 0.3 / ground.step * (1.15 - abs(q - 0.6))
            d.ellipse([ground_x - r, ground_y - r, ground_x + r, ground_y + r], fill=110)
    s = np.asarray(dark.filter(ImageFilter.GaussianBlur(1.2)), float)[..., None] / 255
    ground.img = Image.fromarray(
        (np.asarray(ground.img, float) * (1 - s) + np.array([30, 44, 50]) * s * 0.6).astype("uint8")
    )


def hull(pts):
    p = sorted(map(tuple, pts))

    def half(q):
        out = []
        for c in q:
            while (
                len(out) > 1
                and (out[-1][0] - out[-2][0]) * (c[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (c[0] - out[-2][0])
                <= 0
            ):
                out.pop()
            out.append(c)
        return out[:-1]

    return half(p) + half(p[::-1])


def view(near, far):
    """The land and the sky as the eye sees them."""
    u, v = np.meshgrid((np.arange(W * K) + 0.5) / K, (np.arange(H * K) + 0.5) / K)
    right, up = (u - W / 2) / F, (H / 2 - v) / F
    ahead, rise = np.cos(PITCH) + up * np.sin(PITCH), up * np.cos(PITCH) - np.sin(PITCH)
    below = rise < -0.004
    t = np.where(below, -EYE[2] / np.where(below, rise, -1), 0)
    x = EYE[0] + t * (right * np.cos(TURN) + ahead * np.sin(TURN))
    y = EYE[1] + t * (-right * np.sin(TURN) + ahead * np.cos(TURN))
    c1, w1, m1, ok = near.sample(x, y)
    c2, w2, _, _ = far.sample(x, y)
    land, water = np.where(ok[..., None], c1, c2), np.where(ok, w1, w2)[..., None]
    # still water: green from the trees, lighter where it is seen flat, and a slow shimmer
    flat = np.clip((t - 450) / 900, 0, 1)[..., None]
    middle = np.clip((np.where(ok, m1, 1) - 0.55) / 0.4, 0, 1)[..., None]
    streaks = np.asarray(
        Image.fromarray((rng.random((H // 3, 60)) * 255).astype("uint8")).resize((W * K, H * K), Image.BICUBIC), float
    )
    ripple = (streaks[..., None] / 255 - 0.5) * 13 + (noise(W * K, H * K, 24) - 0.5)[..., None] * 18
    river = np.array([74, 108, 96]) * (1 - flat) + np.array([150, 178, 184]) * flat + ripple
    river = river * (0.72 + 0.28 * middle) + np.array([14, 20, 24]) * middle
    img = hazy(land * (1 - water) + river * water, t)
    sky = np.array([150, 186, 214]) * np.clip(rise / 0.05, 0, 1)[..., None] + HAZE * (
        1 - np.clip(rise / 0.05, 0, 1)[..., None]
    )
    return Image.fromarray(np.clip(np.where(below[..., None], img, sky), 0, 255).astype("uint8"))


ROOFS = [(164, 88, 62), (150, 76, 54), (176, 102, 72), (138, 72, 54), (158, 94, 74), (126, 84, 70), (120, 112, 106)]
WALLS = [(238, 230, 212), (232, 220, 190), (226, 212, 196), (240, 236, 226), (222, 204, 164), (214, 200, 186)]


def house(b, ways):
    """Four walls and a roof on the place of a building; its longer side goes along the nearest road or bank."""
    x, y, area, floors, use = b
    floors = min(floors or 1, 4 if area > 90 else 2)  # the register has a shed of many floors
    p = np.array([x, y])
    a, z = ways
    e = z - a
    s = np.clip(((p - a) * e).sum(1) / (e**2).sum(1), 0, 1)
    n = int(np.argmin(np.hypot(*(a + s[:, None] * e - p).T)))
    turn = np.arctan2(e[n, 1], e[n, 0]) + (np.pi / 2 if rng.random() < 0.3 else 0) + rng.normal(0, 0.05)
    area = float(np.clip(area or 60, 14, 2600))
    ratio = rng.uniform(1.25, 1.7)
    long, wide = (area * ratio) ** 0.5, (area / ratio) ** 0.5
    u, v = np.array([np.cos(turn), np.sin(turn)]), np.array([-np.sin(turn), np.cos(turn)])
    base = np.array([p + u * long / 2 * i + v * wide / 2 * j for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    works = use in ("industry", "commerce") and area > 350
    wall = (4.5 if works else 2.9) * max(1, floors or 1) ** (0.9 if works else 1)
    rise = min(1.2, wide * 0.1) if works else wide * 0.42
    return {
        "base": base, "u": u, "v": v, "long": long, "wide": wide, "wall": wall, "rise": rise, "tall": wall + rise * 0.7, "p": p,
        "roof": np.array((150, 156, 160) if works else ROOFS[rng.choice(7, p=[0.22, 0.2, 0.18, 0.14, 0.12, 0.09, 0.05])]) * rng.uniform(0.92, 1.08),
        "walls": np.array(WALLS[rng.integers(6)]), "small": use in ("agriculture", "garage"), "works": works, "church": use == "culture" and area > 180, "floors": floors or 1,
    }  # fmt: skip


SUN = np.array([-0.52, -0.62, 0.59])


def face(d, pts, colour, normal, edge=None):
    x, y, deep = see(*np.array(pts, float).T)
    if (deep < 60).any():
        return
    light = 0.66 + 0.42 * max(0, float(np.dot(normal, SUN)))
    c = rgb(hazy(np.asarray(colour) * light, float(deep.mean())))
    d.polygon([(a * K, b * K) for a, b in zip(x, y, strict=True)], fill=c, outline=edge)


def build(d, b):
    base, wall = b["base"], b["wall"]
    mid = b["p"]
    ridge = [mid - b["u"] * b["long"] / 2, mid + b["u"] * b["long"] / 2]
    top = wall + b["rise"]
    toward = EYE[:2] - mid

    def z(q, h):
        return (q[0], q[1], h)

    walls = b["walls"] * (0.72 if b["small"] else 1)
    sides = [(0, 1, -b["v"]), (1, 2, b["u"]), (2, 3, b["v"]), (3, 0, -b["u"])]
    for i, j, n in sides:
        if np.dot(n, toward) <= 0:
            continue
        pts = [z(base[i], 0), z(base[j], 0), z(base[j], wall), z(base[i], wall)]
        if (i, j) == (1, 2):
            pts.insert(3, z(ridge[1], top))
        if (i, j) == (3, 0):
            pts.insert(3, z(ridge[0], top))
        face(d, pts, walls, (*n, 0))
        if not b["small"] and np.hypot(*toward) < 1250:  # windows, by floors
            edge = base[j] - base[i]
            far = float(np.hypot(*edge))
            for f in range(b["floors"]):
                for q in np.arange(1.8, far - 1.2, 2.9):
                    a = base[i] + edge * (q / far)
                    c = base[i] + edge * ((q + 1.0) / far)
                    lo = 1.0 + 2.9 * f
                    if lo + 1.4 < wall:
                        face(d, [z(a, lo), z(c, lo), z(c, lo + 1.35), z(a, lo + 1.35)], (92, 98, 104), (*n, 0))
    over = b["v"] * 0.5
    slopes = [
        ([base[0] - over, base[1] - over], ridge[::-1], -b["v"]),
        ([base[2] + over, base[3] + over], ridge, b["v"]),
    ]
    slopes.sort(key=lambda s: np.dot(s[2], toward))
    pitch = np.arctan2(b["rise"], np.hypot(*(base[0] - ridge[0])))
    for eaves, tops, n in slopes:
        normal = (*(n * np.sin(pitch)), np.cos(pitch))
        if np.dot(normal, (*toward, EYE[2])) > 0:
            face(
                d,
                [z(eaves[0], wall - 0.2), z(eaves[1], wall - 0.2), z(tops[0], top), z(tops[1], top)],
                b["roof"],
                normal,
            )
    if b["works"]:  # rows of roof lights
        for q in np.arange(-0.36, 0.4, 0.18):
            for eaves, _, n in slopes:
                c = mid + b["u"] * b["long"] * q + n * b["wide"] / 4
                a, e = b["u"] * 1.3, n * b["wide"] * 0.13
                h = wall + b["rise"] / 2 + 0.3
                face(
                    d, [z(c - a - e, h), z(c + a - e, h), z(c + a + e, h), z(c - a + e, h)], (206, 218, 222), (0, 0, 1)
                )
    if b["church"]:
        tower(d, ridge[int(np.dot(ridge[0] - mid, toward) < 0)], top)


def tower(d, at, top):
    s, high = 3.0, top * 1.35 + 5
    q = [at + np.array(o) * s for o in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    for i, j, n in ((3, 0, (-1, 0, 0)), (1, 2, (1, 0, 0)), (0, 1, (0, -1, 0))):
        if np.dot(n[:2], EYE[:2] - at) > 0:
            face(d, [(*q[i], 0), (*q[j], 0), (*q[j], high), (*q[i], high)], (240, 234, 218), n)
            face(d, [(*q[i], high), (*q[j], high), (*at, high + 9)], (118, 78, 66), (*n[:2], 0.5))


def bridge(d, pts):
    """A deck on posts, with rails: the wooden ones and all others alike."""
    a, b = np.array(pts[0], float), np.array(pts[-1], float)
    e = (b - a) / np.hypot(*(b - a))
    n = np.array([-e[1], e[0]]) * 3.2
    long = float(np.hypot(*(b - a)))
    for q in np.arange(5, long, 8.5):
        c = a + e * q
        for s in (-1, 1):
            m = c + n * s
            face(
                d,
                [(*(m - e * 0.4), -0.5), (*(m + e * 0.4), -0.5), (*(m + e * 0.4), 3), (*(m - e * 0.4), 3)],
                (96, 74, 54),
                (0, -1, 0),
            )
    face(d, [(*(a - n), 3), (*(b - n), 3), (*(b + n), 3), (*(a + n), 3)], (176, 150, 116), (0, 0, 1))
    for s in (-1, 1):
        m, o = a + n * s, b + n * s
        face(d, [(*m, 3.6), (*o, 3.6), (*o, 4.3), (*m, 4.3)], (124, 92, 62), (0, -1, 0))


def crowns():
    """Some trees, painted once and set in their places in every size."""
    out = []
    for colour in [(86, 112, 56), (100, 126, 62), (74, 102, 54), (112, 132, 68), (92, 118, 66), (68, 94, 52)]:
        for _ in range(3):
            s = 220
            img = Image.new("RGBA", (s, s), (*colour, 0))
            d = ImageDraw.Draw(img)
            d.line([(s / 2, s * 0.98), (s / 2, s * 0.6)], fill=(78, 66, 50, 255), width=8)
            lumps = sorted(
                ((rng.normal(0, 0.17), rng.uniform(0.2, 0.7), rng.uniform(0.13, 0.22)) for _ in range(15)),
                key=lambda q: -q[1],
            )
            for lx, ly, r in lumps:
                for _ in range(90):
                    a, q = rng.uniform(0, 2 * np.pi), rng.random() ** 0.5
                    ux, uy = q * np.cos(a), q * np.sin(a)
                    light = 0.86 - 0.32 * (0.6 * ux + 0.8 * uy) * q + 0.35 * (0.5 - ly) + rng.uniform(-0.1, 0.1)
                    x, y, z = (0.5 + lx + ux * r) * s, (ly + uy * r) * s, rng.uniform(3, 6.5)
                    d.ellipse([x - z, y - z, x + z, y + z], fill=(*rgb(np.array(colour) * light), 255))
            out.append(img)
    return out


def plant(img, sprites, x, y, tall):
    px, py, deep = see(x, y, 0)
    size = int(tall * F / deep * K)
    if size < 3 or not (-size < px * K < W * K + size) or deep < 60:
        return
    s = sprites[rng.integers(len(sprites))].resize((size, size), Image.BILINEAR if size > 24 else Image.BOX)
    f = 0.8 * (1 - np.exp(-max(0.0, float(deep) - 500) / 5200))
    if f > 0.02:
        a = np.asarray(s, float).copy()
        a[..., :3] = a[..., :3] * (1 - f) + HAZE * f
        s = Image.fromarray(a.astype("uint8"), "RGBA")
    img.paste(s, (int(px * K - size / 2), int(py * K - size * 0.96)), s)


def woods(places, water):
    """Trees along the banks, in the gardens, in groves, and the forest of the plain in the north: drawn, not counted."""
    houses = np.array([b[:2] for b in places["buildings"]], float)
    spans = [np.array(p, float) for p in places["bridges"]]
    out = []

    def put(x, y, tall, free=9.0):
        if water(x, y) or np.min(np.hypot(*(houses - (x, y)).T)) < free:
            return
        if any(np.min(np.hypot(*(s - (x, y)).T)) < 22 for s in spans):
            return
        out.append((x, y, tall))

    for name, pts in places["rivers"]:
        if name not in WIDE:
            continue
        p = smooth(pts)
        for a, b in zip(p[:-1], p[1:], strict=True):
            long = np.hypot(*(b - a))
            n = np.array([-(b - a)[1], (b - a)[0]]) / max(long, 1e-6)
            for _ in range(rng.poisson(long / (13 if name == "Krka" else 9))):
                c = a + (b - a) * rng.random() + n * rng.choice([-1, 1]) * (WIDE[name] / 2 + abs(rng.normal(5, 3)))
                # the town stands open to the water; the fields hide behind willows
                if name == "Krka" and np.min(np.hypot(*(houses - c).T)) < 60 and rng.random() < 0.66:
                    continue
                put(*c, rng.uniform(7, 15), 11)
    for x, y in houses:
        for _ in range(rng.poisson(1.7)):
            put(x + rng.normal(0, 22), y + rng.normal(0, 22), rng.uniform(4, 9))
    for _ in range(38):
        cx, cy = rng.uniform(531600, 533800), rng.uniform(78750, 80200)
        if np.min(np.hypot(*(houses - (cx, cy)).T)) > 90:
            for _ in range(rng.integers(5, 40)):
                put(cx + rng.normal(0, 26), cy + rng.normal(0, 12), rng.uniform(9, 18))
    for _ in range(42000):  # the forest of the plain: closed, with clearings at its edge
        y = 79950 + 9000 * rng.random() ** 1.9
        x = 532600 + rng.uniform(-1, 1) * (900 + (y - 77835) * 0.68)
        if y > 80100 + 240 * np.sin(x / 260) + 170 * np.sin(x / 97 + 1):
            out.append((x, y, rng.uniform(19, 29)))
    return out


def main(source, folder):
    places = json.loads(Path(source).read_text("utf8"))
    near, far = land(places)
    lines = [np.array(r, float) for r in places["roads"]] + [smooth(p, 1) for n, p in places["rivers"] if n == "Krka"]
    ways = np.vstack([q[:-1] for q in lines]), np.vstack([q[1:] for q in lines])
    keep = np.hypot(*(ways[1] - ways[0]).T) > 0.5
    ways = ways[0][keep], ways[1][keep]
    buildings = [house(b, ways) for b in places["buildings"]]
    wet = np.asarray(near.water.filter(ImageFilter.MaxFilter(5)))

    def water(x, y):
        i, j = int((x - near.x0) / near.step), int((near.y1 - y) / near.step)
        return 0 <= i < near.size[0] and 0 <= j < near.size[1] and wet[j, i] > 40

    trees = woods(places, water)
    shadows(near, buildings, [t for t in trees if t[1] < 80300])
    img = view(near, far)
    sprites = crowns()
    things = [(float(see(*b["p"])[2]), "house", b) for b in buildings]
    things += [(float(see(x, y)[2]), "tree", (x, y, tall)) for x, y, tall in trees]
    things += [(float(see(*np.mean(p, 0))[2]), "bridge", p) for p in places["bridges"]]
    d = ImageDraw.Draw(img)
    for _, what, thing in sorted(things, key=lambda t: -t[0]):
        if what == "house":
            build(d, thing)
        elif what == "bridge":
            bridge(d, thing)
        else:
            plant(img, sprites, *thing)
    img.resize((W, H), Image.LANCZOS).save(Path(folder) / "town.webp", quality=78, method=6)
    for name, p in (("north", places["bridges"][0]), ("south", places["bridges"][1]), ("west", places["bridges"][2])):
        x, y, _ = see(*np.mean(p, 0), 3)
        print(name, round(float(x)), round(float(y)))


if __name__ == "__main__":
    main(*sys.argv[1:])
