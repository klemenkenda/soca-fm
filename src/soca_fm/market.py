"""What flats and houses are sold for, municipality by municipality and year by year (D-159, D-161).

The values are those the connector ``gurs_etn`` wrote, and nothing is worked out from them but the sales of a year: the
median of a calendar year is its series' value of December, the only one that every municipality has. No other
median or difference may be made here, as two that differ by one sale would give its price away (``gurs_etn.apart``).
"""

from __future__ import annotations

from typing import Any

from soca_fm.store.queries import market as query

PREFIX = "gurs_etn:"
MEDIANS = {"flat_price_m2_12m": "flat_price", "house_price_12m": "house_price"}
COUNTS = {"flat_sales": "flat_sales", "house_sales": "house_sales"}
FIELDS = (*MEDIANS.values(), *COUNTS.values())


def years(conn: Any, access: Any) -> tuple[dict[str, Any], set[int]]:
    """Every whole year, the country and each municipality with a value per year, None where there is none."""
    rows = query.by_year(conn, access, PREFIX)
    # a year is whole when all its months are counted; the running one, or one cut short, is left out
    span = sorted({r[3] for r in rows if r[2] in COUNTS and r[4] == 12})
    at = {y: i for i, y in enumerate(span)}
    found: dict[int, dict[str, list[float | None]]] = {}
    sources: set[int] = set()
    for entity, source, what, year, months, total, december in rows:
        value = december if what in MEDIANS else total if what in COUNTS and months == 12 else None
        if value is None or year not in at:
            continue
        lists = found.setdefault(entity, {f: [None] * len(span) for f in FIELDS})
        lists[MEDIANS.get(what) or COUNTS[what]][at[year]] = float(value)
        sources.add(source)
    names = query.named(conn, access, list(found))
    country = next((found[i] for i, (kind, _) in names.items() if kind == "country"), None)
    places = [{"entity_id": i, "name": n, **found[i]} for i, (kind, n) in names.items() if kind == "municipality"]
    return {"years": span, "country": country, "places": sorted(places, key=lambda p: p["name"])}, sources
