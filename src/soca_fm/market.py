"""What flats and houses are sold for, municipality by municipality and year by year (D-159, D-161).

The values are those the connector ``gurs_etn`` wrote for December, that is for the whole calendar year, and nothing is
worked out from them. No other median, count or difference may be made here, as two that differ by one sale would
give its price away (``gurs_etn.apart``). A number of sales from 1 to 4 is not in the store at all: a municipality without a
number in a year that the country has one for had so few, unless it is younger (``since`` in the metadata).
"""

from __future__ import annotations

from typing import Any

from soca_fm.store.queries import market as query

PREFIX = "gurs_etn:"
FIELDS = {
    "flat_price_m2_12m": "flat_price",
    "house_price_12m": "house_price",
    "flat_sales_12m": "flat_sales",
    "house_sales_12m": "house_sales",
}
FEWEST = 5  # as in the connector
FEW = f"<{FEWEST}"

Value = float | str | None


def _given(meta: dict[str, Any]) -> dict[str, Any]:
    """What the connector wrote about a series: the registry keeps it under ``raw``."""
    return meta.get("raw") or {}


def years(conn: Any, access: Any) -> tuple[dict[str, Any], set[int]]:
    """Every whole year; the country and each municipality with a value per year, None where there is none."""
    rows = query.of_december(conn, access, PREFIX, list(FIELDS))
    country: dict[str, dict[int, float]] = {}
    database = None
    for _, kind, _, _, what, meta, found in rows:
        if kind == "country":
            country[FIELDS[what]] = {int(y): v for y, v in found.items()}
            database = max(filter(None, (database, _given(meta).get("database"))), default=None)
    span = sorted(set(country.get("flat_sales", {})) & set(country.get("house_sales", {})))
    since = {r[0]: int(_given(r[5])["since"]) for r in rows if _given(r[5]).get("since")}
    places: dict[int, dict[str, Any]] = {}
    for entity, kind, name, _, what, _, found in rows:
        if kind != "municipality":
            continue
        place = places.setdefault(
            entity, {"entity_id": entity, "name": name, **{f: [None] * len(span) for f in FIELDS.values()}}
        )
        field = FIELDS[what]
        missing: Value = FEW if field.endswith("_sales") else None
        place[field] = [found.get(str(y), missing) if y >= since.get(entity, 0) else None for y in span]
    whole = {f: [country.get(f, {}).get(y) for y in span] for f in FIELDS.values()}
    return {
        "years": span,
        "database": database,
        "fewest": FEWEST,
        "country": whole if span else None,
        "places": sorted(places.values(), key=lambda p: p["name"]) if span else [],
    }, {r[3] for r in rows} if span else set()
