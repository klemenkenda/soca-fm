"""The registers of critical places are read again by themselves (D-194): fetched, imported, and what is counted
from the places counted again.

    python -m soca_fm.infra again health      RIZDDZ, every month
    python -m soca_fm.infra again stations    fire and police stations of OpenStreetMap, every month
    python -m soca_fm.infra again plants      power plants and airfields of OpenStreetMap, every three months

1. The connector is asked. It fetches nothing when the provider has no newer file than the one on disk.
2. The import. The file that the database holds already is skipped; what the new one lacks is ended
   (``store.existing.settle``), not deleted.
3. ``AFTER``: assumed supply areas and single roads, the hazards at each place, the sums per municipality. Only when
   a register has been imported since they were last made. That is kept in ``register_import`` under ``DERIVED``: when
   one of these steps fails, the next run makes them again though there is no new file.

Each part is a transaction of its own, so that nothing is locked for longer than one of them takes.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.ingest import cli as ingest
from soca_fm.ingest.contract import Options
from soca_fm.registry import entities
from soca_fm.store import db

from . import exposure, health, landslides, plants, road_access, stations, supply, wildfire

log = logging.getLogger(__name__)
Conn = psycopg.Connection[Any]
DERIVED = "derived:critical_places"
# name: (connector, product, the import, its row in register_import)
REGISTERS: dict[str, tuple[str, str, Callable[[Conn, Path], dict[str, Any]], str]] = {
    "health": ("zzzs_rizddz", "providers", health.run, health.REGISTER),
    "stations": ("osm", "pois", stations.run, stations.REGISTER),
    "plants": ("osm", "power", plants.run, plants.REGISTER),
}
AFTER: tuple[tuple[str, Callable[[Conn, Path], dict[str, Any]]], ...] = (
    ("supply", supply.run),
    ("road_access", lambda conn, _dir: road_access.run(conn)),
    ("landslides", landslides.run),
    ("wildfire", wildfire.run),
    ("exposure", lambda conn, _dir: exposure.refresh(conn)),  # last: it adds up what the others wrote
)


def _state(conn: Conn) -> str:
    """Which import of each register the database holds."""
    rows = conn.execute(
        "SELECT register, file, imported_at FROM register_import WHERE register = ANY(%s) ORDER BY 1",
        [[r[3] for r in REGISTERS.values()]],
    ).fetchall()
    return "; ".join(f"{register} {file} {at:%Y-%m-%dT%H:%M:%S.%f%z}" for register, file, at in rows)


def fetch(source: str, product: str) -> None:
    ingest.load(source).run(product, Options())


def again(name: str, data_dir: Path) -> dict[str, Any]:
    """Fetch and import one register, and make again what hangs on the places. Raises when a part fails."""
    source, product, load, _register = REGISTERS[name]
    fetch(source, product)
    with db.connect() as conn:
        entities.sync_types(conn)
        done: dict[str, Any] = {name: load(conn, data_dir)}
    log.info("[%s] %s", name, done[name])
    with db.connect() as conn:
        state = _state(conn)
        held = conn.execute("SELECT file FROM register_import WHERE register = %s", [DERIVED]).fetchone()
    if held and held[0] == state:
        return done | {"after": "unchanged"}
    for what, step in AFTER:
        with db.connect() as conn:
            log.info("[%s] %s", what, step(conn, data_dir))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s) "
            "ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()",
            [DERIVED, state, len(AFTER)],
        )
    return done | {"after": [what for what, _step in AFTER]}
