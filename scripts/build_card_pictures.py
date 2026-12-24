"""The pictures on the cards of the dashboards that have no scene of their own, painted by rules alone.

    uv run --no-project --python 3.12 --with pillow --with numpy \
        python scripts/build_card_pictures.py <folder> [<municipalities.geojson> [name ...]]

One large motif each, that can be read at 230 points across: light from the upper left, the horizon a little above the
middle, 640 x 400. No photograph is behind them and no place is meant, but for the outlines of the municipalities (GURS,
from ``/api/v1/entities?type=municipality&format=geojson``) on the two maps. What is coloured on those maps is invented:
Picture.tsx writes "example" on them. Names that begin with ``field-`` are for dashboards that people make.
"""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H, K = 640, 400, 3
Y, X = np.mgrid[0 : H * K, 0 : W * K].astype(np.float32) / K
PICTURES = {}


def picture(f):
    PICTURES[f.__name__.replace("_", "-")] = f
    return f


def mix(a, b, t):
    return np.asarray(a, np.float32) * (1 - t) + np.asarray(b, np.float32) * t


def smooth(a, b, v):
    """0 at ``a``, 1 at ``b``, whichever is larger."""
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def moved(n, down, right):
    """The same field further down and to the right; its edge goes on where nothing comes in."""
    return np.pad(n, ((down * K, 0), (right * K, 0)), "edge")[: H * K, : W * K]


class Paint:
    """A picture in the making. Everything is given in points of 640 x 400."""

    def __init__(self, seed):
        self.r = np.random.default_rng(seed)
        self.rgb = np.zeros((H * K, W * K, 3), np.float32)

    def noise(self, across, flat=1.0, fall=0.55):
        """Smooth random numbers from 0 to 1; ``flat``: how much wider than high its patches are."""
        out, weight = np.zeros((H * K, W * K), np.float32), 1.0
        while across < W * K / 3:
            small = self.r.random((max(2, int(across * flat * H / W)) + 2, int(across) + 2)).astype(np.float32)
            out += weight * np.asarray(Image.fromarray(small).resize((W * K, H * K), Image.BICUBIC))
            weight, across = weight * fall, across * 2.2
        return (out - out.min()) / (out.max() - out.min())

    def lay(self, where, colour):
        self.rgb += (np.asarray(colour, np.float32) - self.rgb) * where[..., None]

    def sky(self, top, low, horizon=200):
        self.rgb[:] = mix(top, low, np.clip(Y / horizon, 0, 1)[..., None] ** 1.2)

    def glow(self, x, y, size, colour, much=1.0):
        d = np.hypot(X - x, Y - y) / size
        self.lay(np.clip(much * np.exp(-d * d), 0, 1), colour)

    def disc(self, x, y, size, colour):
        self.lay(np.clip((size - np.hypot(X - x, Y - y)) * 1.5 + 0.5, 0, 1), colour)

    def clouds(self, amount, top, low, light=(255, 255, 255), dark=(176, 190, 206), across=5):
        """Clouds between two heights; the light comes from the upper left."""
        n = self.noise(across, 2.0 if amount < 0.6 else 1.6, 0.5 if amount < 0.6 else 0.4)
        band = smooth(top - 40, top + 25, Y) * (1 - smooth(low - 50, low, Y))
        body = smooth(1 - amount - 0.09, 1 - amount + 0.13, n) * band
        shift = moved(n, 7, 6)
        self.lay(body * 0.96, mix(dark, light, np.clip((0.6 if amount < 0.6 else 0.42) + (n - shift) * (3.4 if amount < 0.6 else 2.2), 0, 1)[..., None]))

    def mask(self, points, soft=0.35):
        im = Image.new("L", (W * K, H * K))
        ImageDraw.Draw(im).polygon([(x * K, y * K) for x, y in points], fill=255)
        return np.asarray(im.filter(ImageFilter.GaussianBlur(soft * K)) if soft else im, np.float32) / 255

    def ridge(self, base, waves):
        x = np.linspace(-10, W + 10, 420)
        y = np.full_like(x, base)
        for height, length in waves:
            y += height * np.sin(x / length + self.r.random() * 6.3)
        return x, y

    def hill(self, line, light, dark, rough=0.5):
        """Land below a line, lit where it falls to the left."""
        x, y = line
        top = np.interp(X[0], x, y).astype(np.float32)
        slope = np.convolve(np.gradient(top) * K, np.ones(9) / 9, "same")
        down = np.clip((Y - top) / 70, 0, 1)
        t = np.clip(0.55 - slope * 0.55, 0, 1)[None, :] * (1 - down) + 0.5 * down
        t = np.clip(t + rough * (self.noise(26) - 0.5), 0, 1)
        self.lay(np.clip((Y - top) * K + 0.5, 0, 1), mix(dark, light, t[..., None]))

    def alps(self, base, high, seed, light, dark, snow=None):
        """Rocky peaks, each with a lit side at the left and a shaded one, the farther ones first."""
        r = np.random.default_rng(seed)
        rough, fine = self.noise(9, 0.8), self.noise(46, 0.7)
        peaks = [(x + r.uniform(-16, 16), high * (0.45 + 0.35 * r.random() + 0.22 * np.sin(x / 90 + seed))) for x in np.arange(-30, W + 60, 47)]
        peaks = [(x, h * 0.95) for x, h in peaks[::2]] + [(x, h * 0.72) for x, h in peaks[1::2]]
        for x, h in peaks:
            top = base - h
            wide = r.uniform(0.95, 1.25)
            fall = np.abs(X - x) / wide + 15 * (rough - 0.5) * np.clip(np.abs(X - x) / 24, 0, 1) + 5 * (fine - 0.5)
            here = np.clip((Y - top - fall) * K * 0.7 + 0.5, 0, 1)
            crest = x + (Y - top) * 0.16 + 46 * (rough - 0.5) * np.clip((Y - top) / 50, 0, 1) + 9 * (fine - 0.5)
            side = np.clip(0.22 + 0.6 * smooth(3, -3, X - crest) + 0.5 * (fine - 0.5) + 0.5 * (rough - 0.5), 0, 1)
            colour = mix(dark, light, side[..., None])
            if snow is not None:
                white = smooth(-12, 12, snow - Y + 52 * (rough - 0.5) + 60 * (fine - 0.5))[..., None]
                colour = colour * (1 - white) + mix((142, 166, 202), (253, 253, 255), side[..., None]) * white
            haze = 0.3 * np.clip((Y - top) / (h * 1.1), 0, 1)[..., None]  # paler towards the foot
            self.lay(here, colour * (1 - haze) + np.asarray((186, 204, 220), np.float32) * haze)

    def ground(self, far, near_colour, far_colour, rough=0.5, line=None):
        depth = np.clip((Y - far) / (H - far), 0, 1)
        n = self.noise(9, 4.0) * 0.6 + self.noise(120, 2.0) * 0.4
        colour = mix(far_colour, near_colour, depth[..., None]) * (1 - rough * 0.5 + rough * n)[..., None]
        top = far if line is None else np.interp(X[0], *line)
        self.lay(np.clip((Y - top) * K + 0.5, 0, 1), colour)

    def water(self, shape, light, dark, flat=7.0, soft=0.5):
        n = self.noise(16, flat, 0.65)
        t = np.clip(0.15 + 1.1 * (n - 0.25) + 0.12 * np.sin(Y * 1.1 + 14 * n), 0, 1)
        self.lay(shape if isinstance(shape, np.ndarray) else self.mask(shape, soft), mix(dark, light, t[..., None]))

    def draw(self, paint, blur=0.0, much=1.0):
        layer = Image.new("RGBA", (W * K, H * K))
        paint(Pen(layer))
        a = np.asarray(layer.filter(ImageFilter.GaussianBlur(blur * K)) if blur else layer, np.float32)
        if blur:  # the colour of a blurred edge is not black
            weight = np.maximum(a[..., 3:], 1)
            solid = np.asarray(layer, np.float32)
            colour = solid[..., :3].reshape(-1, 3)[solid[..., 3].ravel() > 0]
            a = np.dstack([np.broadcast_to(colour.mean(0) if len(colour) else 0, a[..., :3].shape), weight * (a[..., 3:] > 0)])
        self.lay(a[..., 3] / 255 * much, a[..., :3])

    def wood(self, line_x, line_y, size, count, light=(104, 138, 70), dark=(30, 58, 36), firs=0.6):
        """Trees standing along a line, the farther ones first."""
        x = np.sort(self.r.uniform(-10, W + 10, count))
        y = np.interp(x, line_x, line_y)
        order = np.argsort(y)
        r = self.r

        def trees(d):
            for i in order:
                (d.fir if r.random() < firs else d.tree)(x[i], y[i] + r.uniform(0, size * 0.3), size * r.uniform(0.7, 1.25), light, dark, r)

        self.draw(trees)

    def vignette(self, much=0.16):
        d = np.hypot((X - W / 2) / W, (Y - H / 2) / H)
        self.rgb *= (1 - much * smooth(0.35, 0.75, d))[..., None]

    def image(self):
        return Image.fromarray(np.clip(self.rgb, 0, 255).astype(np.uint8)).resize((W, H), Image.LANCZOS)


