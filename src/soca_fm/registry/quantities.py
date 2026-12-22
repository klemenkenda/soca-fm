"""Quantities: what is measured, once, whoever measures it.

``quantities.csv`` is the reviewable list (code, English and Slovenian name, canonical unit,
setting, plausible range). ``semantics.csv`` maps each (source, variable) to a code in its column
``quantity_code``; rows of several sources that measure the same thing share one code.

    derive()      the list as the semantic table implies it: used once to write the first file
                  and by a test that every code in the semantic table has a row
    sync(conn)    quantities.csv -> table quantity
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import semantics

from . import normalise

TABLE = Path(__file__).with_name("quantities.csv")
COLUMNS = ("code", "name_en", "name_sl", "unit", "setting", "valid_min", "valid_max", "note")
_NAMES = {
    "pm10": "PM10 particulate matter",
    "pm2_5": "PM2.5 particulate matter",
    "no2": "Nitrogen dioxide",
    "nox": "Nitrogen oxides",
    "o3": "Ozone",
    "so2": "Sulphur dioxide",
    "co": "Carbon monoxide",
    "nh3": "Ammonia",
    "benzene": "Benzene",
    "dust": "Mineral dust",
    "ndvi": "Normalised difference vegetation index",
    "evi": "Enhanced vegetation index",
    "ndmi": "Normalised difference moisture index",
    "ndwi": "Normalised difference water index",
    "ndsi": "Normalised difference snow index",
    "fpar": "Fraction of absorbed photosynthetically active radiation",
    "par": "Photosynthetically active radiation",
    "no2_column": "Tropospheric nitrogen dioxide column",
    "co_column": "Carbon monoxide column",
    "o3_column": "Ozone column",
    "so2_column": "Sulphur dioxide column",
    "hcho_column": "Tropospheric formaldehyde column",
    "sea_level_igm": "Sea level above the Italian height datum (IGM)",
    "groundwater_level": "Groundwater level above sea level",
    "groundwater_level_rel_surface": "Groundwater level relative to the ground surface",
}


def codes() -> dict[str, list[dict[str, Any]]]:
    """{quantity code: its rows of the semantic table, in file order}."""
    out: dict[str, list[dict[str, Any]]] = {}
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            code = (r.get("quantity_code") or "").strip()
            if code:
                out.setdefault(code, []).append({k: (v or "").strip() for k, v in r.items()})
    return out


def derive() -> list[dict[str, str]]:
    """One row per code. The unit is that of the first row (the national networks come first in
    the semantic table); the range is the widest of the rows stored in that unit."""
    out = []
    for code, rows in sorted(codes().items()):
        unit = next((normalise.unit(r["unit"])[0] for r in rows if r["unit"]), None) or "1"
        same = [r for r in rows if normalise.unit(r["unit"])[0] == unit]
        lows = [float(r["valid_min"]) for r in same if r["valid_min"]]
        highs = [float(r["valid_max"]) for r in same if r["valid_max"]]
        settings = {r["setting"] for r in rows if r["setting"] and "{" not in r["setting"]}
        out.append(
            {
                "code": code,
                "name_en": _NAMES.get(code) or code.replace("_", " ").capitalize(),
                "name_sl": "",
                "unit": unit,
                "setting": settings.pop() if len(settings) == 1 else "",
                "valid_min": f"{min(lows):g}" if len(lows) == len(same) and lows else "",
                "valid_max": f"{max(highs):g}" if len(highs) == len(same) and highs else "",
                "note": "",
            }
        )
    return out


def write(path: Path | None = None) -> Path:
    """Write the derived list, keeping names, units and notes already edited by hand."""
    path = path or TABLE
    kept = {r["code"]: r for r in read(path)} if path.exists() else {}
    rows = [{**r, **{k: v for k, v in kept.get(r["code"], {}).items() if v}} for r in derive()]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def read(path: Path | None = None) -> list[dict[str, str]]:
    with (path or TABLE).open(encoding="utf-8", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def sync(conn: psycopg.Connection[Any], path: Path | None = None) -> int:
    """quantities.csv -> quantity. Returns the number of rows written or changed."""
    n = 0
    for r in read(path):
        n += conn.execute(
            """
            INSERT INTO quantity (code, name_en, name_sl, unit, setting, valid_min, valid_max, meta)
            VALUES (%(code)s, %(name_en)s, %(name_sl)s, %(unit)s, %(setting)s, %(valid_min)s, %(valid_max)s,
                    CASE WHEN %(note)s::text IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('note', %(note)s::text) END)
            ON CONFLICT (code) DO UPDATE
               SET name_en = EXCLUDED.name_en, name_sl = EXCLUDED.name_sl, unit = EXCLUDED.unit,
                   setting = EXCLUDED.setting, valid_min = EXCLUDED.valid_min, valid_max = EXCLUDED.valid_max,
                   meta = EXCLUDED.meta
             WHERE (quantity.name_en, quantity.name_sl, quantity.unit, quantity.setting, quantity.valid_min,
                    quantity.valid_max, quantity.meta)
                   IS DISTINCT FROM (EXCLUDED.name_en, EXCLUDED.name_sl, EXCLUDED.unit, EXCLUDED.setting,
                                     EXCLUDED.valid_min, EXCLUDED.valid_max, EXCLUDED.meta)
            """,
            {
                **{k: (r.get(k) or None) for k in ("code", "name_en", "name_sl", "unit", "setting", "note")},
                "valid_min": float(r["valid_min"]) if r.get("valid_min") else None,
                "valid_max": float(r["valid_max"]) if r.get("valid_max") else None,
            },
        ).rowcount
    return n
