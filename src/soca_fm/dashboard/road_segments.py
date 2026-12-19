"""Shapes of the NAP floating-car-data road segments, as one small file for the maps.

The FCD feed gives a travel time per numbered segment; the numbers are explained by a separate
table of 781,000 segments (3 GB of XML, published in 2023), reduced here to what a map needs.

  python -m soca_fm.dashboard.road_segments <fcd.datexii33.locations(.gz)> [--out FILE]

Output (.npz): id, start (offsets into xy, one more than ids), xy (lat, lon as float32),
length_m, frc (functional road class 0 = motorway ... 7 = minor, 9 = unknown).
"""
from __future__ import annotations

import argparse
import gzip
import re
from pathlib import Path

import numpy as np

from ..ingest.common import DATA_DIR

OUT = DATA_DIR / "dashboard" / "heatmaps" / "road_segments.npz"
_ID = re.compile(rb'<predefinedLocationReference [^>]*?id="(\d+)"')
_FRC = re.compile(rb"<openlrFunctionalRoadClass>frc(\d)")
_POS = re.compile(rb"<posList>([^<]+)</posList>")


def records(path: Path):
    """The XML of each segment, without holding the file in memory."""
    f = open(path, "rb")
    while True:                       # the B2B service sends gzip, our sample was compressed once more
        head = f.read(2); f.seek(0)
        if head != b"\x1f\x8b":
            break
        f = gzip.open(f)
    end, buf = b"</predefinedLocationReference>", b""
    while chunk := f.read(1 << 24):
        *done, buf = (buf + chunk).split(end)
        yield from done


def build(src: Path, out: Path) -> int:
    ids, frc, start, xy, length = [], [], [0], [], []
    for r in records(src):
        i, p, c = _ID.search(r), _POS.search(r), _FRC.search(r)
        if not (i and p):
            continue
        a = np.array(p[1].split(), dtype="float64").reshape(-1, 2)
        d = np.diff(a, axis=0) * [111195, 111195 * np.cos(np.radians(a[0, 0]))]
        ids.append(int(i[1])); frc.append(int(c[1]) if c else 9)
        length.append(np.hypot(d[:, 0], d[:, 1]).sum()); xy.append(a.astype("float32")); start.append(start[-1] + len(a))
    o = np.argsort(ids)               # sorted ids: looked up with searchsorted
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.npz")
    np.savez_compressed(tmp, id=np.array(ids, "int32")[o], start=np.concatenate([[0], np.cumsum([len(xy[k]) for k in o])]).astype("int32"),
                        xy=np.concatenate([xy[k] for k in o]), length_m=np.array(length, "float32")[o], frc=np.array(frc, "uint8")[o])
    tmp.replace(out)
    return len(ids)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source", type=Path)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    print(build(a.source, a.out), "segments ->", a.out)
