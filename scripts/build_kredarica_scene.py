"""The scene of the snow at Kredarica, made from one photograph of the hut (D-149).

    uv run --no-project --python 3.12 --with pillow --with numpy --with scipy \
        python scripts/build_kredarica_scene.py <photograph> <folder>

The photograph is "Kredarica 2.jpg" by Bojan Marušič, 11 July 2015, Wikimedia Commons, CC0:
https://commons.wikimedia.org/wiki/File:Kredarica_2.jpg . It is not kept in the repository, only what is made here:

``summer.webp``  the photograph, cut and made smaller, without the people, their tables and a company's sign
``sky.webp``     a paler sky for the winter, over it
``clouds.webp``  clouds before the sky, behind the mountain and the hut
``peak.webp``    the mountain all white, with its relief
``hold.webp``    the depth at the hut from which each point of the mountain is white: 765 cm times the square
``roof.webp``    the snow on the roof alone, over the others
``cover.webp``   for every point the depth of the snow, in steps of ``STEP`` cm, that covers it (red; 255: never), and
                 whether it stands before a wall, which shades it (blue)
``light.webp``   the light on the surface of the snow

All places below are points of the photograph when it is 800 wide. One metre at the front of the hut is ``METRE`` of them:
from the height of the storeys (2.5 m each), which gives 12.5 m from the terrace to the ridge. The gable, 15.5 m wide on
OpenStreetMap, gives the same with the slope of the roof. It is an estimate. The snow is laid on level ground: the terrace
and the slope before it sink in it, while in truth the wind heaps it up unevenly.
"""

# ruff: noqa: RUF001
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates

W, H = 800, 416  # of the cut, from the top left corner of the photograph
K = 2  # points of the pictures for one of these
METRE = 21.3
STEP = 3
DEEPEST = 750
rng = np.random.default_rng(3)


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def noise(across, down=None):
    n = gaussian_filter(rng.standard_normal((H * K, W * K)), ((down or across) * K, across * K))
    return (n - n.mean()) / n.std()


def area(points, soft=0.5):
    m = Image.new("L", (W * K, H * K))
    ImageDraw.Draw(m).polygon([(x * K, y * K) for x, y in points], fill=255)
    return gaussian_filter(np.asarray(m) / 255.0, soft * K)


def along(points):
    """The height of a line through these points, for every column."""
    return np.interp(np.arange(W * K) / K, *zip(*points, strict=True)) * K


HUT = [(205, 322), (205, 232), (258, 162), (353, 47), (394, 62), (394, 38), (426, 45), (426, 76), (690, 298),
       (690, 352), (520, 360), (425, 357), (350, 314)]  # fmt: skip
ROOFS = [[(353, 47), (362, 50), (690, 300), (540, 276), (484, 128), (430, 150), (415, 130)],
         [(425, 148), (470, 160), (690, 300), (540, 278)]]  # fmt: skip
CHIMNEYS = [[(392, 36), (428, 42), (426, 82), (394, 72)], [(456, 115), (489, 125), (485, 178), (457, 162)]]
RIDGE = [(352, 38), (394, 54), (430, 66), (700, 290), (686, 303), (425, 86), (352, 58)]
FOOT = [(0, 345), (60, 338), (130, 326), (200, 318), (350, 313), (380, 335), (425, 353), (545, 358), (690, 350),
        (706, 354), (742, 360), (766, 377), (800, 382)]  # fmt: skip
# what stands before the hut: the area, its upper edge and its foot
WALLS = [
    ([(0, 396), (130, 376), (300, 364), (520, 361), (520, 390), (300, 394), (130, 410), (0, 434)],
     [(0, 397), (130, 377), (300, 365), (520, 362)], [(0, 434), (130, 410), (300, 394), (520, 390)]),
    ([(112, 330), (130, 325), (350, 314), (352, 326), (112, 341)], [(112, 330), (350, 314)], [(112, 341), (352, 326)]),
    ([(560, 351), (708, 356), (708, 402), (650, 412), (620, 428), (598, 428), (570, 372)], [(560, 351), (708, 356)],
     [(560, 428), (620, 428), (708, 402)]),
]  # fmt: skip


