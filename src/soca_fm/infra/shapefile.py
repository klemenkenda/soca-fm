"""Reading points, lines and polygons and their attributes from an ESRI shapefile inside a zip, without a GIS library.

Only what the registers of plan 12 need: the types Point (1, 11, 21), PolyLine (3, 13, 23) and Polygon (5, 15, 25),
and the attribute table as text. A polygon comes as its rings, in the file's order: outer rings
clockwise, holes counter-clockwise; putting them together is left to the caller. The format is fixed and simple (ESRI Shapefile Technical
Description, 1998), so a hundred lines here are cheaper than a dependency on GDAL for every machine
that imports a register.

A record that is deleted in the table, or whose shape is the null shape, is skipped.
"""

from __future__ import annotations

import struct
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import IO

LINES = {3, 13, 23}
POLYGONS = {5, 15, 25}
POINTS = {1, 11, 21}
HAS_Z = {13, 15}


@dataclass(frozen=True)
class Line:
    """One record: its parts as lists of (x, y), the heights of its first and last point where the
    file carries heights, and the attributes as stripped text."""

    parts: list[list[tuple[float, float]]]
    z_first: float | None
    z_last: float | None
    attrs: dict[str, str]


def _fields(dbf: IO[bytes]) -> tuple[int, int, list[tuple[str, int]]]:
    """(number of records, record length, [(name, width)]); leaves the file at the first record."""
    head = dbf.read(32)
    count, head_len, rec_len = struct.unpack("<xxxxIHH", head[:12])
    fields = []
    for _ in range((head_len - 33) // 32):
        d = dbf.read(32)
        fields.append((d[:11].split(b"\0")[0].decode("ascii"), d[16]))
    dbf.read(head_len - 32 - 32 * len(fields))
    if sum(w for _, w in fields) + 1 != rec_len:
        raise ValueError("the attribute table's fields do not add up to its record length")
    return count, rec_len, fields


def _shape(
    body: bytes, kinds: frozenset[int] | set[int] = LINES
) -> tuple[list[list[tuple[float, float]]], float | None, float | None] | None:
    kind = struct.unpack_from("<i", body)[0]
    if kind == 0:
        return None
    if kind not in kinds:
        raise ValueError(f"shape type {kind} is not one of {sorted(kinds)}")
    if kind in POINTS:
        return [[struct.unpack_from("<2d", body, 4)]], None, None
    n_parts, n_points = struct.unpack_from("<ii", body, 36)
    starts = [*struct.unpack_from(f"<{n_parts}i", body, 44), n_points]
    at = 44 + 4 * n_parts
    xy = struct.unpack_from(f"<{2 * n_points}d", body, at)
    points = list(zip(xy[0::2], xy[1::2], strict=True))
    parts = [points[starts[i] : starts[i + 1]] for i in range(n_parts)]
    z_first = z_last = None
    if kind in HAS_Z and n_points:
        z_at = at + 16 * n_points + 16
        z_first = struct.unpack_from("<d", body, z_at)[0]
        z_last = struct.unpack_from("<d", body, z_at + 8 * (n_points - 1))[0]
    return parts, z_first, z_last


def read_polygons(
    archive: zipfile.ZipFile, stem: str, encoding: str = "utf-8", keep: tuple[str, ...] | None = None
) -> Iterator[Line]:
    """The polygons of ``<stem>.shp``, each as a ``Line`` whose parts are its rings."""
    return read_lines(archive, stem, encoding, keep, kinds=POLYGONS)


def read_points(
    archive: zipfile.ZipFile, stem: str, encoding: str = "utf-8", keep: tuple[str, ...] | None = None
) -> Iterator[Line]:
    """The points of ``<stem>.shp``, each as a ``Line`` of one part with one point."""
    return read_lines(archive, stem, encoding, keep, kinds=POINTS)


def read_lines(
    archive: zipfile.ZipFile,
    stem: str,
    encoding: str = "utf-8",
    keep: tuple[str, ...] | None = None,
    kinds: set[int] = LINES,
) -> Iterator[Line]:
    """The lines of ``<stem>.shp`` with the attributes of ``<stem>.dbf``, in file order.
    ``keep`` limits the attributes that are decoded (the tables of the registers are wide)."""
    with archive.open(stem + ".shp") as shp, archive.open(stem + ".dbf") as dbf:
        count, rec_len, fields = _fields(dbf)
        unknown = set(keep or ()) - {name for name, _ in fields}
        if unknown:
            raise ValueError(f"{stem}: no attribute {sorted(unknown)}")
        spans, at = [], 1
        for name, width in fields:
            if keep is None or name in keep:
                spans.append((name, at, at + width))
            at += width
        if struct.unpack(">i", shp.read(100)[:4])[0] != 9994:
            raise ValueError(f"{stem}.shp is not a shapefile")
        for _ in range(count):
            head = shp.read(8)
            if len(head) < 8:
                raise ValueError(f"{stem}: fewer shapes than rows of attributes")
            body = shp.read(2 * struct.unpack(">ii", head)[1])
            row = dbf.read(rec_len)
            shape = _shape(body, kinds)
            if shape is None or row[:1] == b"*":
                continue
            attrs = {name: row[a:b].decode(encoding, "replace").strip() for name, a, b in spans}
            yield Line(shape[0], shape[1], shape[2], attrs)