class Pen:
    """ImageDraw in points of 640 x 400, with the few things the motifs share."""

    def __init__(self, layer):
        self.d = ImageDraw.Draw(layer)

    def poly(self, points, fill):
        self.d.polygon([(x * K, y * K) for x, y in points], fill=tuple(fill))

    def line(self, points, fill, width=1.0):
        self.d.line([(x * K, y * K) for x, y in points], fill=tuple(fill), width=max(1, round(width * K)), joint="curve")

    def box(self, x0, y0, x1, y1, fill, r=0.0):
        self.d.rounded_rectangle([x0 * K, y0 * K, x1 * K, y1 * K], r * K, fill=tuple(fill))

    def dot(self, x, y, s, fill, tall=1.0):
        self.d.ellipse([(x - s) * K, (y - s * tall) * K, (x + s) * K, (y + s * tall) * K], fill=tuple(fill))

    def ring(self, x, y, s, colour, width):
        self.d.ellipse([(x - s) * K, (y - s) * K, (x + s) * K, (y + s) * K], outline=tuple(colour), width=round(width * K))

    def shade(self, a, b, t):
        return tuple(int(v) for v in mix(a, b, float(np.clip(t, 0, 1))))

    def fir(self, x, y, s, light, dark, r):
        self.box(x - s * 0.04, y - s * 0.2, x + s * 0.04, y, (62, 48, 38))
        for i in range(5):
            w, low = s * (0.3 - i * 0.05), y - s * (0.12 + i * 0.19)
            self.poly([(x - w, low), (x, low - s * 0.32), (x + w, low)], self.shade(dark, light, 0.12 + i * 0.05))
            self.poly([(x - w, low), (x, low - s * 0.32), (x - w * 0.1, low)], self.shade(dark, light, 0.4 + i * 0.08))

    def tree(self, x, y, s, light, dark, r):
        self.box(x - s * 0.05, y - s * 0.4, x + s * 0.05, y, (74, 58, 44))
        for i in range(46):
            a, far = r.random() * 6.28, r.random() ** 0.6 * s * 0.34
            cx, cy = x + np.cos(a) * far, y - s * 0.66 + np.sin(a) * far * 0.95
            t = 0.5 - (cy - (y - s * 0.66)) / s - (cx - x) / s * 0.8 + 0.24 * (r.random() - 0.5)
            self.dot(cx, cy, s * (0.07 + 0.06 * r.random()), self.shade(dark, light, t))

    def house(self, x, y, s, wall=(236, 229, 214), roof=(172, 82, 58), lit=False):
        """From its lower left corner: a gable to the front, a long side to the right."""
        w, long, h, top, back = s * 0.8, s * 1.25, s * 0.62, s * 0.5, s * 0.14
        self.poly([(x, y), (x + w, y), (x + w, y - h), (x + w / 2, y - h - top), (x, y - h)], wall)
        self.poly([(x + w, y), (x + w + long, y - back), (x + w + long, y - back - h), (x + w, y - h)], self.shade((0, 0, 0), wall, 0.8))
        e = s * 0.09
        self.poly(
            [(x + w + e, y - h + e), (x + w / 2, y - h - top - e), (x + w / 2 + long, y - h - top - back - e), (x + w + long + e, y - back - h + e)], roof
        )
        self.poly([(x - e, y - h + e), (x + w / 2, y - h - top - e), (x + w / 2 + e, y - h - top - e), (x, y - h + e * 2)], self.shade((0, 0, 0), roof, 0.7))
        glass, n = (255, 214, 130) if lit else (66, 82, 98), s * 0.13
        for p, q in ((0.18, 0.46), (0.6, 0.46)):
            self.box(x + w * p, y - h * q - n, x + w * p + n * 1.2, y - h * q + n * 0.5, glass)
        for p in (0.16, 0.46, 0.76):
            a, b = x + w + long * p, y - back * p - h * 0.46
            self.box(a, b - n, a + n * 1.2, b + n * 0.5, glass)

    def pylon(self, x, y, s, colour):
        w = s * 0.13
        for z in (-1, 1):
            self.line([(x + z * w, y), (x + z * w * 0.18, y - s)], colour, s * 0.02)
        for i in range(7):
            q, p, i0, i1 = y - s * i / 7, y - s * (i + 1) / 7, w * (1 - 0.82 * i / 7), w * (1 - 0.82 * (i + 1) / 7)
            for z in (-1, 1):
                self.line([(x - z * i0, q), (x + z * i1, p)], colour, s * 0.011)
        for up, arm in ((0.97, 0.19), (0.82, 0.3), (0.67, 0.23)):
            self.line([(x - s * arm, y - s * up), (x + s * arm, y - s * up)], colour, s * 0.02)
            self.line([(x - s * arm, y - s * up), (x, y - s * (up + 0.06))], colour, s * 0.01)
            self.line([(x + s * arm, y - s * up), (x, y - s * (up + 0.06))], colour, s * 0.01)

    def wire(self, a, b, sag, colour, width=0.8):
        t = np.linspace(0, 1, 40)
        self.line(list(zip(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t + sag * 4 * t * (1 - t), strict=True)), colour, width)

    def staff(self, x, low, high, wide, steps, step=2):
        """A gauge board as it stands in rivers."""
        self.box(x - wide * 0.12, high - 4, x + wide * 1.12, low, (92, 100, 106))
        self.box(x, high, x + wide, low, (250, 250, 246))
        each = (low - high) / steps
        for i in range(steps):
            y = low - each * (i + 1)
            red = (196, 40, 34) if i >= steps - step else (28, 40, 52)
            if i % 2 == 0:
                self.box(x, y, x + wide * 0.5, y + each, red)
            self.box(x + wide * 0.5, y, x + wide, y + each * 0.24, red)


SUMMER = ((58, 128, 200), (190, 220, 238))


def land(p, base=205, far=(150, 176, 200)):
    """Two rows of hills on the horizon, as on most of the pictures."""
    p.hill(p.ridge(base - 48, ((20, 75), (8, 27), (3, 9))), mix(far, (255, 255, 255), 0.18), far, 0.25)
    p.hill(p.ridge(base - 18, ((13, 62), (6, 21), (2, 7))), (112, 148, 116), (62, 100, 84), 0.5)