def without_people(photo):
    """The terrace as it is when nobody sits there: the wall of the floor above, and rock, put over the people."""
    P = photo.copy()
    yy, xx = np.mgrid[0 : H * K, 0 : W * K].astype(float)

    def put(points, dx, dy, soft=1.2, lean=0.0):
        """Over this area, what is ``dx`` to the left and ``dy`` above it; ``lean`` more of ``dy`` for a point across."""
        nonlocal P
        m = area(points, soft)[..., None]
        at = [yy - (dy + lean * (xx / K - 214)) * K, xx - dx * K]
        P = P * (1 - m) + np.stack([map_coordinates(P[..., c], at, order=1, mode="nearest") for c in range(3)], -1) * m

    put([(112, 286), (216, 286), (216, 317), (165, 323), (112, 328)], 0, 44)
    # what the floor above has at the same height: shingles, shutters and windows, but not its dish
    put([(214, 280), (252, 275), (298, 268), (308, 262), (350, 258), (351, 312), (300, 316), (214, 321)], 0, 70, 0.8, -0.02)
    put([(286, 303), (352, 299), (352, 312), (300, 317), (286, 318)], 0, 38, 0.8)
    put([(260, 282), (278, 282), (278, 304), (260, 304)], -17, 0, 0.8)
    put([(624, 314), (643, 314), (643, 346), (624, 348)], 26, -1)
    put([(609, 326), (624, 326), (624, 346), (609, 346)], 40, 0)
    m = area([(405, 175), (423, 175), (423, 194), (405, 194)], 0.8)[..., None]
    P = P * (1 - m) + np.roll(photo, (17 * K, -6 * K), (0, 1)) * m
    return P


def surface(xx, yy):
    """The light on a snow field seen from 12 m above it, as the ground before the hut is seen: drifts, ripples of the
    wind and grain, lit from the left like the hut."""
    cell = 0.03  # m
    across, away = 1900, 1500

    def field(a, b, height):
        n = gaussian_filter(rng.standard_normal((away, across)), (a / cell, b / cell))
        return n / n.std() * height

    h = field(1.6, 2.6, 0.11) + field(0.5, 0.8, 0.028) + field(0.06, 0.24, 0.0034) + field(0.03, 0.03, 0.0014)
    right, back = np.gradient(h, cell, axis=1), np.gradient(h, cell, axis=0)
    lit = np.clip(0.875 + 0.10 * np.tanh(6 * (0.9 * right - 0.45 * back)) * 0.8, 0, 1)
    per_metre = METRE / (318 - 60) * (np.maximum(yy, 90) - 60)
    u, d = (xx - W / 2) / per_metre, 600 / per_metre
    at = [(d - 18) / cell, u / cell + across / 2]
    near = map_coordinates(lit, at, order=1, mode="wrap")
    far = smooth(24, 70, d)  # what is far runs together
    even = map_coordinates(gaussian_filter(lit, 9), at, order=1, mode="wrap")
    return near * (1 - far) + (0.88 + 0.25 * (even - 0.875)) * far


