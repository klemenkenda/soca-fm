"""What makes the electricity in a power plant, as SQL (D-163).

The registers keep the kind in ``attrs.register.kind``. Two are told here instead of being stored: a pumped storage
plant is ``hydro`` in its register and is known by its name (ČHE Avče), and Krško, which was made from the
plant's own feed and not from a register, is nuclear. A kind without a word of its own is ``other``."""

from __future__ import annotations

TYPES = ("power_plant", "small_power_plant")
KINDS = ("solar", "wind", "hydro", "pumped", "thermal", "nuclear", "biomass", "biogas", "waste", "other")
BURNING = ("thermal", "gas", "coal", "oil")  # what the map shows as thermal


def _list(words: tuple[str, ...]) -> str:
    return ", ".join(f"'{w}'" for w in words)


def kind(e: str = "e") -> str:
    """The kind of the plant of table ``e``; null for what is no power plant."""
    stored = f"{e}.attrs->'register'->>'kind'"
    same = tuple(k for k in KINDS if k not in ("pumped", "thermal", "other"))
    return (
        f"CASE WHEN {e}.type NOT IN ({_list(TYPES)}) THEN NULL"
        f" WHEN {stored} = 'hydro' AND {e}.name ~* '^(ČHE|črpalna)\\M' THEN 'pumped'"
        f" WHEN {stored} IS NULL AND {e}.attrs->>'origin' = 'plants_live:nek' THEN 'nuclear'"
        f" WHEN {stored} IN ({_list(BURNING)}) THEN 'thermal'"
        f" WHEN {stored} IN ({_list(same)}) THEN {stored}"
        " ELSE 'other' END"
    )


def _is_plant(e: str) -> str:
    return f"{e}.type IN ({_list(TYPES)})"


def _own(e: str) -> str:
    return f"jsonb_typeof({e}.attrs->'register'->'power_mw') = 'number'"


def _other(e: str) -> str:
    return f"jsonb_typeof({e}.attrs->'power'->'mw') = 'number'"


def power(e: str = "e") -> str:
    """Its power in MW: the register's own, else the one another source has for it (D-166)."""
    return (
        f"CASE WHEN {_is_plant(e)} AND {_own(e)} THEN ({e}.attrs->'register'->'power_mw')::float8"
        f" WHEN {_is_plant(e)} AND {_other(e)} THEN ({e}.attrs->'power'->'mw')::float8 END"
    )


def power_source(e: str = "e") -> str:
    """Whose number the power is, as a name to show."""
    return (
        f"CASE WHEN {_is_plant(e)} AND {_own(e)} THEN"
        f" coalesce({e}.attrs->'register'->>'publisher', {_named(f"{e}.attrs->'register'->>'source'")})"
        f" WHEN {_is_plant(e)} AND {_other(e)} THEN {_named(f"{e}.attrs->'power'->>'source'")} END"
    )


def _named(code: str) -> str:
    return f"CASE {code} WHEN 'osm' THEN 'OpenStreetMap' ELSE {code} END"
