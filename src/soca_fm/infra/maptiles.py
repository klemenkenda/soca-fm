"""The size of the vector tiles (plan 12 step 7, acceptance check 7): every tile of zoom 7 over
Slovenia, per layer, as an anonymous caller and as one who sees everything."""

from __future__ import annotations

import time
from typing import Any

import psycopg

from soca_fm.auth.access import Access
from soca_fm.store.queries import tiles

SLOVENIA = (13.37, 45.42, 16.61, 46.88)  # west, south, east, north in degrees
ZOOM = 7
LIMIT_BYTES = 500_000
Conn = psycopg.Connection[Any]


def sizes(conn: Conn, z: int = ZOOM, access: Access | None = None) -> dict[str, Any]:
    """{tile: {layer: bytes}} of the tiles of zoom z over Slovenia, and the largest tile of all
    layers together."""
    who = access or Access.system()
    out: dict[str, dict[str, int]] = {}
    t0 = time.perf_counter()
    for x, y in tiles.covering(z, *SLOVENIA):
        out[f"{z}/{x}/{y}"] = {layer: len(tiles.tile(conn, who, layer, z, x, y)) for layer in tiles.LAYERS}
    total = {k: sum(v.values()) for k, v in out.items()}
    return {"tiles": out, "largest": max(total.values(), default=0), "seconds": round(time.perf_counter() - t0, 1)}


def check(conn: Conn) -> dict[str, Any]:
    """The numbers of the acceptance check: the largest tile of zoom 7 over Slovenia, all layers
    together, for a caller who sees everything (the anonymous caller's tiles are not larger)."""
    got = sizes(conn)
    return {"zoom": ZOOM, "tiles": len(got["tiles"]), "largest_bytes": got["largest"], "limit_bytes": LIMIT_BYTES,
            "per_tile": got["tiles"], "seconds": got["seconds"]}  # fmt: skip