def main(source, folder):
    photo = Image.open(source).convert("RGB")
    size = photo.width / 800
    photo = photo.crop((0, 0, round(W * size), round(H * size))).resize((W * K, H * K), Image.Resampling.LANCZOS)
    A = without_people(np.asarray(photo).astype(float) / 255)
    yy, xx = np.mgrid[0 : H * K, 0 : W * K].astype(float) / K
    hut = area(HUT)
    blue = smooth(0.12, 0.30, A[..., 2] - A[..., 0])
    stacks = np.clip(sum(area(c) for c in CHIMNEYS), 0, 1)
    sky = np.where((yy < 300) | (xx > 693), blue, 0) * (1 - hut)
    sky = np.maximum(sky, smooth(0.42, 0.6, A[..., 2] - A[..., 0]) * np.maximum(area(CHIMNEYS[0]) * (yy < 75), area(RIDGE)))
    foot = gaussian_filter1d(along(FOOT), 4 * K)
    lum = A.mean(-1)
    wide, rough = noise(60, 9), noise(3, 2.5)

    # winter: a paler sky
    pale = np.stack([0.70 + 0.16 * yy / 300, 0.81 + 0.10 * yy / 300, 0.92 + 0.04 * yy / 300], -1)
    winter_sky = np.concatenate([pale, (0.82 * sky)[..., None]], -1)

    # clouds: heaps of noise, flatter towards the horizon, lit from above
    billows = sum(noise(r * 2.2, r) * w for r, w in ((34, 1.0), (15, 0.55), (6, 0.28), (2.5, 0.13)))
    thick = smooth(-0.9, 1.5, billows)
    under = smooth(-0.5, 0.9, np.roll(billows, 5 * K, 0) - billows)
    grey = 0.93 - 0.17 * thick + 0.07 * under
    clouds = np.concatenate([np.stack([grey * 0.97, grey * 0.985, grey], -1), (thick * sky)[..., None]], -1)

    # The mountain, all white, and the depth at the hut from which each point is. A single picture does not tell how
    # steep the rock is; what is lit from above, lies over a dark edge or by an old patch of snow is taken as flat.
    rock = np.clip(1 - hut - sky, 0, 1) * (yy * K < foot + 2 * K)
    fine, middle, broad = (gaussian_filter(lum, r * K) for r in (0.8, 3, 14))
    edge = gaussian_filter(np.roll(lum, 2 * K, 0) - np.roll(lum, -2 * K, 0), 1.2 * K)
    patches = gaussian_filter(smooth(0.72, 0.85, middle), 9 * K)
    flat = 3.6 * (fine - middle) + 1.5 * (middle - broad) + 0.8 * (broad - broad[rock > 0.5].mean()) + 0.5 * edge
    flat = flat / flat[rock > 0.5].std() + 5 * patches + 0.40 * noise(7, 9) + 0.30 * noise(1.3, 1)
    order = np.sort(flat[rock > 0.5])[::-1]
    share_white = np.searchsorted(-order, -flat) / order.size
    from_depth = np.interp(share_white, [0, 0.16, 0.36, 0.60, 0.84, 0.95, 1], [2, 14, 42, 100, 230, 520, 1100])
    relief = 0.45 * smooth(0.14, 0.60, middle) + 0.55 * smooth(0.12, 0.72, fine)
    shade, lit = np.array([0.47, 0.57, 0.75]), np.array([0.965, 0.975, 0.99])
    white_rock = shade + (lit - shade) * (0.18 + 0.82 * relief)[..., None]
    white_rock = np.where((rock > 0.02)[..., None], white_rock, 0.85)
    hold = np.where(rock > 0.2, np.sqrt(np.clip(from_depth, 0, 765) / 765), 1)

    roof = np.clip(sum(area(r) for r in ROOFS), 0, 1)
    roof *= 1 - stacks
    thick = roof * np.clip(0.92 + 0.08 * noise(12, 3) - 0.55 * smooth(0, 0.14, 0.32 - lum), 0, 0.97)
    white = np.stack([0.875 + 0 * yy, 0.915 + 0 * yy, 0.975 + 0 * yy], -1) * (0.95 + 0.03 * wide + 0.10 * (lum - 0.55))[..., None]
    on_roof = np.concatenate([np.clip(white, 0, 1), thick[..., None]], -1)

    # the depth that covers each point: first the ground with its stones and walls, at last all is one even surface
    stones = np.clip(gaussian_filter(np.abs(lum - gaussian_filter(lum, 5 * K)), 1.2 * K) * 9, 0, 1.6)
    stand = np.clip(4 + 3 * noise(4, 1.5) + 11 * stones, 1, 45)
    rags, drift = noise(3, 1.5), noise(26, 40)
    # beside the cellar's door the snow slopes down from the terrace
    slope = np.maximum(smooth(612, 588, xx), smooth(642, 700, xx))
    for points, top, base in WALLS:
        up = (along(base) - yy * K) / (METRE * K) * 100
        under = (yy * K - along(top)) / (METRE * K) * 100
        # snow drifts up against a wall, hangs over its edge and sticks between the stones
        up = np.minimum(up * (0.40 + 0.34 * smooth(25, 110, up)) - 9 - 7 * drift + 5 * rags, 14 + 2.3 * np.clip(under, 0, None) + 6 * rags)
        up = up * (1 - np.maximum(0.6 * smooth(465, 522, xx) * (xx < 540), 0.9 * slope * (xx > 540)))
        stand = np.where(area(points, 0.2) > 0.5, np.maximum(up, 3), stand)
    even = gaussian_filter1d(foot, 55 * K, mode="nearest")
    # one line at the pole and at the hut's near corner, so that the depth is right where it is read
    wave = gaussian_filter1d(noise(30, 30)[100], 6 * K)
    # small drifts where the snow meets the walls
    small = np.abs(gaussian_filter1d(rng.standard_normal(W * K), 5 * K)) * np.sqrt(5 * K) * 1.9
    from_pole = np.abs(np.arange(W * K) / K - 172)
    wave = wave * smooth(0, 60, from_pole)
    drifted = small * 0.07 * METRE * K * smooth(0, 30, from_pole)
    cover = np.full(yy.shape, 9999.0)
    at_pole = np.interp(172, *zip(*FOOT, strict=True)) * K
    even = even + (at_pole - even[172 * K]) * np.exp(-(((np.arange(W * K) / K - 172) / 90) ** 2))
    for d in range(DEEPEST, 0, -1):
        share = smooth(40, 330, d)
        line = foot * (1 - share) + even * share - d / 100 * METRE * K
        line = line + wave * min(6, d * 0.03) * K * 0.5 - drifted * min(1, d / 60)
        above = yy * K >= line
        ground = yy * K >= foot
        hit = np.where(ground, (stand <= d) | (d > 150) & above, above)
        hit |= above & (d > 100) & (yy * K >= np.minimum(line, foot))
        cover = np.where(hit, d, cover)
    cover = np.where(cover < 9999, cover, 255 * STEP)
    light = surface(xx, yy)
    wall = gaussian_filter1d((hut.max(0) > 0.5).astype(float), 8 * K) * (yy * K < foot)

    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    as_image = lambda a: Image.fromarray((np.clip(a, 0, 1) * 255).round().astype("uint8"))  # noqa: E731
    as_image(A).save(out / "summer.webp", quality=74, method=6)
    as_image(winter_sky).resize((W, H), Image.Resampling.LANCZOS).save(out / "sky.webp", quality=70, method=6)
    as_image(clouds).resize((W, H), Image.Resampling.LANCZOS).save(out / "clouds.webp", quality=60, alpha_quality=80, method=6)
    medium = (W * 3 // 2, H * 3 // 2)
    as_image(white_rock).resize(medium, Image.Resampling.LANCZOS).save(out / "peak.webp", quality=72, method=6)
    as_image(hold).resize(medium, Image.Resampling.LANCZOS).save(out / "hold.webp", quality=60, method=6)
    as_image(on_roof).save(out / "roof.webp", quality=60, alpha_quality=70, method=6)
    small = (W * K // 2, H * K // 2)
    r = Image.fromarray(np.clip(cover / STEP, 0, 255).round().astype("uint8")).resize(small, Image.Resampling.BILINEAR)
    b = as_image(np.round(wall * 8) / 8).resize(small, Image.Resampling.BILINEAR)
    Image.merge("RGB", (r, Image.new("L", small), b)).save(out / "cover.webp", lossless=True, method=6)
    as_image(light).resize(medium, Image.Resampling.LANCZOS).save(out / "light.webp", quality=68, method=6)
    for f in ("summer.webp", "sky.webp", "clouds.webp", "peak.webp", "hold.webp", "roof.webp", "cover.webp", "light.webp"):
        print(f, (out / f).stat().st_size // 1024, "kB")


if __name__ == "__main__":
    main(*sys.argv[1:3])
