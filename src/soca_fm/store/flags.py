"""From a provider's remark on a value (the text in ``quality_flag``) to a row of the table ``flag``.

    flag_of("goriva", "gap_filled")   -> (3, True)
    flag_of("eea_aq", "-1/1")         -> (4, True)      validity / verification
    flag_of("x", "seen by a bird")    -> (9, False)     other; the loader counts the text for review

The ids are those the migrations 0002 and 0031 seed. The raw file keeps the provider's text; only id 4
(``invalid``) hides a value from readers, so a doubtful mapping errs towards showing the value.
"""

from __future__ import annotations

OK, PROVISIONAL, SUSPECT, GAP_FILLED, INVALID, ESTIMATED, OTHER = 0, 1, 2, 3, 4, 5, 9
BELOW_DETECTION, FEWER_THAN, ABOVE_RANGE = 6, 7, 8  # not measured exactly (D-199)
# what a reader is told beside such a value: it is a limit, not a measurement
NOT_EXACT = {BELOW_DETECTION: "below_detection", FEWER_THAN: "fewer_than", ABOVE_RANGE: "above_range"}
# Flags that hide a value. The continuous aggregates of migration 0008 carry this list as a literal
# (they cannot ask the table): change both together, and the seed in 0002.
MASKING = (INVALID,)

_COMMON = {
    "": OK,
    "none": OK,
    "nan": OK,
    "null": OK,
    "<na>": OK,
    "ok": OK,
    "valid": OK,
    "confirmed": OK,
    "provisional": PROVISIONAL,
    "preliminary": PROVISIONAL,
    "suspect": SUSPECT,
    "gap_filled": GAP_FILLED,
    "invalid": INVALID,
    "estimated": ESTIMATED,
}
_BY_SOURCE: dict[str, dict[str, int]] = {
    "gie": {"c": OK, "e": ESTIMATED},  # GIE status: confirmed, estimated
    # Borzen's balance settlement: the first is replaced by the second, which is final
    "borzen": {"bo1": PROVISIONAL, "1": PROVISIONAL, "bo2": OK, "2": OK},
    "nova_gorica_traffic": {"dark": OTHER},  # kinds are not told apart in the dark
    "bike_share": {"closed": OTHER},  # the station does not rent; the counts hold
    "gorenjska_bike": {"malfunction": SUSPECT},  # the station is out of order and mostly shows no bikes at all
    # "<2" is kept as 2 and ">100" as 100, each with its flag: neither is a measured number
    "drinking_water": {"below_detection": BELOW_DETECTION, "above_range": ABOVE_RANGE, "fewer_than": FEWER_THAN},
    "airport_reports": {"above_range": ABOVE_RANGE},  # visibility "9999" and CAVOK: 10 km or more
    "hrastnica": {"replaced": INVALID, "filled": INVALID},  # shorter steps are there now; the gauge was silent
    "tes_emissions": {"fault": SUSPECT, "start_up": OTHER},  # marks of the plant beside a day
    "river_quality": {"below_detection": BELOW_DETECTION},
    "port_koper": {"below_detection": BELOW_DETECTION},
    "arso_river_quality": {"below_detection": BELOW_DETECTION},
    # JSON-stat / Eurostat observation status
    "eurostat": {"p": PROVISIONAL, "e": ESTIMATED, "f": ESTIMATED, "s": ESTIMATED},
    "sistat": {"p": PROVISIONAL, "e": ESTIMATED, "f": ESTIMATED, "s": ESTIMATED},
}
# The flag is a status code of the feed that nobody documents (the road counters, 0 to 6): kept as
# "other" and not reported, since there is nothing to review until the provider explains the codes.
_OPAQUE_NUMBERS = frozenset({"traffic", "atena"})


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _eea(text: str) -> int | None:
    """EEA "validity/verification": validity 1 to 4 valid, negative not; verification 1 verified,
    2 preliminary, 3 not verified. Validity 4 is given to ozone only: measured by the reference of 2019
    (CCQM.O3.2019), which the vocabulary of the EEA has since July 2024."""
    validity, _, verification = text.partition("/")
    v, w = _number(validity), _number(verification)
    if v is None or v != v:
        return None
    if v < 0:
        return INVALID
    if v not in (1, 2, 3, 4):
        return None
    return PROVISIONAL if w in (2, 3) else OK


def flag_of(source: str, text: object) -> tuple[int, bool]:
    """(flag id, whether the text was understood). Empty and missing texts are ``ok``."""
    if text is None:
        return OK, True
    t = str(text).strip().lower()
    hit = _BY_SOURCE.get(source, {}).get(t, _COMMON.get(t))
    if hit is not None:
        return hit, True
    if source == "eea_aq":
        eea = _eea(t)
        if eea is not None:
            return eea, True
    if source in _OPAQUE_NUMBERS and _number(t) is not None:
        return OTHER, True
    return OTHER, False
