"""Slovenian for the series' own names, of the stations that measure one quantity in several ways (D-198).

A series' own name is English, as its source's connector gives it. A station has three wind speeds and
two amounts of rain, so the name of the quantity does not tell them apart in a list of its measurements.
What is not in the table keeps its English name.
"""

from __future__ import annotations

SLOVENIAN = {
    # weather, live and archive
    "Wind speed": "Hitrost vetra",
    "Mean wind speed": "Povprečna hitrost vetra",
    "Mean wind speed (10 min)": "Povprečna hitrost vetra (10 min)",
    "Wind gust": "Sunek vetra",
    "Precipitation": "Padavine",
    "Precipitation (30 min)": "Padavine (30 min)",
    "Precipitation (24 h to 7:00)": "Padavine (24 ur do 7.00)",
    "Precipitation since 06 or 18 UTC": "Padavine od 6. ali 18. ure UTC",
    "Air temperature at 2 m (30-min mean)": "Temperatura zraka na 2 m (povprečje 30 min)",
    "Air temperature at 2 m (instantaneous)": "Temperatura zraka na 2 m (trenutna)",
    "Maximum air temperature at 2 m (30-min)": "Najvišja temperatura zraka na 2 m (30 min)",
    "Minimum air temperature at 2 m (30-min)": "Najnižja temperatura zraka na 2 m (30 min)",
    "Daily mean air temperature at 2 m": "Povprečna dnevna temperatura zraka na 2 m",
    "Daily maximum air temperature at 2 m": "Najvišja dnevna temperatura zraka na 2 m",
    "Daily minimum air temperature at 2 m": "Najnižja dnevna temperatura zraka na 2 m",
    "Fresh snow depth": "Višina novega snega",
    "Total snow depth": "Skupna višina snega",
    "Diffuse solar radiation": "Difuzno sončno sevanje",
    "Global solar radiation": "Globalno sončno sevanje",
    # waters
    "Sea level at the Koper tide gauge": "Višina morja na mareografu Koper",
    "Sea temperature at the Koper tide gauge": "Temperatura morja na mareografu Koper",
    "Water level above gauge zero": "Vodostaj nad ničlo vodomera",
    "Water level above gauge zero (surface water)": "Vodostaj nad ničlo vodomera (površinske vode)",
    "Water temperature (surface water)": "Temperatura vode (površinske vode)",
}


def in_language(name: str | None, lang: str) -> str | None:
    return SLOVENIAN.get(name, name) if name and lang == "sl" else name