@picture
def rivers():
    p = Paint(4)
    p.sky(*SUMMER)
    p.clouds(0.45, 20, 150)
    land(p)
    p.ground(202, (104, 146, 60), (142, 170, 92))
    p.wood((-10, 650), (214, 210), 34, 70)
    p.water([(300, 212), (420, 212), (640, 300), (640, 400), (0, 400), (0, 330)], (150, 200, 214), (30, 92, 118))
    stone = (198, 190, 174)

    where = Image.new("L", (W * K, H * K))
    pen = ImageDraw.Draw(where)
    t = np.linspace(-10, 650, 80)
    crown = 206 - 30 * np.cos((t - 330) / 660 * np.pi)
    pen.polygon([(a * K, b * K) for a, b in [*zip(t, crown, strict=True), (650, 330), (-10, 330)]], fill=255)
    for x, half, top in ((92, 74, 226), (278, 88, 208), (478, 84, 212)):  # the arches
        pen.pieslice([(x - half) * K, top * K, (x + half) * K, (top + 2.1 * half) * K], 180, 360, fill=0)
        pen.rectangle([(x - half) * K, (top + 1.05 * half - 1) * K, (x + half) * K, 340 * K], fill=0)
    m = np.asarray(where.filter(ImageFilter.GaussianBlur(1)), np.float32) / 255
    blocks = 0.86 + 0.14 * p.noise(70, 2.4) - 0.1 * ((Y % 9) < 1) - 0.1 * (((X + 11 * (Y // 9 % 2)) % 22) < 1)
    under = 1 - smooth(280, 330, Y) * 0.35
    p.lay(m, (np.asarray(stone, np.float32) * (blocks * under)[..., None]))
    p.draw(lambda d: d.line(list(zip(t, crown - 2, strict=True)), (226, 220, 206), 6))
    p.water((Y > 326) * np.ones_like(X), (142, 194, 210), (24, 82, 110))
    p.draw(lambda d: [d.box(x - 6, 322, x + 26, 332, (120, 112, 98)) for x in (176, 372)])
    p.draw(lambda d: d.poly([(176, 330), (380, 330), (350, 372), (200, 372)], (40, 70, 84)), 9, 0.35)
    p.draw(lambda d: d.staff(548, 384, 214, 38, 12, 3))
    p.water((Y > 352 + 1.5 * np.sin(X / 6)) * smooth(520, 530, X) * (1 - smooth(604, 612, X)), (150, 200, 214), (30, 92, 118))
    return p


@picture
def weather():
    p = Paint(21)
    p.sky((40, 104, 178), (214, 228, 232), 250)
    p.glow(110, 70, 150, (255, 236, 176), 0.85)
    p.disc(110, 70, 30, (255, 250, 226))
    p.alps(250, 100, 5, (196, 204, 208), (106, 126, 148), 185)
    p.hill(p.ridge(236, ((16, 90), (6, 24), (3, 8))), (122, 160, 84), (52, 92, 62), 0.6)
    p.ground(286, (116, 152, 60), (146, 172, 84), 0.5, p.ridge(292, ((10, 130), (3, 30))))
    # the storm at the right, with its rain
    n = p.noise(4.6, 1.25, 0.42)
    edge = 330 + 60 * (p.noise(4) - 0.5) * 2 - (Y - 60) * 0.35
    storm = smooth(0, 70, X - edge + 90 * (n - 0.5)) * (1 - smooth(120, 190, Y + 60 * (n - 0.5)))
    lit = np.clip(0.55 + (n - moved(n, 6, 8)) * 3.6 - smooth(20, 160, Y) * 0.5 - smooth(330, 640, X) * 0.15, 0, 1)
    rain = smooth(372, 420, X - (Y - 150) * -0.2) * (1 - smooth(590, 640, X - (Y - 150) * -0.2)) * smooth(120, 170, Y) * (1 - smooth(270, 320, Y))
    streak = 0.55 + 0.45 * p.noise(90, 0.06)
    p.lay(rain * streak * 0.8, (96, 116, 140))
    p.lay(storm, mix((44, 56, 76), (236, 240, 246), lit[..., None]))

    def bolt(d):
        d.line([(470, 150), (452, 192), (474, 198), (448, 262)], (255, 250, 210), 3.4)
        d.line([(462, 196), (486, 222), (480, 240)], (255, 250, 210), 1.8)

    p.draw(bolt, 7, 0.9)
    p.draw(bolt)
    p.wood((-10, 650), (318, 326), 30, 34)
    p.draw(lambda d: [d.house(x, y, s) for x, y, s in ((150, 352, 34), (222, 340, 28), (96, 336, 26))])
    p.wood((-10, 650), (392, 398), 46, 14)
    return p


def city(p, far, low, seed, light, dark, windows, wide=(16, 40), high=(20, 74), towers=1.0, lit=0.3):
    """A row of blocks of flats and offices."""
    r = np.random.default_rng(seed)

    def blocks(d):
        x = -10.0
        while x < W:
            w, h = r.uniform(*wide), r.uniform(*high) * (towers if r.random() < 0.2 else 1)
            t = r.random()
            d.box(x, low - h, x + w, low + 40, d.shade(dark, light, 0.35 + 0.5 * t))
            d.box(x + w * 0.72, low - h, x + w, low + 40, d.shade(dark, light, 0.1 + 0.4 * t))
            for a in np.arange(x + 3, x + w * 0.68 - 2, 5.5):
                for b in np.arange(low - h + 4, low - 3, 7):
                    d.box(a, b, a + 2.8, b + 3.6, windows if r.random() < lit else d.shade(dark, light, 0.12))
            x += w + r.uniform(-2, 7)

    p.draw(blocks)
    p.lay(np.full_like(X, far) * (Y > low - high[1] * max(1, towers) - 5), p.rgb.mean((0, 1)))


@picture
def air():
    p = Paint(8)
    p.sky((66, 128, 192), (246, 226, 196), 210)
    p.glow(140, 118, 120, (255, 226, 160), 0.7)
    p.disc(140, 112, 22, (255, 246, 214))
    p.alps(196, 78, 13, (176, 186, 202), (112, 130, 158), 128)
    p.hill(p.ridge(188, ((14, 70), (5, 22))), (112, 138, 122), (66, 96, 96), 0.4)
    p.ground(236, (120, 116, 110), (150, 146, 138), 0.3)
    haze = p.noise(6, 4)
    city(p, 0.0, 262, 3, (206, 190, 176), (110, 104, 112), (255, 224, 160), high=(20, 52))
    p.lay(smooth(172, 214, Y + 26 * (haze - 0.5)) * 0.62 * np.ones_like(X), (224, 196, 158))

    def stack(d):
        for x, top, w in ((470, 96, 11), (518, 122, 9)):
            d.poly([(x - w * 0.7, top), (x + w * 0.7, top), (x + w, 330), (x - w, 330)], (206, 200, 194))
            d.poly([(x + w * 0.15, top), (x + w * 0.7, top), (x + w, 330), (x + w * 0.2, 330)], (160, 152, 150))
            for i in range(3):
                d.box(x - w * 0.76, top + 4 + i * 20, x + w * 0.76, top + 13 + i * 20, (192, 62, 48))

    p.draw(stack)
    r = np.random.default_rng(2)
    for x, y in ((470, 92), (518, 118)):  # smoke that is held down and drifts under the lid
        for i in range(46):
            t = i / 46
            p.lay(
                np.clip(
                    0.34 * np.exp(-((np.hypot((X - x + t * 330 + r.normal(0, 5)) / 1.5, Y - y + 34 * np.sin(t * 1.5) + r.normal(0, 5)) / (6 + 26 * t)) ** 2)),
                    0,
                    1,
                ),
                mix((250, 246, 240), (206, 190, 172), t),
            )
    city(p, 0.0, 330, 9, (222, 206, 190), (88, 86, 98), (255, 222, 150), wide=(26, 54), high=(26, 78))
    p.lay(smooth(250, 330, Y + 30 * (haze - 0.5)) * (1 - smooth(330, 400, Y)) * 0.42, (226, 198, 162))
    p.ground(352, (74, 104, 58), (100, 128, 76), 0.5)
    p.wood((-10, 650), (372, 372), 44, 34, (120, 146, 80), (44, 70, 46), 0.15)
    return p


@picture
def energy():
    p = Paint(12)
    p.sky((26, 34, 82), (250, 160, 92), 232)
    p.clouds(0.42, 60, 200, (255, 190, 150), (112, 82, 128), 4)
    p.glow(230, 226, 150, (255, 206, 120), 0.75)
    p.hill(p.ridge(206, ((14, 80), (6, 23))), (104, 82, 116), (66, 58, 98), 0.3)
    p.ground(240, (26, 32, 50), (54, 50, 78), 0.3, p.ridge(236, ((6, 90), (2, 20))))
    r = np.random.default_rng(6)

    def lights(d):
        for _ in range(420):
            y = 246 + 74 * r.random() ** 1.6
            x = 330 + r.normal(0, 150) * (0.5 + (y - 240) / 80)
            d.dot(x, y, 0.7 + (y - 240) / 62, (255, 214, 130) if r.random() < 0.8 else (255, 246, 224))

    p.draw(lights, 3.2, 0.8)
    p.draw(lights)
    near, mid, far = (150, 392, 330), (398, 300, 170), (512, 268, 98)
    dark = (22, 24, 40)

    def wires(d):
        for up, arm in ((0.97, 0.19), (0.82, 0.3), (0.67, 0.23)):
            for z in (-1, 1):
                ends = [(x + z * s * arm, y - s * up) for x, y, s in (near, mid, far)]
                d.wire(ends[0], ends[1], 26, (255, 206, 140), 1.5)
                d.wire(ends[1], ends[2], 10, (255, 206, 140), 1.0)
                d.wire((ends[0][0] - 330, ends[0][1] - 40), ends[0], 44, (255, 206, 140), 1.8)

    p.draw(wires, 2.4, 0.7)
    p.draw(wires)
    p.draw(lambda d: [d.pylon(*t, dark) for t in (far, mid, near)])
    return p


@picture
def network_charge():
    """A clock whose ring has the colours of the time blocks, over the lines of the grid at dusk."""
    p = energy()

    def ring(d):
        d.dot(330, 196, 158, (14, 22, 44))
        for first, last, colour in ((22, 30, (247, 211, 161)), (6, 7, (238, 154, 91)), (7, 14, (194, 69, 63)), (14, 16, (238, 154, 91)), (16, 20, (194, 69, 63)), (20, 22, (238, 154, 91))):
            turn = (np.linspace(first + 0.06, last - 0.06, 40) / 12 - 0.5) * np.pi
            outer = [(330 + 150 * np.cos(t), 196 + 150 * np.sin(t)) for t in turn]
            inner = [(330 + 112 * np.cos(t), 196 + 112 * np.sin(t)) for t in turn[::-1]]
            d.poly(outer + inner, colour)
        for h in range(24):
            t = (h / 12 - 0.5) * np.pi
            r = 92 if h % 6 == 0 else 98
            d.line([(330 + r * np.cos(t), 196 + r * np.sin(t)), (330 + 104 * np.cos(t), 196 + 104 * np.sin(t))], (214, 224, 236), 4 if h % 6 == 0 else 2)
        d.line([(330, 196), (330 + 82 * np.cos(2.5), 196 + 82 * np.sin(2.5))], (255, 255, 255), 6)
        d.line([(330, 196), (330 + 52 * np.cos(-0.9), 196 + 52 * np.sin(-0.9))], (255, 255, 255), 8)
        d.dot(330, 196, 9, (250, 196, 50))

    p.draw(lambda d: d.dot(330, 204, 166, (0, 0, 0)), 9, 0.4)
    p.draw(ring)
    return p


@picture
def battery():
    """Battery cabinets at dusk, their windows filled to different heights, under the lines of the grid."""
    p = energy()

    def cabinets(d):
        for i, full in enumerate((9, 7, 4)):
            x = 196 + i * 92
            d.poly([(x, 112), (x + 82, 112), (x + 82, 306), (x, 306)], (214, 222, 230))
            d.poly([(x + 70, 112), (x + 82, 112), (x + 82, 306), (x + 70, 306)], (166, 178, 192))
            for y in (124, 132, 140):
                d.line([(x + 10, y), (x + 62, y)], (128, 142, 158), 3)
            d.poly([(x + 12, 154), (x + 60, 154), (x + 60, 294), (x + 12, 294)], (12, 24, 34))
            for c in range(10):
                y = 286 - c * 13.4
                d.poly([(x + 17, y - 9), (x + 55, y - 9), (x + 55, y), (x + 17, y)], (66, 214, 164) if c < full else (28, 52, 60))
        d.poly([(176, 306), (488, 306), (488, 318), (176, 318)], (92, 100, 112))

    p.draw(lambda d: d.poly([(188, 118), (474, 118), (486, 322), (176, 322)], (0, 0, 0)), 10, 0.45)
    p.draw(cabinets)
    p.glow(330, 220, 150, (66, 214, 164), 0.22)
    return p


@picture
def events():
    p = Paint(15)
    p.sky((52, 66, 100), (226, 150, 104), 220)
    p.hill(p.ridge(196, ((22, 90), (8, 26), (3, 8))), (78, 74, 84), (40, 46, 62), 0.4)
    p.glow(486, 206, 120, (255, 150, 60), 0.85)
    r = np.random.default_rng(3)
    for i in range(70):  # the smoke of the wood that burns
        t = i / 70
        size = 12 + 62 * t
        x, y = 480 - 210 * t**1.4 + r.normal(0, 12 + 20 * t), 196 - 190 * t + r.normal(0, 8)
        p.lay(
            np.clip(0.42 * np.exp(-((np.hypot(X - x, Y - y) / size) ** 2)), 0, 1), mix((120, 84, 72), (72, 70, 82), min(1, t * 1.5)) * (0.85 + 0.3 * r.random())
        )
    p.wood((-10, 650), (240, 236), 44, 90, (70, 82, 58), (20, 28, 32), 0.85)

    def flames(d):
        q = np.random.default_rng(8)
        for x in np.arange(400, 580, 9):
            h = 18 + 34 * q.random() * (1 - abs(x - 488) / 110)
            for s, c in ((1, (240, 96, 30)), (0.66, (255, 168, 48)), (0.36, (255, 236, 150))):
                d.poly(
                    [(x - 8 * s, 238), (x - 3 * s, 238 - h * s * 0.6), (x + q.uniform(-4, 4), 238 - h * s), (x + 5 * s, 238 - h * s * 0.5), (x + 9 * s, 238)], c
                )

    p.draw(flames, 7, 0.8)
    p.draw(flames)
    p.ground(240, (62, 66, 58), (96, 88, 70), 0.5)
    p.lay(p.mask([(-10, 330), (650, 306), (650, 400), (-10, 400)]), np.asarray((64, 68, 78), np.float32) * (0.85 + 0.3 * p.noise(90))[..., None])
    p.draw(
        lambda d: [
            d.poly([(x, 384 - x * 0.02), (x + 52, 383 - x * 0.02), (x + 50, 389 - x * 0.02), (x - 4, 390 - x * 0.02)], (228, 226, 214))
            for x in range(-20, 640, 100)
        ]
    )
    p.draw(lambda d: d.box(78, 346, 436, 364, (12, 14, 20)), 5, 0.65)
    red, deep = (206, 34, 30), (150, 20, 22)

    def engine(d):
        d.box(84, 212, 330, 336, red, 5)  # the body
        d.poly([(330, 212), (404, 212), (426, 262), (430, 336), (330, 336)], red)
        d.box(84, 304, 430, 338, deep, 3)
        d.box(84, 288, 429, 298, (246, 224, 74))
        d.box(84, 298, 429, 302, (250, 250, 246))
        for i in range(3):  # the lockers
            d.box(98 + i * 62, 226, 152 + i * 62, 282, (196, 200, 206), 2)
            for k in range(8):
                d.box(98 + i * 62, 226 + k * 7, 152 + i * 62, 227.4 + k * 7, (150, 156, 164))
        d.box(290, 224, 326, 268, (54, 74, 96), 3)
        d.poly([(338, 224), (396, 224), (412, 264), (338, 264)], (60, 84, 108))
        d.poly([(338, 224), (366, 224), (350, 264), (338, 264)], (130, 160, 182))
        d.box(96, 196, 322, 202, (200, 204, 208))  # the ladder
        d.box(96, 206, 322, 211, (200, 204, 208))
        for x in range(104, 320, 15):
            d.box(x, 196, x + 3, 211, (176, 182, 188))
        d.box(340, 200, 398, 212, (40, 70, 150), 3)
        for x in (144, 372):
            d.dot(x, 340, 27, (26, 28, 34))
            d.dot(x, 340, 14, (176, 182, 188))
            d.dot(x, 340, 6, (90, 96, 104))
        d.box(416, 306, 432, 318, (255, 246, 206), 3)

    p.draw(engine)
    for x in (354, 386):
        p.glow(x, 200, 44, (70, 140, 255), 0.85)
        p.glow(x, 203, 10, (226, 240, 255), 1.0)
    p.lay(np.clip(1 - np.abs((Y - 312) / (4 + np.maximum(X - 430, 0) * 0.2)), 0, 1) * (X > 430) * np.exp(-np.maximum(X - 430, 0) / 110) * 0.6, (255, 240, 190))
    return p


@picture
def exposure():
    p = Paint(30)
    p.sky(*SUMMER)
    p.clouds(0.45, 16, 110)
    p.hill(p.ridge(120, ((22, 100), (8, 28))), (150, 178, 160), (96, 132, 130), 0.4)
    x = np.linspace(-10, 650, 200)
    slope = (x, 78 + 190 * smooth(-60, 420, x) + 4 * np.sin(x / 21))
    p.hill(slope, (118, 156, 78), (52, 92, 52), 0.7)
    p.ground(262, (112, 150, 66), (140, 166, 88), 0.4, (x, 262 + 6 * np.sin(x / 80)))
    p.wood((-10, 60, 230, 300), (108, 118, 222, 260), 34, 60)
    # earth that would slide, and its scar
    scar = p.mask([(150, 152), (196, 150), (250, 214), (322, 268), (226, 282), (186, 220)], 1.5)
    p.lay(scar, mix((112, 80, 54), (186, 146, 100), p.noise(40)[..., None]))
    p.water([(400, 262), (470, 262), (640, 330), (640, 400), (330, 400), (430, 320)], (150, 200, 214), (34, 96, 122))
    r = np.random.default_rng(4)
    houses = [
        (300, 292, 28),
        (352, 284, 24),
        (246, 316, 32),
        (330, 330, 36),
        (410, 300, 27),
        (182, 344, 38),
        (276, 372, 44),
        (470, 292, 24),
        (530, 286, 24),
        (100, 376, 44),
        (572, 306, 28),
    ]

    def village(d):
        for a, b, s in houses:
            d.house(a, b, s, [(238, 231, 216), (228, 214, 190), (242, 240, 232)][r.integers(3)], [(174, 84, 60), (152, 72, 54), (186, 102, 72)][r.integers(3)])

    p.draw(village)
    p.draw(
        lambda d: [
            d.tree(a, b, s, (124, 154, 72), (42, 74, 40), r)
            for a, b, s in ((60, 360, 44), (232, 344, 34), (388, 342, 36), (516, 312, 30), (620, 318, 36), (160, 396, 50))
        ]
    )
    t = np.linspace(0, 1, 40)
    flood = [*zip(360 + 290 * t, 262 + 16 * np.sin(t * 5) - 6 * t, strict=True), (660, 420), (250, 420), (300, 352), (356, 306)]
    slide = [(136, 134), (214, 132), (290, 212), (372, 288), (352, 336), (236, 346), (162, 250)]
    for shape, fill, edge in ((flood, (28, 108, 214), (16, 74, 170)), (slide, (232, 116, 30), (190, 78, 14))):
        p.lay(p.mask(shape, 1.0) * 0.42, fill)
        p.draw(lambda d, s=shape, e=edge: d.line([*s, s[0]], e, 3.2))
    return p


@picture
def data_quality():
    p = Paint(40)
    p.sky((44, 118, 196), (200, 226, 240))
    p.clouds(0.36, 60, 190)
    land(p, 262)
    p.ground(262, (102, 148, 58), (146, 174, 92))
    p.wood((-10, 650), (274, 270), 26, 46)

    def station(d):
        steel, shade = (226, 230, 234), (150, 158, 166)
        d.line([(166, 384), (166, 70)], shade, 7)
        d.line([(164.6, 384), (164.6, 70)], steel, 4)
        for z in (-1, 1):
            d.line([(165, 190), (165 + z * 74, 388)], (176, 184, 190), 1.4)
        d.line([(110, 96), (222, 96)], steel, 4)
        d.line([(112, 96), (112, 78)], steel, 3)  # the cups of the wind
        for a, b in ((-16, 0), (14, -4), (4, 6)):
            d.line([(112, 76), (112 + a, 76 + b)], shade, 2)
            d.dot(112 + a, 76 + b, 6, (44, 52, 62))
        d.line([(220, 96), (220, 74)], steel, 3)
        d.poly([(196, 70), (242, 62), (250, 74), (238, 76), (196, 74)], (44, 52, 62))
        for i in range(8):  # the screen of the thermometer
            d.box(186, 152 + i * 8, 230, 157 + i * 8, (250, 250, 248), 2)
            d.box(190, 157 + i * 8, 226, 160 + i * 8, (170, 178, 186))
        d.line([(166, 184), (188, 184)], shade, 4)
        d.poly([(98, 236), (158, 220), (158, 256), (98, 272)], (30, 52, 96))
        for i in range(1, 4):
            d.line([(98 + i * 15, 236 - i * 4), (98 + i * 15, 272 - i * 4)], (130, 156, 196), 1)
        d.line([(98, 254), (158, 238)], (130, 156, 196), 1)
        d.box(148, 280, 184, 330, (236, 238, 240), 3)
        d.box(172, 280, 184, 330, (196, 202, 208), 3)

    p.draw(station)
    # what it measures: a smooth course, and one value that cannot be right
    a = np.linspace(286, 616, 23)
    b = 214 - 34 * np.sin((a - 286) / 52) - 14 * np.sin((a - 286) / 21)
    odd = 14
    b[odd] = 92
    good = [(u, v) for i, (u, v) in enumerate(zip(a, b, strict=True)) if i != odd]

    def curve(d):
        d.line(good, (255, 255, 255), 4.4)
        for u, v in good:
            d.dot(u, v, 7, (255, 255, 255))
            d.dot(u, v, 4.8, (10, 104, 122))

    p.draw(lambda d: d.line(good, (16, 60, 90), 8), 4, 0.35)
    p.draw(curve)
    p.glow(a[odd], b[odd], 44, (255, 236, 226), 0.65)
    p.draw(lambda d: (d.dot(a[odd], b[odd], 11, (255, 255, 255)), d.dot(a[odd], b[odd], 8.4, (212, 44, 34)), d.ring(a[odd], b[odd], 27, (212, 44, 34), 5)))
    return p


@picture
def ops_collection():
    p = Paint(51)
    p.sky((10, 22, 40), (18, 44, 66), 400)
    p.lay(smooth(306, 312, Y) * np.ones_like(X), mix((16, 34, 52), (6, 14, 26), smooth(310, 400, Y)[..., None]))
    r = np.random.default_rng(1)
    colours = [(64, 214, 190), (90, 176, 255), (255, 196, 84), (150, 230, 120), (240, 130, 170)]
    ways = []
    for i in range(20):  # from everywhere into the machines
        y0, y1 = -30 + 440 * (i + 0.5) / 20, 120 + 160 * (i + 0.5) / 20
        t = np.linspace(0, 1, 60)
        s = t * t * (3 - 2 * t)
        ways.append((list(zip(-10 + 352 * t, y0 + (y1 - y0) * s, strict=True)), colours[i % 5]))

    def streams(d):
        for w, c in ways:
            d.line(w, tuple(int(v * 0.55) for v in c), 1.6)

    def drops(d):
        q = np.random.default_rng(7)
        for w, c in ways:
            for _ in range(5):
                x, y = w[int(q.integers(0, 58))]
                d.dot(x, y, q.uniform(2.0, 4.4), c)

    p.draw(streams, 3, 0.8)
    p.draw(streams)
    for k, c in enumerate(colours):
        p.draw(lambda d, k=k, c=c: [d.dot(*w[j], 7, c) for i, (w, _) in enumerate(ways) if i % 5 == k for j in (12 + i, 38 + i % 9)], 5, 0.7)
    p.draw(drops)

    def racks(d):
        for i, x in enumerate((334, 430, 526)):
            d.box(x, 54, x + 88, 336, (30, 40, 54), 4)
            d.box(x + 5, 60, x + 83, 330, (12, 18, 28), 2)
            for k in range(13):
                y = 65 + k * 20.4
                d.box(x + 8, y, x + 80, y + 17, (44, 56, 72), 2)
                d.box(x + 8, y, x + 80, y + 3, (66, 80, 98), 2)
                for m in range(5):
                    d.box(x + 34 + m * 8.6, y + 6, x + 40 + m * 8.6, y + 13, (22, 30, 42))
                for m in range(2):
                    d.dot(x + 15 + m * 8, y + 9.6, 2.5, colours[r.integers(0, 4)] if r.random() < 0.9 else (60, 70, 84))

    p.draw(racks)
    state = np.random.default_rng(1)

    def shine(d):
        for x in (334, 430, 526):
            for k in range(13):
                d.dot(x + 19, 74.6 + k * 20.4, 6, colours[state.integers(0, 2)])

    p.draw(shine, 5, 0.6)
    p.lay(smooth(336, 340, Y) * (1 - smooth(340, 396, Y)) * smooth(320, 350, X) * 0.4, np.flipud(np.roll(p.rgb, -int((672 - H) * K), 0)))
    return p


@picture
def new_sources():
    p = Paint(60)
    p.sky((4, 8, 24), (12, 30, 70), 330)
    r = np.random.default_rng(12)
    p.draw(lambda d: [d.dot(r.uniform(0, W), r.uniform(0, 300), r.uniform(0.4, 1.4), (226, 234, 250)) for _ in range(170)])
    cx, cy, size = 250, 760, 520  # the edge of the Earth
    d = np.hypot(X - cx, Y - cy)
    p.lay(np.clip(np.exp(-(((d - size) / 20) ** 2)) * (d > size), 0, 1) * 0.9, (120, 196, 255))
    p.lay(np.clip(np.exp(-(((d - size) / 52) ** 2)) * (d > size), 0, 1) * 0.45, (60, 140, 240))
    inside = np.clip((size - d) * K + 0.5, 0, 1)
    n, q = p.noise(5, 1.6, 0.6), p.noise(7, 2.6, 0.6)
    ground = mix((18, 74, 138), (34, 112, 172), n[..., None])
    shore = smooth(0.52, 0.55, n)[..., None]
    ground = ground * (1 - shore) + mix((60, 112, 62), (156, 146, 94), np.clip((n - 0.52) * 3.4, 0, 1)[..., None]) * shore
    p.lay(inside, ground * (0.55 + 0.6 * np.clip((size - d) / 120, 0, 1))[..., None])
    p.lay(inside * smooth(0.52, 0.72, q) * 0.85, (246, 250, 255))
    p.lay(np.clip(np.exp(-(((size - d) / 16) ** 2)) * (d < size), 0, 1) * 0.55, (150, 210, 255))
    x, y = 420, 128
    p.lay(p.mask([(x - 10, y + 36), (x + 4, y + 40), (356, 320), (196, 296)], 3) * 0.3, (110, 230, 220))

    def satellite(d):
        def turn(points, a=-0.42):
            c, s = np.cos(a), np.sin(a)
            return [(x + u * c - v * s, y + u * s + v * c) for u, v in points]

        for z in (-1, 1):
            d.poly(turn([(z * 30, -4), (z * 56, -4), (z * 56, 4), (z * 30, 4)]), (150, 158, 170))
            d.poly(turn([(z * 52, -34), (z * 188, -34), (z * 188, 34), (z * 52, 34)]), (196, 204, 214))
            for i in range(6):
                for k in range(3):
                    u, v = 55 + i * 22.2, -31 + k * 21
                    d.poly(
                        turn([(z * u, v), (z * (u + 19.6), v), (z * (u + 19.6), v + 19), (z * u, v + 19)]),
                        d.shade((20, 42, 104), (70, 122, 204), 0.2 + 0.1 * i * (z < 0) + 0.12 * (2 - k) + 0.1 * (z < 0)),
                    )
        d.poly(turn([(-32, -38), (32, -38), (32, 38), (-32, 38)]), (222, 184, 96))
        d.poly(turn([(8, -38), (32, -38), (32, 38), (8, 38)]), (164, 126, 56))
        d.poly(turn([(-32, -38), (8, -38), (8, -30), (-32, -30)]), (250, 226, 156))
        d.poly(turn([(-14, 38), (14, 38), (24, 60), (-24, 60)]), (206, 212, 220))
        d.poly(turn([(-24, 60), (24, 60), (20, 65), (-20, 65)]), (110, 120, 134))

    p.draw(satellite)
    return p


@picture
def training_data():
    """Many curves of many years run together over dark hills towards the light: the last two parts of time stand apart."""
    p = Paint(31)
    p.sky((10, 18, 44), (232, 150, 92), 300)
    p.clouds(0.62, -20, 210, (226, 158, 128), (52, 42, 82), 4)
    p.hill(p.ridge(300, ((14, 110), (5, 32))), (62, 52, 92), (30, 28, 58), 0.4)
    p.ground(344, (18, 22, 46), (30, 32, 60), 0.4, p.ridge(346, ((7, 90), (3, 26))))
    for left, strength in ((452, 0.16), (546, 0.3)):
        p.draw(lambda d, left=left: d.box(left, -5, 645, 405, (255, 226, 170)), 0, strength)
    colours = [
        (61, 150, 240),
        (250, 128, 66),
        (20, 208, 168),
        (250, 184, 40),
        (238, 128, 178),
        (142, 118, 246),
        (120, 206, 90),
    ]
    x = np.arange(-6, 648, 2.0)
    for i, c in enumerate(colours):
        begin = [-6, 60, 190, 120, 262, 330, 30][i]
        walk = np.convolve(p.r.normal(0, 1, len(x) + 24), np.hanning(25), "valid")[: len(x)]
        height = 74 + 41 * i + 10 * np.sin(x / (17 + 5 * i) + i) + 3.4 * walk
        points = [(float(a), float(b)) for a, b in zip(x, height, strict=True) if a >= begin]
        p.draw(lambda d, q=points, c=c: d.line(q, c, 11), 8, 0.55)
        p.draw(lambda d, q=points, c=c: d.line(q, c, 4.4))
        p.draw(lambda d, q=points: d.line(q, (255, 250, 236), 1.3), 0, 0.75)
        a, b = points[0]
        p.draw(lambda d, a=a, b=b, c=c: (d.dot(a, b, 6.4, c), d.dot(a, b, 3, (255, 250, 236))))
    return p


@picture
def across_border():
    p = Paint(77)
    p.sky((60, 134, 206), (216, 232, 238), 150)
    p.clouds(0.4, 10, 110)
    p.hill(p.ridge(140, ((8, 120), (3, 30))), (164, 188, 206), (134, 164, 190), 0.2)
    p.water((Y > 146) * np.ones_like(X), (120, 188, 212), (28, 104, 152))
    x = np.linspace(-10, 650, 200)
    coast = (x, 214 + 26 * np.sin(x / 105 + 2.2) + 6 * np.sin(x / 31))
    p.lay(np.clip((Y - np.interp(X[0], coast[0], coast[1] - 5)) * K, 0, 1), (232, 220, 180))
    p.ground(196, (108, 150, 62), (150, 176, 96), 0.4, coast)
    patch = (np.floor((X + Y * 0.7) / (18 + (Y - 190) * 0.32)) * 7 + np.floor(np.maximum(Y - 190, 0) ** 0.9 / 13) * 5).astype(int) % 5
    fields = np.array([(128, 162, 78), (164, 170, 96), (108, 146, 64), (188, 176, 112), (138, 166, 84)], np.float32)[patch]
    p.lay(np.clip((Y - np.interp(X[0], coast[0], coast[1] + 6)) / 8, 0, 1) * 0.7, fields * (0.82 + 0.3 * p.noise(80))[..., None])
    t = np.linspace(0, 1, 60)
    middle = 330 + 120 * np.sin(t * 5.4) * (0.35 + t) - 40 * t
    y, half = 206 + 200 * t**1.25, 9 + 48 * t**1.3
    river = [*zip(middle - half, y, strict=True), *reversed(list(zip(middle + half, y, strict=True)))]
    p.lay(p.mask([(a + (5 if i > 59 else -5), b) for i, (a, b) in enumerate(river)], 1.0), (206, 200, 170))
    p.water(river, (140, 200, 218), (30, 104, 140), 5)
    r = np.random.default_rng(3)
    spots = [(120, 262, 30), (150, 268, 26), (86, 276, 30), (520, 250, 24), (556, 258, 26), (590, 252, 24), (500, 262, 26)]
    p.draw(lambda d: [d.house(*s, roof=(184, 92, 62)) for s in spots])
    p.draw(
        lambda d: [
            d.tree(a, b, s, (120, 152, 72), (40, 74, 42), r)
            for a, b, s in ((200, 288, 30), (62, 300, 34), (470, 290, 30), (612, 290, 34), (250, 262, 22), (30, 392, 56), (92, 398, 50))
        ]
    )
    a = np.linspace(-10, 650, 34)  # the border runs across the river

    def border(d):
        for i in range(0, 33, 2):
            u, v = a[i], a[i + 1]
            d.line([(u, 326 - 0.03 * u + 5 * np.sin(u / 60)), (v, 326 - 0.03 * v + 5 * np.sin(v / 60))], (255, 255, 255), 7)

    p.draw(border, 3, 0.5)
    p.draw(border)

    def stone(d):
        d.poly([(556, 392), (556, 318), (566, 306), (590, 306), (598, 318), (598, 392)], (240, 238, 230))
        d.poly([(586, 392), (586, 306), (590, 306), (598, 318), (598, 392)], (190, 186, 176))
        d.box(556, 330, 586, 338, (196, 44, 36))

    p.draw(stone)
    p.draw(lambda d: d.staff(420, 372, 262, 24, 10, 2))
    return p


@picture
def property():
    """A home with a price on it: no number, for what homes cost is on the page."""
    p = Paint(33)
    p.sky(*SUMMER)
    p.clouds(0.42, 10, 150)
    land(p, 214)
    p.ground(214, (106, 150, 62), (146, 174, 94), 0.4)
    p.wood((-10, 650), (232, 226), 30, 60, firs=0.3)
    r = np.random.default_rng(4)
    walls = [(238, 231, 216), (228, 214, 190), (242, 240, 232)]
    far = [(20, 262, 26), (74, 268, 28), (560, 262, 27), (600, 272, 30), (132, 258, 24), (512, 254, 24)]
    p.draw(lambda d: [d.house(x, y, s, walls[i % 3], [(174, 84, 60), (150, 72, 54)][i % 2]) for i, (x, y, s) in enumerate(far)])

    def flats(d):
        d.box(24, 176, 150, 330, (232, 226, 214))
        d.box(150, 176, 178, 330, (190, 184, 174))
        d.box(18, 168, 184, 177, (120, 126, 134))
        for a in range(4):
            for b in range(4):
                u, v = 34 + a * 29, 188 + b * 35
                d.box(u, v, u + 18, v + 18, (84, 112, 136))
                d.box(u - 3, v + 14, u + 21, v + 24, [(206, 108, 70), (74, 130, 146)][b % 2])

    p.draw(lambda d: d.poly([(20, 330), (184, 330), (226, 344), (60, 344)], (44, 74, 34)), 5, 0.5)
    p.draw(flats)
    p.draw(lambda d: d.poly([(250, 372), (560, 346), (610, 362), (300, 394)], (40, 70, 32)), 7, 0.55)
    p.draw(lambda d: d.house(236, 372, 150, (246, 238, 222), (186, 86, 60)))
    p.draw(lambda d: (d.box(282, 318, 306, 372, (124, 78, 52), 2), d.dot(301, 347, 2, (240, 220, 160))))
    p.draw(lambda d: [d.tree(x, y, s, (126, 158, 72), (40, 74, 40), r) for x, y, s in ((206, 366, 74), (580, 352, 84), (622, 376, 70), (12, 392, 66))])

    def tag(d):
        c, s = np.cos(0.2), np.sin(0.2)
        at = lambda u, v: (480 + u * c - v * s, 118 + u * s + v * c)  # noqa: E731
        d.wire((420, 176), at(-52, 0), -16, (70, 60, 50), 2.4)
        for grow, colour in ((4, (255, 255, 255)), (0, (250, 196, 50))):
            d.poly([at(-66 - grow * 1.3, 0), at(-34, -40 - grow), at(78 + grow, -40 - grow), at(78 + grow, 40 + grow), at(-34, 40 + grow)], colour)
        d.dot(*at(-44, 0), 7, (255, 255, 255))
        d.dot(*at(-44, 0), 4.4, (120, 96, 40))
        a = np.linspace(0.75, 5.53, 30)  # the sign of the euro
        d.line([at(30 + 23 * np.cos(t), 23 * np.sin(t)) for t in a], (52, 60, 72), 7.5)
        for v in (-6, 6):
            d.line([at(-4, v), at(30, v)], (52, 60, 72), 5.5)

    p.draw(lambda d: d.poly([(424, 92), (570, 104), (560, 186), (440, 168)], (20, 40, 60)), 8, 0.3)
    p.draw(tag)
    return p


@picture
def radioactivity():
    p = Paint(90)
    p.sky((94, 118, 148), (206, 216, 226), 230)
    p.clouds(0.7, 0, 150, (222, 228, 236), (110, 126, 148), 4)
    p.alps(232, 120, 31, (176, 188, 204), (84, 104, 134), 250)
    p.hill(p.ridge(228, ((10, 80), (4, 22))), (110, 132, 128), (50, 78, 82), 0.5)
    p.wood((-10, 650), (258, 252), 46, 100, (122, 146, 130), (34, 58, 60), 0.95)
    n = p.noise(7, 4)
    p.lay(np.clip((Y - 256 - 5 * np.sin(X / 70)) * K, 0, 1), mix((186, 204, 226), (252, 253, 255), n[..., None]))

    def probe(d):
        d.poly([(140, 384), (300, 384), (330, 392), (170, 392)], (150, 170, 200))

    p.draw(probe, 5, 0.5)

    def post(d):
        d.box(208, 196, 218, 384, (150, 158, 168))
        d.box(208, 196, 212, 384, (214, 220, 226))
        d.box(186, 108, 240, 204, (240, 242, 244), 12)  # the counter in its white cover
        d.box(220, 108, 240, 204, (196, 204, 212), 12)
        d.box(186, 150, 240, 158, (250, 200, 40))
        d.dot(213, 112, 27, (252, 253, 255), 0.5)
        d.box(170, 268, 256, 322, (232, 236, 240), 4)
        d.box(240, 268, 256, 322, (190, 198, 206), 4)
        d.box(178, 276, 232, 300, (24, 44, 54), 2)
        d.line([(182, 292), (190, 291), (197, 286), (203, 279), (209, 284), (217, 290), (229, 292)], (120, 240, 190), 2)

    p.draw(post)
    r = np.random.default_rng(5)
    p.draw(
        lambda d: [d.line([(a, b), (a - 7, b + 30)], (232, 240, 250), 1.2) for a, b in zip(r.uniform(0, 680, 150), r.uniform(-20, 380, 150), strict=True)],
        0.4,
        0.75,
    )
    p.draw(lambda d: [d.dot(a, b, s, (255, 255, 255)) for a, b, s in zip(r.uniform(0, W, 170), r.uniform(0, H, 170), r.uniform(1, 3.2, 170), strict=True)])
    return p


@picture
def public():
    """A lake with an island and its church under the mountains: at once Slovenia, though no view from any one spot."""
    p = Paint(2)
    p.sky((44, 122, 204), (206, 228, 242))
    p.clouds(0.36, 20, 130)
    p.alps(206, 128, 44, (198, 206, 214), (112, 132, 158), 140)
    p.hill(p.ridge(196, ((16, 80), (6, 25))), (104, 146, 90), (44, 84, 62), 0.5)
    p.wood((-10, 650), (222, 220), 24, 110)
    above = p.rgb.copy()
    # the castle on its rock
    p.lay(
        p.mask([(494, 224), (506, 150), (526, 112), (590, 106), (616, 128), (628, 224)], 0.6),
        mix((112, 116, 120), (214, 210, 200), p.noise(34, 0.5)[..., None]),
    )

    def castle(d):
        d.box(530, 82, 596, 112, (236, 230, 216))
        d.box(576, 82, 596, 112, (196, 188, 174))
        d.poly([(526, 84), (536, 68), (590, 68), (600, 84)], (158, 74, 56))
        d.box(518, 74, 534, 112, (228, 222, 208))
        d.poly([(515, 76), (526, 54), (537, 76)], (142, 64, 50))
        for x in (542, 554, 566):
            d.box(x, 92, x + 5, 100, (72, 86, 100))

    p.draw(castle)
    p.draw(lambda d: [d.tree(x, 224, 26, (104, 138, 70), (36, 68, 40), p.r) for x in (488, 508, 604, 628)])
    above = p.rgb.copy()
    turned = np.empty_like(above)
    line = 222 * K
    for row in range(line, H * K):  # the shore in the water
        turned[row] = np.roll(above[max(0, 2 * line - row)], int(2.2 * K * np.sin(row / K * 0.8)), 0)
    n = p.noise(14, 8, 0.6)
    lake = mix((26, 104, 128), (120, 194, 204), n[..., None])
    p.lay((Y >= 222).astype(np.float32), 0)
    p.lay((Y >= 222).astype(np.float32), np.where(np.isfinite(turned), turned, 0) * 0.42 + lake * 0.58)
    p.draw(lambda d: d.poly([(130, 300), (424, 300), (380, 352), (180, 352)], (14, 58, 64)), 8, 0.6)
    p.lay(p.mask([(130, 298), (150, 280), (400, 280), (428, 298), (396, 306), (160, 306)], 1), mix((120, 112, 92), (206, 196, 168), p.noise(50)[..., None]))
    q = np.random.default_rng(9)
    p.draw(
        lambda d: [
            d.tree(x, 290 + q.uniform(-3, 4), s, (128, 160, 74), (34, 72, 40), q)
            for x, s in ((160, 50), (186, 66), (214, 60), (350, 64), (380, 62), (406, 46), (240, 52), (330, 50))
        ]
    )

    def church(d):
        d.box(262, 236, 330, 292, (246, 242, 232))
        d.poly([(256, 238), (268, 208), (324, 208), (336, 238)], (156, 76, 58))
        d.box(240, 172, 262, 292, (250, 247, 238))
        d.box(254, 172, 262, 292, (212, 206, 194))
        d.poly([(237, 174), (251, 122), (265, 174)], (96, 74, 70))
        d.box(246, 184, 253, 198, (72, 84, 96))
        for x in (274, 292, 310):
            d.box(x, 250, x + 7, 270, (76, 92, 108), 3)

    p.draw(church)
    p.draw(lambda d: [d.tree(x, 302, s, (132, 164, 78), (36, 76, 42), q) for x, s in ((286, 34), (318, 38), (226, 40), (366, 40))])

    def boat(d):
        d.poly([(486, 340), (576, 340), (562, 356), (498, 356)], (142, 84, 48))
        d.poly([(486, 340), (576, 340), (574, 344), (488, 344)], (196, 132, 80))
        for x in (500, 562):
            d.line([(x, 340), (x, 318)], (90, 70, 56), 2)
        d.poly([(492, 320), (504, 308), (560, 308), (572, 320)], (206, 48, 40))

    p.draw(lambda d: d.poly([(490, 356), (572, 356), (560, 372), (504, 372)], (14, 58, 64)), 5, 0.6)
    p.draw(boat)
    return p


# --------------------------------------------------------------------------------------------------- the two maps
def country(path):
    """The municipalities, laid down as a board seen from the south: points of the picture."""
    shapes = []
    for f in json.loads(Path(path).read_text("utf-8"))["features"]:
        for part in f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon" else [f["geometry"]["coordinates"]]:
            shapes.append((f["properties"]["lon"], f["properties"]["lat"], np.asarray(part[0], float)))
    return shapes


def tilted(points, lean=0.32, wide=585.0, left=30.0, top=62.0, lift=0.0):
    points = np.atleast_2d(points)
    u, v = (points[:, 0] - 13.38) / (16.61 - 13.38), (46.88 - points[:, 1]) / (46.88 - 45.42)
    far = 1 - lean * (1 - v) * 0.5
    return np.column_stack([left + wide / 2 + (u - 0.5) * wide * far, top + v * 288 * (1 - lean * 0.24 * (1 - v)) - lift])


def slab(p, shapes, colour, deep, edge, lift=13):
    outline = Image.new("L", (W * K, H * K))
    pen = ImageDraw.Draw(outline)
    for *_, ring in shapes:
        pen.polygon([(x * K, y * K) for x, y in tilted(ring)], fill=255)
    foot = np.asarray(outline, np.float32) / 255
    p.lay(np.asarray(outline.filter(ImageFilter.GaussianBlur(9 * K)), np.float32) / 255 * 0.55, (6, 16, 30))
    side = foot.copy()
    for i in range(lift * K):
        side = np.maximum(side, np.roll(foot, -i, 0))
    p.lay(side, deep)
    grain = 0.94 + 0.12 * p.noise(70)
    layer = Image.new("RGB", (W * K, H * K))
    top = Image.new("L", (W * K, H * K))
    a, b = ImageDraw.Draw(layer), ImageDraw.Draw(top)
    for lon, lat, ring in shapes:
        points = [(x * K, y * K) for x, y in tilted(ring, lift=lift)]
        a.polygon(points, fill=tuple(int(v) for v in colour(lon, lat)))
        b.polygon(points, fill=255)
    for *_, ring in shapes:
        points = [(x * K, y * K) for x, y in tilted(ring, lift=lift)]
        a.line([*points, points[0]], fill=edge, width=2)
    p.lay(np.asarray(top, np.float32) / 255, np.asarray(layer, np.float32) * grain[..., None])


def pin(d, lon, lat, colour, sign, s=17.0, lift=13):
    ((x, y),) = tilted((lon, lat), lift=lift)
    d.poly([(x - s * 0.62, y - s * 1.35), (x + s * 0.62, y - s * 1.35), (x, y)], colour)
    d.dot(x, y - s * 1.9, s, (255, 255, 255))
    d.dot(x, y - s * 1.9, s * 0.86, colour)
    sign(d, x, y - s * 1.9, s * 0.52)


def fire(d, x, y, s):
    d.poly(
        [
            (x - s * 0.8, y + s * 0.3),
            (x - s * 0.5, y - s * 0.5),
            (x - s * 0.1, y - s * 0.1),
            (x + s * 0.1, y - s * 1.1),
            (x + s * 0.85, y + s * 0.2),
            (x + s * 0.4, y + s),
            (x - s * 0.4, y + s),
        ],
        (255, 255, 255),
    )


def drop(d, x, y, s):
    d.poly([(x, y - s * 1.15), (x + s * 0.72, y + s * 0.2), (x - s * 0.72, y + s * 0.2)], (255, 255, 255))
    d.dot(x, y + s * 0.3, s * 0.74, (255, 255, 255))


def bolt(d, x, y, s):
    d.poly(
        [
            (x + s * 0.3, y - s * 1.1),
            (x - s * 0.7, y + s * 0.2),
            (x - s * 0.05, y + s * 0.2),
            (x - s * 0.3, y + s * 1.1),
            (x + s * 0.7, y - s * 0.25),
            (x + s * 0.05, y - s * 0.25),
        ],
        (255, 255, 255),
    )


def heed(d, x, y, s):
    d.poly([(x - s * 0.24, y - s), (x + s * 0.24, y - s), (x + s * 0.13, y + s * 0.3), (x - s * 0.13, y + s * 0.3)], (255, 255, 255))
    d.dot(x, y + s * 0.78, s * 0.2, (255, 255, 255))


def _board(path):
    p = Paint(100)
    p.sky((14, 32, 52), (24, 58, 82), 400)
    steps = [(236, 240, 238), (255, 226, 160), (250, 178, 96), (232, 112, 62), (190, 46, 44)]
    r = np.random.default_rng(6)

    def colour(lon, lat):  # invented: a storm that went over the north-east
        much = 4.6 * np.exp(-(((lon - 15.25) / 0.62) ** 2 + ((lat - 46.33) / 0.2) ** 2)) + r.random() * 1.1
        return steps[int(np.clip(much, 0, 4))]

    slab(p, country(path), colour, (58, 82, 104), (116, 134, 150))
    marks = (
        (15.27, 46.24, (196, 32, 32), heed, 24),
        (14.95, 46.42, (30, 110, 206), drop, 19),
        (15.75, 46.42, (30, 110, 206), drop, 19),
        (14.5, 46.05, (214, 92, 20), fire, 17),
        (13.85, 45.75, (214, 92, 20), fire, 17),
        (15.1, 45.75, (122, 70, 190), bolt, 17),
        (14.1, 46.3, (122, 70, 190), bolt, 16),
    )
    p.draw(lambda d: [pin(d, a, b, c, sign, s) for a, b, c, sign, s in sorted(marks, key=lambda m: -m[1])])
    return p


def daily_situation(path):
    p = Paint(101)
    p.sky((86, 152, 214), (198, 224, 238), 400)
    p.clouds(0.4, -20, 420, (240, 247, 252), (190, 214, 232), 4)
    warm = [(82, 134, 204), (110, 178, 214), (150, 208, 178), (214, 222, 134), (250, 208, 104), (244, 160, 78)]

    def colour(lon, lat):  # invented: warm by the sea and in the east, cold in the mountains
        t = (
            2.6
            + 3.2 * np.exp(-(((lon - 13.75) / 0.42) ** 2 + ((lat - 45.62) / 0.24) ** 2))
            + 1.4 * smooth(15.2, 16.4, lon)
            - 2.6 * np.exp(-(((lon - 14.0) / 0.6) ** 2 + ((lat - 46.42) / 0.16) ** 2))
            - 1.0 * np.exp(-(((lon - 14.9) / 0.4) ** 2 + ((lat - 46.4) / 0.13) ** 2))
        )
        i = int(np.clip(t, 0, 4.99))
        return mix(warm[i], warm[i + 1], np.clip(t - i, 0, 1))

    slab(p, country(path), colour, (70, 104, 130), (244, 248, 250))

    def sun(d, x, y, s):
        for i in range(12):
            a = i * np.pi / 6
            d.line([(x + np.cos(a) * s * 1.3, y + np.sin(a) * s * 1.3), (x + np.cos(a) * s * 1.75, y + np.sin(a) * s * 1.75)], (255, 176, 20), s * 0.22)
        d.dot(x, y, s * 1.06, (255, 255, 255))
        d.dot(x, y, s, (255, 196, 36))

    def cloud(d, x, y, s, under=(206, 218, 230)):
        for c, dy, more in (((120, 142, 164), 0, 0.09), (under, 0, 0), ((255, 255, 255), -s * 0.16, -0.1)):
            for a, b, q in ((-0.95, 0.16, 0.56), (-0.25, -0.3, 0.8), (0.62, -0.02, 0.66), (1.12, 0.28, 0.44)):
                d.dot(x + a * s, y + b * s + dy, s * (q + more), c)
            d.box(x - s * 1.0, y + s * 0.1 + dy, x + s * 1.15, y + s * (0.72 + more) + dy, c, s * 0.3)

    def signs(d):
        sun(d, 150, 262, 27)
        sun(d, 536, 132, 24)
        cloud(d, 556, 150, 23)
        for k in range(4):
            x, y = 168 + k * 17, 158 + (k % 2) * 8
            d.line([(x, y), (x - 6, y + 20)], (36, 104, 206), 5)
        cloud(d, 192, 132, 32, (176, 192, 210))
        cloud(d, 362, 196, 34)

    p.draw(lambda d: [d.dot(x, y, s, (20, 40, 60), 0.4) for x, y, s in ((150, 306, 30), (192, 190, 40), (362, 238, 44), (552, 182, 34))], 6, 0.3)
    p.draw(signs)
    return p


def _situation(path):
    """The page behind the board: one place seen from near, through a glass over the map."""
    p = Paint(102)
    p.sky((22, 48, 72), (34, 78, 102), 400)
    slab(p, country(path), lambda a, b: (206, 220, 222), (58, 82, 104), (150, 168, 178))
    q = Paint(103)  # what the glass shows
    q.ground(-120, (112, 152, 66), (144, 172, 92), 0.4)
    patch = (np.floor((X + Y * 0.5) / 52) * 7 + np.floor((Y - X * 0.2) / 40) * 5).astype(int) % 5
    fields = np.array([(128, 162, 78), (164, 172, 98), (110, 148, 66), (186, 178, 116), (138, 168, 86)], np.float32)[patch]
    q.lay(np.full_like(X, 0.75), fields * (0.82 + 0.3 * q.noise(60))[..., None])
    t = np.linspace(0, 1, 50)
    c = 150 + 90 * np.sin(t * 4.2) + 330 * t
    q.water([*zip(c - 26, 420 * t - 10, strict=True), *reversed(list(zip(c + 26, 420 * t - 10, strict=True)))], (140, 200, 218), (30, 104, 140), 2)
    q.draw(
        lambda d: (
            d.line([(-10, 250), (200, 214), (420, 176), (660, 120)], (246, 244, 234), 15),
            d.line([(-10, 250), (200, 214), (420, 176), (660, 120)], (120, 126, 134), 10),
        )
    )
    r = np.random.default_rng(2)
    q.draw(
        lambda d: [
            d.house(x, y, s, roof=[(174, 84, 60), (152, 72, 54), (186, 102, 72)][r.integers(3)])
            for x, y, s in (
                (332, 136, 38),
                (398, 150, 34),
                (300, 176, 34),
                (376, 242, 42),
                (438, 226, 40),
                (452, 128, 32),
                (470, 286, 42),
                (402, 306, 44),
                (188, 268, 36),
                (246, 116, 32),
            )
        ]
    )
    q.draw(
        lambda d: [
            d.tree(x, y, s, (124, 156, 72), (40, 74, 40), r)
            for x, y, s in ((356, 304, 40), (282, 330, 44), (180, 150, 40), (226, 154, 36), (520, 200, 40), (236, 326, 36))
        ]
    )
    x, y, size = 346, 184, 148
    p.lay(np.clip(np.exp(-(((np.hypot(X - x - 8, Y - y - 14) - size) / 16) ** 2)), 0, 1) * 0.5, (4, 12, 22))
    p.draw(
        lambda d: (
            d.line([(238, 292), (136, 392)], (20, 28, 38), 34),
            d.line([(236, 290), (134, 390)], (196, 122, 60), 25),
            d.line([(232, 286), (130, 386)], (232, 164, 96), 7),
        )
    )
    inside = np.clip((size - np.hypot(X - x, Y - y)) * K, 0, 1)
    p.lay(inside, q.rgb)
    p.lay(inside * np.exp(-(((np.hypot(X - x + 50, Y - y + 66) - 62) / 26) ** 2)) * (X + Y < x + y - 60) * 0.3, (255, 255, 255))
    p.draw(lambda d: (d.ring(x, y, size + 8, (36, 48, 62), 16), d.ring(x, y, size + 5, (226, 232, 238), 7)))

    def marks(d):
        for a, b, s, colour, sign in ((392, 182, 28, (196, 32, 32), heed), (268, 238, 22, (30, 110, 206), drop)):
            d.poly([(a - s * 0.62, b - s * 1.35), (a + s * 0.62, b - s * 1.35), (a, b)], colour)
            d.dot(a, b - s * 1.9, s, (255, 255, 255))
            d.dot(a, b - s * 1.9, s * 0.86, colour)
            sign(d, a, b - s * 1.9, s * 0.52)

    p.draw(marks)
    return p


MAPS = {"_board": _board, "_situation": _situation, "daily-situation": daily_situation}


# ------------------------------------------------------------------------------------- for dashboards people make
def field_water():
    p = Paint(201)
    p.sky(*SUMMER)
    p.clouds(0.4, 10, 130)
    p.alps(200, 100, 9, (188, 198, 208), (108, 130, 154), 120)
    p.hill(p.ridge(190, ((14, 70), (5, 22))), (108, 148, 92), (48, 88, 64), 0.5)
    p.ground(222, (98, 142, 60), (138, 168, 90))
    p.wood((-10, 650), (238, 238), 38, 80)
    t = np.linspace(0, 1, 60)
    c = 350 + 130 * np.sin(t * 5 + 0.4) * (0.3 + t)
    y, half = 226 + 190 * t**1.3, 6 + 130 * t**1.5
    p.lay(
        p.mask([*zip(c - half * 1.18 - 3, y, strict=True), *reversed(list(zip(c + half * 1.18 + 3, y, strict=True)))], 1),
        mix((170, 164, 146), (232, 228, 214), p.noise(110)[..., None]),
    )
    p.water([*zip(c - half, y, strict=True), *reversed(list(zip(c + half, y, strict=True)))], (150, 224, 220), (18, 122, 140), 4)
    r = np.random.default_rng(3)
    p.draw(
        lambda d: [
            d.fir(a, b, s, (110, 142, 76), (28, 58, 38), r) for a, b, s in ((40, 330, 110), (96, 352, 128), (12, 396, 150), (596, 326, 104), (632, 372, 140))
        ]
    )
    return p


def field_air():
    p = Paint(202)
    p.sky((58, 128, 204), (222, 236, 244), 300)
    p.glow(520, 70, 130, (255, 244, 206), 0.8)
    p.clouds(0.52, 10, 330, across=4)
    for base, light, dark in ((268, (176, 196, 214), (146, 172, 198)), (302, (140, 170, 180), (104, 140, 158)), (338, (112, 148, 120), (70, 108, 92))):
        p.hill(p.ridge(base, ((16, 80), (7, 26), (2, 8))), light, dark, 0.35)
        p.lay(smooth(base - 6, base + 40, Y) * 0.35 * p.noise(5, 5), (244, 248, 250))
    p.ground(366, (112, 152, 64), (134, 166, 82), 0.5, p.ridge(366, ((5, 90),)))

    def sock(d):
        d.line([(150, 396), (150, 128)], (120, 128, 136), 6)
        d.line([(148.8, 396), (148.8, 128)], (232, 236, 240), 3)
        n = 5
        for i in range(n):
            a, b = i / n, (i + 1) / n
            h0, h1, y0, y1 = 25 - 11 * a, 25 - 11 * b, 152 + 16 * a * a, 152 + 16 * b * b
            c = (222, 60, 40) if i % 2 == 0 else (250, 248, 242)
            d.poly([(152 + 170 * a, y0 - h0), (152 + 170 * b, y1 - h1), (152 + 170 * b, y1 + h1), (152 + 170 * a, y0 + h0)], c)
            d.poly(
                [(152 + 170 * a, y0 + h0 * 0.3), (152 + 170 * b, y1 + h1 * 0.3), (152 + 170 * b, y1 + h1), (152 + 170 * a, y0 + h0)], d.shade((0, 0, 0), c, 0.8)
            )

    p.draw(sock)
    return p


def field_energy():
    p = Paint(203)
    p.sky((52, 124, 200), (238, 232, 206), 260)
    p.glow(110, 90, 130, (255, 238, 180), 0.8)
    p.disc(110, 90, 27, (255, 250, 226))
    p.clouds(0.34, 40, 200)
    land(p, 262)
    p.ground(262, (112, 152, 62), (152, 176, 94), 0.4, p.ridge(262, ((8, 110), (2, 30))))
    r = np.random.default_rng(3)

    def mill(d, x, y, s, turn):
        d.poly([(x - s * 0.022, y), (x + s * 0.022, y), (x + s * 0.012, y - s), (x - s * 0.012, y - s)], (246, 248, 250))
        d.poly([(x + s * 0.004, y), (x + s * 0.022, y), (x + s * 0.012, y - s), (x + s * 0.003, y - s)], (196, 206, 214))
        for i in range(3):
            a = turn + i * 2.0944
            c, q = np.cos(a), np.sin(a)
            d.poly(
                [
                    (x, y - s),
                    (x + c * s * 0.14 - q * s * 0.034, y - s + q * s * 0.14 + c * s * 0.034),
                    (x + c * s * 0.56, y - s + q * s * 0.56),
                    (x + c * s * 0.12 + q * s * 0.01, y - s + q * s * 0.12 - c * s * 0.01),
                ],
                (250, 252, 253) if i else (216, 224, 230),
            )
        d.dot(x, y - s, s * 0.03, (226, 232, 238))

    p.draw(lambda d: (mill(d, 560, 284, 130, 0.4), mill(d, 300, 292, 170, 1.0), mill(d, 440, 330, 262, 0.25)))
    p.wood((-10, 650), (300, 294), 20, 40)

    def panels(d):
        for low, high in ((338, 318), (366, 338), (404, 366)):
            s = (low - 280) / 124
            for i in range(9):
                a, b = -60 * s + i * 52 * s, -60 * s + (i + 0.94) * 52 * s
                lean = 22 * s
                d.poly([(a, low), (b, low), (b + lean, high), (a + lean, high)], (206, 214, 222))
                for g in range(3):
                    for k in range(2):
                        f0, f1, h0, h1 = g / 3 + 0.02, (g + 1) / 3 - 0.02, k / 2 + 0.03, (k + 1) / 2 - 0.03
                        d.poly(
                            [(a + (b - a) * f + lean * h, low + (high - low) * h) for f, h in ((f0, h0), (f1, h0), (f1, h1), (f0, h1))],
                            d.shade((22, 44, 92), (66, 104, 164), 0.25 + 0.4 * k + 0.2 * r.random()),
                        )

    p.draw(panels)
    return p


def field_traffic():
    p = Paint(204)
    p.sky((54, 124, 198), (232, 230, 214), 230)
    p.clouds(0.4, 10, 150)
    land(p, 214)
    p.ground(214, (106, 146, 60), (148, 172, 92))
    p.wood((-10, 650), (226, 224), 30, 80)
    road = [(306, 214), (334, 214), (620, 400), (20, 400)]
    p.lay(p.mask([(300, 214), (340, 214), (668, 400), (-28, 400)], 0.6), (196, 188, 164))
    p.lay(p.mask(road, 0.5), np.asarray((92, 98, 108), np.float32) * (0.88 + 0.22 * p.noise(120, 2))[..., None])

    def lines(d):
        for i in range(9):
            a, b = (i / 9) ** 2.1, ((i + 0.5) / 9) ** 2.1
            for f in (0.5,):
                y0, y1 = 216 + 184 * a, 216 + 184 * b
                w0, w1 = 0.4 + 6 * a, 0.4 + 6 * b
                d.poly([(320 - w0, y0), (320 + w0, y0), (320 + w1, y1), (320 - w1, y1)], (246, 246, 240))
        for z in (-1, 1):
            d.poly([(320 + z * 13, 214), (320 + z * 13.6, 214), (320 + z * 282, 400), (320 + z * 268, 400)], (246, 246, 240))
            for i in range(10):
                t = (i / 10) ** 1.9
                x, y, s = 320 + z * (22 + 336 * t), 214 + 186 * t, 3 + 30 * t
                d.box(x - s * 0.1, y - s, x + s * 0.1, y, (214, 220, 224))
            d.line([(320 + z * 20, 212), (320 + z * 380, 380)], (206, 212, 218), 5)

    p.draw(lines)

    def car(d, x, y, s, c, front):
        d.dot(x, y + s * 0.02, s * 0.62, (26, 30, 38), 0.12)
        d.box(x - s * 0.5, y - s * 0.42, x + s * 0.5, y - s * 0.06, c, s * 0.1)
        d.poly(
            [(x - s * 0.42, y - s * 0.4), (x - s * 0.3, y - s * 0.74), (x + s * 0.3, y - s * 0.74), (x + s * 0.42, y - s * 0.4)], d.shade((0, 0, 0), c, 0.85)
        )
        d.poly([(x - s * 0.35, y - s * 0.42), (x - s * 0.26, y - s * 0.68), (x + s * 0.26, y - s * 0.68), (x + s * 0.35, y - s * 0.42)], (70, 96, 120))
        for z in (-1, 1):
            d.box(x + z * s * 0.38 - s * 0.09, y - s * 0.32, x + z * s * 0.38 + s * 0.09, y - s * 0.2, (255, 248, 214) if front else (214, 34, 28), s * 0.03)
            d.box(x + z * s * 0.38 - s * 0.08, y - s * 0.1, x + z * s * 0.38 + s * 0.08, y + s * 0.04, (24, 26, 32), s * 0.02)
        d.box(x - s * 0.13, y - s * 0.2, x + s * 0.13, y - s * 0.12, (240, 242, 244))

    p.draw(
        lambda d: (
            car(d, 339, 242, 21, (240, 240, 238), False),
            car(d, 292, 252, 27, (204, 160, 40), True),
            car(d, 372, 274, 44, (40, 98, 176), False),
            car(d, 234, 304, 74, (196, 44, 38), True),
            car(d, 452, 362, 122, (236, 238, 240), False),
        )
    )
    return p


def field_people():
    p = Paint(205)
    p.sky((64, 136, 208), (240, 232, 214), 220)
    p.clouds(0.4, 0, 130)
    p.hill(p.ridge(150, ((16, 90), (6, 26))), (140, 170, 146), (92, 128, 122), 0.4)
    r = np.random.default_rng(14)
    tones = [(240, 206, 146), (232, 176, 140), (214, 222, 206), (246, 232, 204), (206, 214, 228), (238, 196, 174)]

    def street(d):
        x = -14.0
        i = 0
        while x < W:
            w, h = r.uniform(76, 104), r.uniform(150, 196)
            c, top = tones[i % 6], 326 - h
            d.box(x, top, x + w, 330, c)
            d.box(x + w - 5, top, x + w, 330, d.shade((0, 0, 0), c, 0.86))
            d.poly([(x - 4, top + 2), (x + 10, top - 34), (x + w - 10, top - 34), (x + w + 4, top + 2)], (168, 82, 60) if i % 2 else (148, 70, 54))
            d.box(x - 3, top, x + w + 3, top + 5, d.shade((0, 0, 0), c, 0.93))
            n = 3
            for a in range(n):
                for b in range(int((h - 66) // 40)):
                    u, v = x + 11 + a * (w - 22) / n + 2, top + 16 + b * 40
                    d.box(u - 2, v - 2, u + 17, v + 26, (250, 248, 240))
                    d.box(u, v, u + 15, v + 24, (78, 100, 120))
                    d.box(u + 6.7, v, u + 8.3, v + 24, (250, 248, 240))
            d.box(x + 9, 286, x + w - 11, 328, (70, 84, 98), 2)
            d.poly([(x + 5, 286), (x + w - 7, 286), (x + w - 2, 298), (x, 298)], [(46, 122, 132), (196, 66, 52), (228, 168, 52)][i % 3])
            x, i = x + w, i + 1

    p.draw(street)
    p.lay(
        smooth(326, 328, Y) * np.ones_like(X),
        mix((206, 198, 184), (170, 160, 146), p.noise(30, 3)[..., None]) * (1 - 0.1 * ((Y % 15) < 1) - 0.1 * (((X + (Y // 15 % 2) * 20) % 40) < 1))[..., None],
    )
    coats = [(196, 52, 46), (36, 92, 160), (236, 180, 60), (60, 130, 96), (88, 64, 130), (230, 232, 236), (40, 52, 66), (220, 120, 70)]
    skins = [(240, 204, 176), (214, 168, 134), (150, 104, 78)]

    def person(d, x, y, s, k):
        coat, skin = coats[k % 8], skins[(k * 5) % 3]
        d.dot(x + s * 0.16, y, s * 0.24, (110, 102, 92), 0.18)
        for z in (-1, 1):
            d.line([(x + z * s * 0.05, y - s * 0.46), (x + z * s * 0.11, y - s * 0.01)], (44, 54, 72), s * 0.085)
        d.box(x - s * 0.15, y - s * 0.84, x + s * 0.15, y - s * 0.4, coat, s * 0.08)
        for z in (-1, 1):
            d.line([(x + z * s * 0.15, y - s * 0.78), (x + z * s * 0.2, y - s * 0.46)], d.shade((0, 0, 0), coat, 0.85), s * 0.075)
        d.dot(x, y - s * 0.94, s * 0.095, skin)
        d.dot(x, y - s * 0.975, s * 0.098, [(64, 44, 34), (34, 30, 30), (170, 124, 70)][k % 3], 0.72)

    def crowd(d):
        spots = sorted(((r.uniform(10, 630), 338 + 54 * r.random()) for _ in range(20)), key=lambda q: q[1])
        for k, (x, y) in enumerate(spots):
            person(d, x, y, 44 + (y - 338) * 0.8, k)

    p.draw(crowd)
    return p


def field_system():
    """Points of measurement joined over the country at dusk."""
    p = Paint(206)
    p.sky((16, 34, 66), (92, 132, 164), 230)
    p.hill(p.ridge(190, ((24, 95), (9, 27))), (70, 104, 132), (42, 72, 104), 0.3)
    p.hill(p.ridge(236, ((18, 80), (7, 22))), (46, 82, 100), (24, 52, 76), 0.4)
    p.ground(286, (14, 34, 48), (30, 60, 78), 0.4, p.ridge(286, ((10, 110), (4, 30))))
    points = [
        (70, 214, 1),
        (176, 150, 1.25),
        (262, 262, 1.1),
        (344, 118, 1.5),
        (430, 226, 1.2),
        (540, 148, 1.2),
        (590, 268, 1.1),
        (140, 318, 1.4),
        (392, 330, 1.6),
        (520, 350, 1.2),
        (30, 366, 1),
    ]
    joins = [(0, 1), (1, 3), (1, 2), (2, 3), (3, 4), (4, 5), (3, 5), (5, 6), (4, 6), (2, 7), (2, 8), (4, 8), (8, 9), (6, 9), (7, 8), (0, 7), (7, 10)]
    c = (110, 236, 214)

    def net(d):
        for a, b in joins:
            d.line([points[a][:2], points[b][:2]], c, 2.2)

    p.draw(net, 4, 0.7)
    p.draw(net, 0, 0.8)
    for x, y, s in points:
        p.glow(x, y, 34 * s, c, 0.75)
    p.draw(lambda d: [(d.dot(x, y, 11 * s, (255, 255, 255)), d.dot(x, y, 7.6 * s, (10, 128, 122))) for x, y, s in points])
    return p


def field_safety():
    """Clouds that part over a village, and a sign to take heed."""
    p = Paint(207)
    p.sky((48, 66, 98), (240, 196, 140), 260)
    p.clouds(0.66, -10, 220, (206, 198, 206), (58, 68, 92), 4)
    p.hill(p.ridge(230, ((18, 85), (7, 25))), (104, 116, 124), (56, 74, 94), 0.4)
    p.ground(268, (76, 104, 58), (126, 140, 86), 0.5, p.ridge(270, ((8, 100), (3, 28))))
    p.wood((-10, 650), (290, 286), 34, 50, (110, 128, 74), (28, 48, 40))
    p.draw(lambda d: [d.house(x, y, s, (226, 212, 190), lit=True) for x, y, s in ((60, 330, 40), (136, 318, 34), (510, 322, 36), (570, 340, 44))])
    p.wood((-10, 650), (396, 398), 40, 16, (96, 116, 66), (24, 42, 34))
    a, b, s = 318, 224, 128
    corners = [(a, b - s), (a + s * 1.08, b + s * 0.86), (a - s * 1.08, b + s * 0.86)]
    p.draw(lambda d: d.poly([(x + 6, y + 10) for x, y in corners], (8, 16, 28)), 9, 0.55)

    def sign(d):
        d.box(a - 6, b + 100, a + 6, 410, (150, 158, 166))
        for grow, c in ((1.0, (250, 250, 246)), (0.93, (206, 40, 34)), (0.68, (255, 212, 70))):
            points = [(a + (x - a) * grow, b + 30 + (y - b - 30) * grow) for x, y in corners]
            d.poly(points, c)
            d.line([*points, points[0], points[1]], c, 12 * grow)
        d.poly([(a - 11, b - 42), (a + 11, b - 42), (a + 6, b + 40), (a - 6, b + 40)], (30, 36, 44))
        d.dot(a, b + 62, 10, (30, 36, 44))

    p.draw(sign)
    return p


for f in (field_water, field_air, field_energy, field_traffic, field_people, field_system, field_safety):
    picture(f)

if __name__ == "__main__":
    folder = Path(sys.argv[1])
    chosen = sys.argv[3:]
    if len(sys.argv) > 2:
        PICTURES.update({name: (lambda f=f: f(sys.argv[2])) for name, f in MAPS.items()})
    for name, f in PICTURES.items():
        if not chosen or name in chosen:
            p = f()
            p.vignette()
            path = folder / f"{name}.webp"
            p.image().save(path, quality=82, method=6)
            print(path.name, path.stat().st_size // 1024, "kB")
