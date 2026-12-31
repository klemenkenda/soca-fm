"""From the rows of the store to the objects of the answers. No SQL, no rules: renaming and nesting."""

from __future__ import annotations

import json
from typing import Any

from soca_fm.registry.series_names import SAYS_LITTLE, fuel_variable, slovenian
from soca_fm.store.flags import NOT_EXACT

Row = dict[str, Any]

_LATEST = ("latest_ts", "latest_value", "latest_flag", "prev_ts", "prev_value")


def series(row: Row, *, latest: bool = False) -> Row:
    """A series as the API shows it. ``latest``: the row carries the latest value; nest it."""
    out = {k: v for k, v in row.items() if k not in ("source_id", "meta", *_LATEST)}
    out["name_sl"] = slovenian(row["name"]) if row.get("name") else None
    if latest:
        out["latest"] = None
        if row.get("latest_ts") is not None:
            out["latest"] = {
                "ts": row["latest_ts"],
                "value": row["latest_value"],
                "prev_ts": row["prev_ts"],
                "prev_value": row["prev_value"],
            }
            if remark := NOT_EXACT.get(row["latest_flag"]):
                out["latest"]["remark"] = remark
    return out


def variable(row: Row) -> Row:
    """A source's variable as the catalogue shows it."""
    out = {k: v for k, v in row.items() if k != "n_variables"}
    if not row["name"] and row["quantity"] in SAYS_LITTLE:
        out["name"] = fuel_variable(row["variable"])
    return out | {"name_sl": slovenian(out["name"]) if out["name"] else None}


def meta(row: Row) -> Row:
    """What the registry kept beside a series, for public series only and never the provider's raw
    record: for restricted sources that can name a person (plan 08, pitfalls)."""
    if row.get("access_class") != "public":
        return {}
    return {k: v for k, v in (row.get("meta") or {}).items() if k != "raw"}


def geometry(text: str | None) -> Any:
    return json.loads(text) if text else None


def feature(row: Row) -> Row:
    """An entity as a GeoJSON feature."""
    properties = {k: v for k, v in row.items() if k not in ("entity_id", "geometry")}
    return {
        "type": "Feature",
        "id": row["entity_id"],
        "geometry": geometry(row.get("geometry")),
        "properties": properties,
    }
