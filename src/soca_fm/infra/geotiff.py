"""Values of a one-band GeoTIFF at given points, without a GIS library.

Only what the landslide map of DRSV needs: little-endian TIFF, 8 bits, one band, tiles compressed with LZW and no
predictor, north up. Anything else is refused. A tile is decoded when a point lies in it (TIFF 6.0, section 13).
"""

from __future__ import annotations

import struct

import numpy as np
from numpy.typing import NDArray

_SIZES = {1: "B", 2: "s", 3: "H", 4: "I", 11: "f", 12: "d"}
CLEAR, END = 256, 257
_BASE = [bytes([i]) for i in range(256)] + [b"", b""]


def lzw(data: bytes) -> bytes:
    """TIFF's LZW: codes of 9 to 12 bits, most significant bit first, a code wider one entry early."""
    out = bytearray()
    table, width, acc, bits, last = _BASE[:], 9, 0, 0, None
    for byte in data:
        acc = (acc << 8) | byte
        bits += 8
        while bits >= width:
            bits -= width
            code = acc >> bits
            acc &= (1 << bits) - 1
            if code == CLEAR:
                table, width, last = _BASE[:], 9, None
                continue
            if code == END:
                return bytes(out)
            if last is None:
                entry = table[code]
            else:
                if code > len(table):
                    raise ValueError("the compressed data are damaged")
                entry = table[code] if code < len(table) else last + last[:1]
                table.append(last + entry[:1])
                n = len(table)
                width = 9 if n < 511 else 10 if n < 1023 else 11 if n < 2047 else 12
            out += entry
            last = entry
    return bytes(out)


class Raster:
    def __init__(self, data: bytes) -> None:
        self.data = data
        if data[:4] != b"II*\x00":
            raise ValueError("not a little-endian TIFF")
        at = struct.unpack_from("<I", data, 4)[0]
        tags: dict[int, tuple[int, int, int]] = {}
        for k in range(struct.unpack_from("<H", data, at)[0]):
            tag, kind, count = struct.unpack_from("<HHI", data, at + 2 + 12 * k)
            tags[tag] = (kind, count, at + 10 + 12 * k)
        self._tags = tags
        expected = {258: (8,), 259: (5,), 277: (1,), 317: (1,)}  # bits, LZW, bands, no predictor
        for tag, value in expected.items():
            if tag in tags and self._values(tag) != value:
                raise ValueError(f"TIFF tag {tag} is {self._values(tag)}, only {value} can be read")
        if 322 not in tags or 33550 not in tags or 33922 not in tags:
            raise ValueError("not a tiled GeoTIFF")
        self.width, self.height = self._values(256)[0], self._values(257)[0]
        self.tile_w, self.tile_h = self._values(322)[0], self._values(323)[0]
        self.step = self._values(33550)[:2]
        tie = self._values(33922)
        self.origin = (tie[3] - tie[0] * self.step[0], tie[4] + tie[1] * self.step[1])  # the upper left corner
        self.offsets, self.sizes = self._values(324), self._values(325)
        self.nodata = int(float(self._text(42113))) if 42113 in tags else None

    def _where(self, tag: int) -> tuple[str, int, int]:
        kind, count, at = self._tags[tag]
        size = struct.calcsize("<" + _SIZES[kind]) * count
        return _SIZES[kind], count, at if size <= 4 else struct.unpack_from("<I", self.data, at)[0]

    def _values(self, tag: int) -> tuple[float, ...]:
        code, count, at = self._where(tag)
        return struct.unpack_from(f"<{count}{code}", self.data, at)

    def _text(self, tag: int) -> str:
        _code, count, at = self._where(tag)
        return self.data[at : at + count].split(b"\0")[0].decode("ascii")

    def tile(self, index: int) -> NDArray[np.uint8]:
        at = int(self.offsets[index])
        raw = lzw(self.data[at : at + int(self.sizes[index])])
        return np.frombuffer(raw, np.uint8, int(self.tile_w * self.tile_h)).reshape(int(self.tile_h), int(self.tile_w))

    def sample(self, x: NDArray[np.float64], y: NDArray[np.float64]) -> NDArray[np.int16]:
        """The value under each point; -1 outside the raster and where it has no data."""
        col = np.floor((x - self.origin[0]) / self.step[0]).astype(np.int64)
        row = np.floor((self.origin[1] - y) / self.step[1]).astype(np.int64)
        out = np.full(len(col), -1, np.int16)
        inside = np.flatnonzero((col >= 0) & (row >= 0) & (col < self.width) & (row < self.height))
        across = -(-int(self.width) // int(self.tile_w))
        index = row[inside] // int(self.tile_h) * across + col[inside] // int(self.tile_w)
        order = np.argsort(index, kind="stable")
        starts = np.flatnonzero(np.diff(index[order], prepend=-1))
        for group in np.split(order, starts[1:]) if len(order) else []:
            points = inside[group]
            tile = self.tile(int(index[group[0]]))
            out[points] = tile[row[points] % int(self.tile_h), col[points] % int(self.tile_w)]
        if self.nodata is not None:
            out[out == self.nodata] = -1
        return out
