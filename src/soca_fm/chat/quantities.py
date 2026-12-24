"""What people call a quantity (D-205): "temperature", "dež", "PM 10" -> the code of the registry.

``match`` compares with the code, the names in both languages and the words below. It gives the codes in the order in which
they fit; a list with more than one, when the text did not name one of them outright, is a question back to who asked.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# phrases that mean just this quantity when nothing more is said; Slovenian and English
SAID = {
    "air_temperature": "temperature, temperatura, temperature zraka, temp, how warm, warm, hot, heat, cold, toplo, vroče, "
                       "vročina, mraz, hladno, toplota",
    "precipitation": "rain, rainfall, dež, dežja, padavin, padavine, deževje, nalivi, precip",
    "discharge": "flow, river flow, streamflow, river discharge, pretok, pretok reke, pretoka, vodni pretok",
    "water_level": "river level, level of the river, vodostaj, vodostaja, gladina reke, višina vode, water height",
    "water_temperature": "river temperature, temperatura reke, temperatura vode",
    "relative_humidity": "humidity, air humidity, vlaga, vlažnost, vlažnost zraka, vlaga zraka, vlage",
    "dew_point": "dew points, dew point temperature, dewpoint, temperatura rosišča, temperature rosišča, točka rosišča",
    "wind_speed": "wind, veter, vetra, hitrost vetra, burja, bora",
    "air_pressure": "pressure, barometric pressure, tlak, zračni tlak",
    "snow_depth": "snow, sneg, snega, snežna odeja, višina snega, depth of snow",
    "pm10": "pm10, pm 10, dust particles, particulate matter, particles, delci, prašni delci, trdni delci",
    "pm2_5": "pm2.5, pm 2.5, pm25, fine particles, drobni delci",
    "o3": "ozone, ozon, ozona",
    "no2": "nitrogen dioxide, dušikov dioksid, no2",
    "solar_irradiance": "sun, solar radiation, sunlight, sonce, sončno sevanje, sevanje sonca, irradiance",
    "sunshine_duration": "hours of sunshine, sunshine, ure sonca, trajanje sonca",
    "traffic_flow": "traffic, traffic counts, traffic count, cars, vehicles, promet, števec prometa, štetje prometa, vozila, "
                    "avtomobili",
    "vehicle_speed": "speed of vehicles, speed of traffic, hitrost prometa",
    "groundwater_level": "groundwater, podzemna voda, podtalnica, gladina podtalnice",
    "sea_level": "tide, plima, gladina morja, višina morja",
    "sea_temperature": "temperature of the sea, temperatura morja",
    "wave_height": "waves, valovi",
    "dose_rate": "radioactivity, radiation, radioaktivnost, sevanje, gama sevanje",
    "electric_load": "electricity consumption, power consumption, poraba elektrike, poraba električne energije",
    "electricity_price": "price of electricity, power price, cena elektrike",
    "fuel_price": "price of petrol, price of diesel, petrol, diesel, cena bencina, cena dizla, bencin, dizel",
    "soil_moisture": "moisture of soil, vlažnost tal, vlaga v tleh",
    "bikes_available": "bikes, kolesa, izposoja koles",
}  # fmt: skip
_PHRASES = {code: {" ".join(p.split()) for p in said.split(",")} for code, said in SAID.items()}


# words that say how or when, not what: "izmerjena rosišča" are dew points
_BESIDE = re.compile(r"\b(?:izmerjen|merjen|trenutn|zdajšnj|najnovejš|measured|current|newest|latest)\w*\s*")

ALSO = {"traffic_flow": ("daily_traffic",)}  # what people mean too, when they ask which sources there are


def plain(text: str) -> str:
    """In small letters, single spaces and with the dot in PM2.5."""
    return " ".join(re.sub(r"(?<=\d),(?=\d)", ".", text.casefold()).replace("_", " ").split())


def stem(word: str) -> str:
    """A word without the end that Slovenian changes: temperatura, temperature, temperaturo."""
    return word[:-2] if len(word) > 6 else word[:-1] if len(word) > 4 else word


def alike(text: str, among: str) -> bool:
    """Every word of ``text`` begins a word of ``among``, but for their endings."""
    there = re.findall(r"\w+", among.casefold())
    words = re.findall(r"\w+", text.casefold())
    return bool(words) and all(any(t.startswith(stem(w)) for t in there) for w in words)


def match(text: str, known: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The codes that ``text`` can mean; one alone is meant outright. ``known``: {code: {name_en, name_sl}}."""
    said = plain(text)
    said = _BESIDE.sub("", said).strip() or said
    for code, row in known.items():
        if said in (plain(code), plain(str(row["name_en"] or "")), plain(str(row["name_sl"] or ""))):
            return [code]
    outright = [code for code, phrases in _PHRASES.items() if said in phrases and code in known]
    if outright:
        return outright[:1]
    near = [
        code
        for code, row in known.items()
        if alike(said, " ".join([plain(code), str(row["name_en"]), str(row["name_sl"]), *_PHRASES.get(code, ())]))
    ]
    return sorted(near, key=lambda c: (c not in SAID, len(c), c))
