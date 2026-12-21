"""Residents on a grid of 1 km (plan 12, B6): the Census 2021 grid of Eurostat -> ``pop_grid``.

Input: the newest ``raw/census_grid/files/population_2021_<yyyymmdd>.zip`` of the connector
``census_grid``. One row per cell with residents: the total and three age groups. A count the
publisher withholds is NULL. The year's rows are replaced whole; ``register_import`` says which file
the table holds.

``residents`` estimates the people in an area: a cell that lies in it only in part counts by the
part of its area, as if its people lived evenly over it. That holds for a municipality; for a flood
zone, narrower than a cell, it is a rough figure and must be called an estimate.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store import db

SOURCE = "census_grid"
LAYER = "population_2021"
REGISTER = f"{SOURCE}:{LAYER}"
YEAR = 2021
CELL = 1000  # metres
STATS = {"T": "total", "Y_LT15": "age_0_14", "Y15-64": "age_15_64", "Y_GE65": "age_65_plus"}
_CODE = re.compile(r"^SI_(CRS3035RES1000mN(\d+)E(\d+))$")
UNALLOCATED = "SI_unallocated"  # residents without a cell
# SURS, SiStat table 05C4004S, 1 January 2021 (2021H1), both sexes, asked 2026-12-21
REFERENCE = {"total": 2108977, "age_0_14": 317731, "age_15_64": 1355531, "age_65_plus": 435715}
REFERENCE_LJUBLJANA = 294464
Conn = psycopg.Connection[Any]

_STAGE = """
CREATE TEMP TABLE _cell (cell_id text, n integer, e integer, total integer, age_0_14 integer, age_15_64 integer,
                         age_65_plus integer) ON COMMIT DROP
"""
_WRITE = f"""
INSERT INTO pop_grid (cell_id, year, total, age_0_14, age_15_64, age_65_plus, source, geom)
SELECT cell_id, %s, total, age_0_14, age_15_64, age_65_plus, %s,
       ST_Transform(ST_MakeEnvelope(e, n, e + {CELL}, n + {CELL}, 3035), 4326)
  FROM _cell
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def newest(data_dir: Path) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{LAYER}_*.zip"))
    return files[-1] if files else None


def _count(text: str) -> int | None:
    """A count; None where it is empty or one of the publisher's negative codes for "withheld"."""
    n = int(float(text)) if text.strip() else None
    return n if n is not None and n >= 0 else None


def read(path: Path) -> tuple[dict[str, dict[str, int | None]], int]:
    """({cell: {column of STATS: count}}, residents the publisher could not place in a cell)."""
    cells: dict[str, dict[str, int | None]] = {}
    unplaced = 0
    with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as f:
        for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")):
            column = STATS.get(row["STAT"])
            if column is None:
                continue
            if row["SPATIAL"] == UNALLOCATED:
                if column == "total":
                    unplaced = _count(row["OBS_VALUE"]) or 0
                continue
            m = _CODE.match(row["SPATIAL"])
            if m is None:
                raise ValueError(f"{path.name}: not a cell of the 1 km grid: {row['SPATIAL']!r}")
            cells.setdefault(m[1], {})[column] = _count(row["OBS_VALUE"])
    return cells, unplaced


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    path = newest(data_dir)
    if path is None:
        raise FileNotFoundError("no population grid on disk: run `python -m soca_fm.ingest census_grid` first")
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == path.name and not again:
        return {"file": path.name, "skipped": True}
    cells, unplaced = read(path)
    columns = list(STATS.values())

    def rows() -> Iterator[tuple[Any, ...]]:
        for code, counts in cells.items():
            if counts.get("total"):
                m = _CODE.match("SI_" + code)
                assert m is not None
                yield (code, int(m[2]), int(m[3]), *(counts.get(c) for c in columns))

    with conn.transaction():
        conn.execute(_STAGE)
        n = db.copy_rows(conn, "_cell", ["cell_id", "n", "e", *columns], rows())
        if not n:
            raise ValueError(f"{path.name}: no cell with residents")
        conn.execute("DELETE FROM pop_grid WHERE year = %s", [YEAR])
        conn.execute(_WRITE, [YEAR, SOURCE])
        conn.execute(_NOTE, [REGISTER, path.name, n])
        conn.execute("DROP TABLE _cell")
    return {"file": path.name, "cells": len(cells), "with_residents": n, "unplaced": unplaced}


def residents(conn: Conn, entity_id: int, year: int = YEAR) -> int:
    """Estimated residents of an entity with an outline: cells weighted by the part inside it."""
    row = conn.execute(
        """SELECT sum(g.total * CASE WHEN ST_Within(g.geom, m.geom) THEN 1
                                    ELSE ST_Area(ST_Intersection(g.geom, m.geom)) / ST_Area(g.geom) END)
             FROM entity m JOIN pop_grid g ON g.geom && m.geom AND ST_Intersects(g.geom, m.geom)
            WHERE m.entity_id = %s AND g.year = %s""",
        [entity_id, year],
    ).fetchone()
    return round(float(row[0])) if row and row[0] is not None else 0


def check(conn: Conn) -> dict[str, Any]:
    """The table's sums beside what SURS counts for the same day."""
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held is None:
        return {}
    row = conn.execute(
        "SELECT count(*), sum(total), sum(age_0_14), sum(age_15_64), sum(age_65_plus) FROM pop_grid WHERE year = %s",
        [YEAR],
    ).fetchone()
    assert row is not None
    out: dict[str, Any] = {"file": held[0], "cells": row[0], **dict(zip(STATS.values(), map(int, row[1:]), strict=True)),
                           "reference": REFERENCE, "reference_source": "SURS, SiStat 05C4004S, 1 January 2021"}  # fmt: skip
    out["deviation_pct"] = round(100 * (out["total"] / REFERENCE["total"] - 1), 3)
    mid = conn.execute(
        "SELECT entity_id FROM entity WHERE type = 'municipality' AND name = 'Ljubljana' AND geom IS NOT NULL"
    ).fetchone()
    if mid:
        out |= {"ljubljana": residents(conn, mid[0]), "reference_ljubljana": REFERENCE_LJUBLJANA}
    return out
