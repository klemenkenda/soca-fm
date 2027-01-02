"""Slovenian for the series' own names, of the stations that measure one quantity in several ways (D-198).

A series' own name is English, as its source's connector gives it. A station has three wind speeds and
two amounts of rain, so the name of the quantity does not tell them apart in a list of its measurements.
What is not in the table keeps its English name.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Callable

SLOVENIAN = {
    # weather, live and archive
    "Wind speed": "Hitrost vetra",
    "Mean wind speed": "Povprečna hitrost vetra",
    "Mean wind speed (10 min)": "Povprečna hitrost vetra (10 min)",
    "Highest wind speed of the hour": "Najvišja hitrost vetra v uri",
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
    "Daily mean air temperature": "Povprečna dnevna temperatura zraka",
    "Daily maximum air temperature": "Najvišja dnevna temperatura zraka",
    "Daily minimum air temperature": "Najnižja dnevna temperatura zraka",
    "Daily precipitation": "Dnevna količina padavin",
    "Fresh snow depth": "Višina novega snega",
    "Total snow depth": "Skupna višina snega",
    "Diffuse solar radiation": "Difuzno sončno sevanje",
    "Global solar radiation": "Globalno sončno sevanje",
    "Air temperature at 2 m": "Temperatura zraka na 2 m",
    "Relative humidity": "Relativna vlažnost",
    "Relative humidity (instantaneous)": "Relativna vlažnost (trenutna)",
    "Air pressure at station level": "Zračni tlak na višini postaje",
    "Air pressure at the station": "Zračni tlak na višini postaje",
    "Air pressure reduced to sea level": "Zračni tlak, preračunan na morsko gladino",
    "Cloud cover": "Oblačnost",
    "Sunshine duration": "Trajanje sončnega obsevanja",
    "Snow depth": "Višina snega",
    "Precipitation (10 min)": "Padavine (10 min)",
    "Precipitation (15 min)": "Padavine (15 min)",
    "Soil moisture in the garden, as a share": "Vlažnost tal na vrtu, kot delež",
    # noise
    "Noise level (15 min)": "Raven hrupa (15 min)",
    "Noise level at night": "Raven hrupa ponoči",
    "Noise level of day, evening and night (Ldvn)": "Raven hrupa podnevi, zvečer in ponoči (Ldvn)",
    # waters
    "Sea level at the Koper tide gauge": "Višina morja na mareografu Koper",
    "Sea temperature at the Koper tide gauge": "Temperatura morja na mareografu Koper",
    "Water level above gauge zero": "Vodostaj nad ničlo vodomera",
    "Water level above gauge zero (surface water)": "Vodostaj nad ničlo vodomera (površinske vode)",
    "Water temperature (surface water)": "Temperatura vode (površinske vode)",
    "River discharge": "Pretok reke",
    "Groundwater level (height above sea level)": "Gladina podzemne vode (nadmorska višina)",
    "Groundwater level relative to the ground surface": "Gladina podzemne vode glede na površje",
    "Water level above gauge zero (ground water)": "Vodostaj nad ničlo vodomera (podzemna voda)",
    "Water temperature": "Temperatura vode",
    "Water temperature (ground water)": "Temperatura vode (podzemna voda)",
    "Suspended sediment transport": "Transport suspendiranih snovi",
    "Suspended sediment concentration": "Koncentracija suspendiranih snovi",
    "Specific electrical conductivity of water": "Specifična električna prevodnost vode",
    "Water turbidity": "Motnost vode",
    # local sensors at Zminec
    "Oxygen in the Poljanska Sora": "Kisik v Poljanski Sori",
    "Saturation of the Poljanska Sora with oxygen": "Nasičenost Poljanske Sore s kisikom",
    "Water temperature of the Poljanska Sora": "Temperatura vode Poljanske Sore",
    "pH of the Poljanska Sora": "pH Poljanske Sore",
    "Redox potential of the Poljanska Sora": "Redoks potencial Poljanske Sore",
    "Water level of the stream Hrastnica": "Vodostaj potoka Hrastnica",
    # the buoy Vida
    "Air temperature (buoy Vida)": "Temperatura zraka (boja Vida)",
    "Relative humidity (buoy Vida)": "Relativna vlažnost (boja Vida)",
    "Mean wind speed (buoy Vida)": "Povprečna hitrost vetra (boja Vida)",
    "Wind gust (buoy Vida)": "Sunek vetra (boja Vida)",
    "Mean wind direction (buoy Vida)": "Povprečna smer vetra (boja Vida)",
    "Photosynthetically active radiation (buoy Vida)": "Fotosintetsko aktivno sevanje (boja Vida)",
    "Dissolved oxygen near the bottom (buoy Vida)": "Raztopljeni kisik pri dnu (boja Vida)",
    "Salinity 3 m below the surface (buoy Vida)": "Slanost 3 m pod gladino (boja Vida)",
    "Sea temperature 3 m below the surface (buoy Vida)": "Temperatura morja 3 m pod gladino (boja Vida)",
    "Sea temperature at the bottom (~22 m; buoy Vida)": "Temperatura morja pri dnu (približno 22 m; boja Vida)",
    "Mean wave height (buoy Vida)": "Povprečna višina valov (boja Vida)",
    "Maximum wave height (buoy Vida)": "Najvišja višina valov (boja Vida)",
    "Mean wave period (buoy Vida)": "Povprečna perioda valov (boja Vida)",
    "Mean wave direction (buoy Vida)": "Povprečna smer valov (boja Vida)",
    # from satellites; the other names of these sources say no more than the quantity does
    "Land surface temperature by day (MODIS)": "Temperatura površja tal podnevi (MODIS)",
    "Land surface temperature by night (MODIS)": "Temperatura površja tal ponoči (MODIS)",
    "Potential evapotranspiration (MODIS)": "Potencialna evapotranspiracija (MODIS)",
    "Evapotranspiration (MODIS)": "Evapotranspiracija (MODIS)",
    "Radar backscatter VH (Sentinel-1)": "Odboj radarja VH (Sentinel-1)",
    "Radar backscatter VV (Sentinel-1)": "Odboj radarja VV (Sentinel-1)",
    "Radar backscatter VH of a land-use patch": "Odboj radarja VH s krpe zemljišča",
    "Radar backscatter VV of a land-use patch": "Odboj radarja VV s krpe zemljišča",
    "NDVI regional mean (Sentinel-2)": "Vegetacijski indeks NDVI, povprečje regije (Sentinel-2)",
    "NDVI regional median (Sentinel-2)": "Vegetacijski indeks NDVI, mediana regije (Sentinel-2)",
    "NDVI regional standard deviation (Sentinel-2)": "Vegetacijski indeks NDVI, standardni odklon v regiji (Sentinel-2)",
    "NDVI regional 10th percentile (Sentinel-2)": "Vegetacijski indeks NDVI, 10. percentil v regiji (Sentinel-2)",
    "NDVI regional 90th percentile (Sentinel-2)": "Vegetacijski indeks NDVI, 90. percentil v regiji (Sentinel-2)",
    "Sea surface temperature (satellite L4 analysis)": "Temperatura morske gladine (iz satelitov)",
    # radiation
    "Ambient gamma dose rate": "Hitrost doze sevanja gama",
    # traffic
    "Cars counted (Telraam)": "Število osebnih vozil (Telraam)",
    "Large vehicles counted (Telraam)": "Število velikih vozil (Telraam)",
    "Cyclists counted (Telraam)": "Število kolesarjev (Telraam)",
    "Pedestrians counted (Telraam)": "Število pešcev (Telraam)",
    "Counted in the dark, kinds not told apart (Telraam)": "Prešteti v temi, brez ločevanja vrst (Telraam)",
    "Cars counted by the hour (Telraam)": "Število osebnih vozil na uro (Telraam)",
    "Large vehicles counted by the hour (Telraam)": "Število velikih vozil na uro (Telraam)",
    "Cyclists counted by the hour (Telraam)": "Število kolesarjev na uro (Telraam)",
    "Pedestrians counted by the hour (Telraam)": "Število pešcev na uro (Telraam)",
    "Counted by the hour in the dark, kinds not told apart (Telraam)": "Prešteti v temi na uro, brez ločevanja vrst (Telraam)",
    "85th-percentile car speed by the hour (Telraam)": "Hitrost, ki je v eni uri ne preseže 85 % vozil (Telraam)",
    "85th-percentile car speed (Telraam)": "Hitrost, ki je ne preseže 85 % vozil (Telraam)",
    "Free docks at a bike-sharing station": "Prosta stojala za izposojo koles",
    "Bikes available at a sharing station": "Razpoložljiva kolesa na postaji za izposojo",
    # electricity
    "Transformer active power": "Delovna moč transformatorja",
    "Transformer reactive power": "Jalova moč transformatorja",
    "Household electricity consumption": "Poraba elektrike v gospodinjstvu",
    "Day-ahead electricity price": "Cena elektrike za dan vnaprej",
    "Net cross-border trading": "Čezmejno trgovanje z elektriko, neto",
    "Net physical exchange (all borders)": "Fizična izmenjava elektrike, neto (vse meje)",
    "Total load": "Skupna obremenitev omrežja",
    "Electricity load (Slovenia)": "Obremenitev omrežja (Slovenija)",
    "imbalance_price: excess": "Cena odstopanj, presežek",
    "imbalance_price: insufficient": "Cena odstopanj, primanjkljaj",
    "Actual offtake from the transmission grid": "Dejanski odjem iz prenosnega omrežja",
    "Actual production on the transmission grid": "Dejanska proizvodnja na prenosnem omrežju",
    "Production of hydro plants on the transmission grid": "Proizvodnja hidroelektrarn na prenosnem omrežju",
    "Production of thermal plants on the transmission grid": "Proizvodnja termoelektrarn na prenosnem omrežju",
    "Production of NEK (Krško nuclear plant, whole plant)": "Proizvodnja NEK (cela elektrarna)",
}
FUELS = {
    "nuclear (Krško)": "jedrska (Krško)", "nuclear": "jedrska", "run-of-river hydro": "pretočne hidroelektrarne",
    "hydro_ror": "pretočne hidroelektrarne", "pumped-storage hydro": "črpalna hidroelektrarna",
    "hydro_pumped": "črpalna hidroelektrarna", "biomass": "biomasa", "lignite (Šoštanj)": "lignit (Šoštanj)",
    "lignite": "lignit", "natural gas": "zemeljski plin", "gas": "zemeljski plin", "waste": "odpadki", "wind": "veter",
    "wind_onshore": "veter", "solar": "sonce", "oil": "nafta", "other renewables": "drugi obnovljivi viri", "other": "drugo",
}  # fmt: skip
COUNTRIES = {
    "Slovenia": "Slovenija", "Austria": "Avstrija", "Croatia": "Hrvaška", "Hungary": "Madžarska", "Italy": "Italija",
    "European Union": "Evropska unija",
}  # fmt: skip
WITH = {"Austria": "z Avstrijo", "Croatia": "s Hrvaško", "Hungary": "z Madžarsko", "Italy": "z Italijo"}
GAS = {
    "Gas in storage": "Plin v skladiščih", "Storage filling level": "Napolnjenost skladišč plina",
    "Gas injection into storage": "Polnjenje skladišč plina", "Gas withdrawal from storage": "Praznjenje skladišč plina",
    "LNG inventory": "Zaloga utekočinjenega plina", "LNG send-out into the grid": "Oddaja utekočinjenega plina v omrežje",
}  # fmt: skip
STACK = {
    "Carbon monoxide": "Ogljikov monoksid", "Nitrogen oxides": "Dušikovi oksidi", "Sulphur dioxide": "Žveplov dioksid",
    "Dust": "Prah",
}  # fmt: skip
TOWARDS = {"East": "vzhodu", "North": "severu"}
WAY = {"entry": "vstop", "exit": "izstop"}


# The fuels of goriva.si by their code, in the order in which people look for them: the word in English, and in Slovenian
# what follows "Cena" and what stands alone. A code that is not here is told as it is.
PETROL: dict[str, tuple[str, str, str]] = {
    "95": ("95", "goriva 95", "95"),
    "98": ("98", "goriva 98", "98"),
    "100": ("100", "goriva 100", "100"),
    "dizel": ("diesel", "goriva dizel", "dizel"),
    "dizel-premium": ("diesel premium", "goriva dizel premium", "dizel premium"),
    "hvo": ("HVO", "goriva HVO", "HVO"),
    "KOEL": ("heating oil", "kurilnega olja", "kurilno olje"),
    "avtoplin-lpg": ("LPG", "avtoplina (LPG)", "avtoplin (LPG)"),
    "cng": ("CNG", "stisnjenega zemeljskega plina (CNG)", "stisnjen zemeljski plin (CNG)"),
    "lng": ("LNG", "utekočinjenega zemeljskega plina (LNG)", "utekočinjen zemeljski plin (LNG)"),
}
_PETROL = {en: (of, alone) for en, of, alone in PETROL.values()}
_TAX = {"with_tax": "with", "wo_tax": "without"}
_TAXES = {"with": "z davki", "without": "brez davkov"}
# quantities whose own name leaves open what a series is of: there the name of the series is always told
SAYS_LITTLE = frozenset({"fuel_price", "reporting_stations"})


def fuel_series(key: str, variable: str) -> str | None:
    """The English name of a series of fuel prices, with the fuel in it. The median of the country has the variable of
    the stations, and the Oil Bulletin has one variable for all fuels: only the key tells those."""
    if m := re.fullmatch(r"wob:[^:]+:([^:]+):(with_tax|wo_tax)", key):
        return f"Fuel price, {_fuel(m[1])}, {_TAX[m[2]]} taxes (EU Oil Bulletin)"
    if m := re.fullmatch(r"n_stations_(.+)", variable):
        return f"Petrol stations with a price, {_fuel(m[1])}"
    if m := re.fullmatch(r"price_(.+)", variable):
        if ":median:" in key:
            return f"Median fuel price in Slovenia, {_fuel(m[1])}"
        # a station has each fuel twice: as read last (``:snapshot``), and one price for each day since 2019 at the earliest
        by_day = re.fullmatch(r"goriva:[^:]+:[^:]+", key)
        return f"Fuel price, {_fuel(m[1])}{', by day' if by_day else ''}"
    return None


def fuel_variable(variable: str) -> str | None:
    """What a variable of the fuel prices is called where its series have several names."""
    if tax := _TAX.get(variable.removeprefix("price_")):
        return f"Fuel price {tax} taxes (EU Oil Bulletin)"
    return fuel_series("", variable)


def fuel_rank(variable: str | None) -> tuple[int, str]:
    """The place of a fuel in a list of the prices of one station."""
    code = (variable or "").removeprefix("price_")
    return (list(PETROL).index(code) if code in PETROL else len(PETROL), code)


def _fuel(code: str) -> str:
    return PETROL[code][0] if code in PETROL else code


def _price(word: str) -> str:
    return f"Cena {_PETROL[word][0] if word in _PETROL else f'goriva {word}'}"


def _border(what: str) -> Callable[[re.Match[str]], str]:
    return lambda m: f"{what} {m[1].upper()}→{m[2].upper()}"


# Names built from parts. A part that is in none of the tables leaves the name as it is
_BUILT: tuple[tuple[str, Callable[[re.Match[str]], str]], ...] = (
    (r"(.+) in the flue gas, (TE Šoštanj \d)", lambda m: f"{STACK[m[1]]} v dimnih plinih, {m[2]}"),
    (
        r"Fuel price, (.+), (with|without) taxes \(EU Oil Bulletin\)",
        lambda m: f"{_price(m[1])} {_TAXES[m[2]]} (naftni bilten EU)",
    ),
    (
        r"Fuel price (with|without) taxes \(EU Oil Bulletin\)",
        lambda m: f"Cena goriva {_TAXES[m[1]]} (naftni bilten EU)",
    ),
    (r"Fuel price, (.+), by day", lambda m: f"{_price(m[1])}, po dnevih"),
    (r"Fuel price, (.+)", lambda m: _price(m[1])),
    (r"Median fuel price in Slovenia, (.+)", lambda m: f"{_price(m[1])}, mediana v Sloveniji"),
    (
        r"Petrol stations with a price, (.+)",
        lambda m: f"Število črpalk s ceno, {_PETROL[m[1]][1] if m[1] in _PETROL else m[1]}",
    ),
    (r"Net physical exchange with (.+)", lambda m: f"Fizična izmenjava elektrike {WITH[m[1]]}, neto"),
    (r"Generation: (.+)", lambda m: f"Proizvodnja elektrike: {FUELS[m[1]]}"),
    (r"Generation per type \((.+)\)", lambda m: f"Proizvodnja elektrike: {FUELS[m[1]]}"),
    (r"Scheduled commercial exchange \(sched_(\w\w)_to_(\w\w)\)", _border("Napovedana komercialna izmenjava")),
    (r"Cross-border physical flow \(flow_(\w\w)_to_(\w\w)\)", _border("Čezmejni fizični pretok")),
    (r"Natural gas flow at (.+) \((entry|exit)\)", lambda m: f"Pretok zemeljskega plina, {m[1]} ({WAY[m[2]]})"),
    (
        r"(East|North)ward sea current component at depth \(ADCP; buoy Vida\)",
        lambda m: f"Morski tok proti {TOWARDS[m[1]]} v globini (boja Vida)",
    ),
    (
        r"(East|North)ward sea current component (\d+) m below the surface \(ADCP; buoy Vida\)",
        lambda m: f"Morski tok proti {TOWARDS[m[1]]} {m[2]} m pod gladino (boja Vida)",
    ),
    (r"Soil temperature at (\d+) cm", lambda m: f"Temperatura tal na globini {m[1]} cm"),
    (r"Soil moisture at (\d+) cm", lambda m: f"Vlažnost tal na globini {m[1]} cm"),
    (r"([^,]+), ([^,]+)", lambda m: f"{GAS[m[1]]}, {COUNTRIES[m[2]]}"),
)


@functools.cache
def slovenian(name: str) -> str | None:
    """The Slovenian for a series' own name, None where there is none."""
    if name in SLOVENIAN:
        return SLOVENIAN[name]
    for pattern, build in _BUILT:
        if m := re.fullmatch(pattern, name):
            try:
                return build(m)
            except KeyError:
                return None
    return None


def in_language(name: str | None, lang: str) -> str | None:
    return slovenian(name) or name if name and lang == "sl" else name


def place_in_language(name: str | None, lang: str) -> str | None:
    """Of the places only the countries have a name of their own in Slovenian."""
    return COUNTRIES.get(name, name) if name and lang == "sl" else name
