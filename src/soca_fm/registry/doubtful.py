"""Series whose values are not to be compared with those of other places (D-217, D-218, D-221).

They stay in the store and on their own pages, with a sentence there that says why (``web/src/sourceNotes.json``). The map
and list of a quantity's newest values and the helper's comparisons of places leave them out.
"""

NOT_COMPARED = (
    "maribor_air:TEZNO:air_temp_c",  # too warm: on sunny days, and since 29 January 2026 by night too
    # QNH: brought down to sea level for a standard atmosphere, not with the measured temperature as ARSO's
    *(f"airport_reports:{airport}:pressure_msl_hpa" for airport in ("LJLJ", "LJMB", "LJPZ", "LJCE")),
    # our choice: we do not know how it is set up, and its kind of rain sensor can give other sums than a usual gauge
    *(
        f"posocje:ponikve:{variable}"
        for variable in (
            "air_temp_c",
            "dew_point_c",
            "pressure_msl_hpa",
            "rain_mm",
            "wind_dir_deg",
            "wind_gust_ms",
            "wind_speed_ms",
        )
    ),
)
