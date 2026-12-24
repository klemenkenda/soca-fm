"""Series whose values are not to be compared with those of other places (D-217, D-218).

They stay in the store and on their own pages, with a sentence there that says why (``web/src/sourceNotes.json``). The map
and list of a quantity's newest values and the helper's comparisons of places leave them out.
"""

NOT_COMPARED = (
    "maribor_air:TEZNO:air_temp_c",  # too warm: on sunny days, and since 29 January 2026 by night too
    # QNH: brought down to sea level for a standard atmosphere, not with the measured temperature as ARSO's
    *(f"airport_reports:{airport}:pressure_msl_hpa" for airport in ("LJLJ", "LJMB", "LJPZ", "LJCE")),
)
