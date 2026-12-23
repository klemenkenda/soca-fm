"""The landscape of the dashboard on natural radiation, painted from one photograph (D-155).

    uv run --no-project --python 3.12 --with pillow --with numpy --with scipy \
        python scripts/build_radiation_scene.py <photograph> <folder>

The photograph is "Rateče - field.jpg" by Tiia Monto, Wikimedia Commons, CC BY-SA 3.0:
https://commons.wikimedia.org/wiki/File:Rate%C4%8De_-_field.jpg . It is not kept in the repository, only what is made here,
which is under the same licence:

``summer.webp``  the place as an illustration: patches of colour as of a brush, few tones, an outline; no sky
``winter.webp``  the same under snow, over the first one

The sky is left out (transparent), so that the page can put the weather and the hour there.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, median_filter
from scipy.signal import fftconvolve

W = 1600  # points of the pictures; the places below are points of the photograph when it is 1500 wide
K = W / 1500


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def painted(rgb, radius, sharp=9):
    """Kuwahara's filter with eight soft sectors: each point is mixed from what lies around it, the most even sides first.

    Even places become strokes of one colour, edges stay sharp."""
    grey = rgb @ [0.299, 0.587, 0.114]
    dy, dx = np.mgrid[-radius : radius + 1, -radius : radius + 1]
    far = np.exp(-(dx**2 + dy**2) / (2 * (radius / 2) ** 2)) * (dx**2 + dy**2 <= radius**2)
    pad = lambda a: np.pad(a, radius, mode="reflect")  # noqa: E731
    channels = [pad(rgb[..., c]) for c in range(3)] + [pad(grey), pad(grey**2)]
    total, out = 0.0, np.zeros_like(rgb)
    for k in range(8):
        turn = np.arctan2(dy, dx) - k * np.pi / 4
        kernel = far * np.clip(np.cos(turn), 0, None) ** 6
        kernel[radius, radius] = far[radius, radius] / 8
        kernel /= kernel.sum()
        m = [fftconvolve(c, kernel, "valid") for c in channels]
        weight = 1 / (1e-4 + np.sqrt(np.clip(m[4] - m[3] ** 2, 0, None))) ** sharp
        total = total + weight
        out += weight[..., None] * np.stack(m[:3], -1)
    return out / total[..., None]


def ridge(rgb):
    """For every column the first point below the sky: the sky has no edges, whatever stands before it has one."""
    down = np.abs(rgb[8:] - rgb[:-8]).sum(-1)
    down[: round(110 * K)] = 0
    line = np.argmax(down > 0.13, 0) + 5
    usual = median_filter(line, 181, mode="nearest")
    line = np.where(line < usual - 14, usual, line)  # a wisp of cloud, not a summit
    line[-12:] = line[-13]
    return median_filter(line, 5, mode="nearest")


def main(source: Path, folder: Path) -> None:
    photo = Image.open(source).convert("RGB")
    photo = photo.resize((W, round(photo.height * W / photo.width)), Image.LANCZOS)
    rgb = np.asarray(photo, float) / 255
    h, w = rgb.shape[:2]
    y, x = np.mgrid[0:h, 0:w] / K
    top = ridge(rgb)
    land = np.clip(y * K - top[None, :] + 1, 0, 1)
    # the colours of the land go on above its edge, so that no blue of the sky is mixed into it
    rows = np.maximum(np.arange(h)[:, None], top[None, :] + 3)
    rgb = np.take_along_axis(rgb, np.minimum(rows, h - 1)[..., None], 0)
    g, r = rgb[..., 1], rgb[..., 0]

    # fewer, stronger colours: large strokes first, then small ones over them where there is detail
    art = painted(painted(rgb, 10), 8)
    fine = painted(rgb, 5)
    near = smooth(480, 760, y)[..., None]
    art = fine * (0.55 - 0.45 * near) + art * (0.45 + 0.45 * near)
    light = art.max(-1, keepdims=True)
    tones = 9
    step = (np.floor(light * tones) + smooth(0.35, 0.65, light * tones % 1)) / tones  # tones with soft edges
    art = art * np.clip(step / np.maximum(light, 1e-3), 0, 1.6)
    mean = art.mean(-1, keepdims=True)
    art = np.clip(mean + (art - mean) * 0.92, 0, 1) ** 0.88
    art = art * [0.86, 0.88, 0.9] + [0.075, 0.085, 0.095]  # as on paper: no black, and a little air before everything

    grey = fine @ [0.299, 0.587, 0.114]
    ink = gaussian_filter(grey, 1.1) - gaussian_filter(grey, 2.6)
    ink = smooth(0.012, 0.05, -ink) * (1 - 0.75 * near[..., 0])
    art *= 1 - 0.5 * ink[..., None]

    # winter: the ground and the roofs white, some snow on the trees, the mountains whiter
    grey = art @ [0.299, 0.587, 0.114]
    valley = smooth(-6, 6, y - np.interp(x, [0, 130, 260, 480, 700, 900, 1500], [476, 466, 470, 480, 498, 503, 492]))
    shed = (x > 252) & (x < 490) & (y > 500) & (y < 556)
    roof = shed & (y < 519)
    ground = valley * np.where(shed & ~roof & (g < r * 1.12), 0.0, 1.0)
    ground = np.maximum(gaussian_filter(ground, 0.8), gaussian_filter(roof.astype(float), 0.8))
    relief = grey - gaussian_filter(grey, 30)
    white = np.clip(np.array([0.93, 0.96, 0.995]) + relief[..., None] * [0.5, 0.42, 0.3], 0, 1)
    cold = grey[..., None] * [0.86, 0.95, 1.06] * 0.95 + 0.04
    lit = smooth(0.2, 0.62, grey)[..., None]
    trees = cold * (1 - 0.62 * lit) + np.array([0.94, 0.97, 1.0]) * 0.62 * lit
    winter = trees * (1 - ground[..., None]) + white * ground[..., None]

    folder.mkdir(parents=True, exist_ok=True)
    for name, picture in (("summer", art), ("winter", winter)):
        rgba = np.dstack([np.clip(picture, 0, 1), land])
        out = Image.fromarray((rgba * 255).round().astype("uint8"), "RGBA")
        out.save(folder / f"{name}.webp", quality=80, method=6, alpha_quality=90)
        print(name, out.size, (folder / f"{name}.webp").stat().st_size // 1000, "kB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
