"""One reading of ``series.jsonl``: a record in any of today's dialects becomes fixed fields.

    normalise(source, record) -> NormalRecord

Everything is table-driven: the names a concept goes by, the spellings of units, and per source
what its places are, where its times come from and which backend holds its values. A rule that
holds for one source only is written here with the source's name, not hidden in a condition.

Nothing here talks to the database or reads a file besides the semantic table.
"""

from __future__ import annotations

import dataclasses
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from soca_fm import semantics
from soca_fm.ingest import meta as ingest_meta
from soca_fm.ingest import pc_fvg, river_quality
from soca_fm.registry import names
from soca_fm.registry.series_names import fuel_series

# ------------------------------------------------------------------ names of the same concept
STATION_KEYS = (
    "station_id",
    "station",
    "site",
    "point_id",
    "zone",
    "sampling_point",
    "station_pk",
    "meter",
    "point_key",
)
NAME_KEYS = ("station_name", "name", "site_name", "point_name", "zone_name", "region_name", "label")

# ------------------------------------------------------------------ units
# spelling in the files or in the semantic table -> the one spelling (UCUM where it has one;
# counted things in braces, as UCUM annotations)
UNIT_SPELLINGS = {
    "°C": "Cel",
    "C": "Cel",
    "degrees_C": "Cel",
    "degC": "Cel",
    "kelvin": "K",
    "µg/m3": "ug/m3",
    "μg/m3": "ug/m3",
    "µS/cm": "uS/cm",
    "°": "deg",
    "degree": "deg",
    "degrees": "deg",
    "deg (from)": "deg",
    "fraction": "1",
    "count": "{count}",
    "bool": "{bool}",
    "0/1": "{bool}",
    "0.1 %": "[ppth]",
    "m a.s.l.": "m",
    "m of water equivalent": "m",
    "m²/m²": "m2/m2",
    "mol/m²": "mol/m2",
    "kg/m²/8d": "kg/m2/(8.d)",
    "kgC/m²/8d": "kg{C}/m2/(8.d)",
    "MJ/m2/day": "MJ/m2/d",
    "MJ/m^2/day": "MJ/m2/d",
    "mm/day": "mm/d",
    "µmol m-2 s-1": "umol/m2/s",
    "vehicles/day": "{vehicles}/d",
    "vehicles/h": "{vehicles}/h",
    "vehicles/interval": "{vehicles}",
    "bicycles/day": "{bicycles}/d",
    "bicycles/interval": "{bicycles}",
    "persons/interval": "{persons}",
    "people/day": "{persons}/d",
    "incidents/day": "{incidents}/d",
    "incidents/h": "{incidents}/h",
    "samples/week": "{samples}/wk",
    "consultations per 100000 people per week": "{consultations}/(100000.wk)",
    "accidents/day": "{accidents}/d",
    "interventions/day": "{interventions}/d",
    "flashes/10min": "{flashes}/(10.min)",
    "grains/m3": "{grains}/m3",
    "events": "{events}",
    "sales": "{sales}",
    "permits": "{permits}",
    "stations": "{stations}",
    "days": "d",
    "EUR/day": "EUR/d",
    "MWh/day": "MWh/d",
    "M": "{M}",
    "ML": "{ML}",
    "PSU": "{PSU}",
    "NTU": "{NTU}",
    "dB(A)": "dB{A}",
    "CFU/100mL": "{CFU}/(100.mL)",
    "samples": "{samples}",
}
_PLAIN = [
    "1",
    "km2",
    "%",
    "s",
    "h",
    "d",
    "m",
    "cm",
    "mm",
    "km",
    "m/s",
    "km/h",
    "cm/s",
    "m3/s",
    "m3",
    "m3/m3",
    "kg/s",
    "g/m3",
    "mg/m3",
    "mg/L",
    "ug/L",
    "hPa",
    "Pa",
    "kPa",
    "K",
    "dB",
    "W",
    "kW",
    "MW",
    "GW",
    "Wh",
    "kWh",
    "MWh",
    "GWh",
    "TWh",
    "W/m2",
    "Wh/m2",
    "J/m2",
    "V",
    "A",
    "mA",
    "mV",
    "varh",
    "kvarh",
    "kvar",
    "nSv/h",
    "mm/h",
    "EUR",
    "EUR/L",
    "EUR/m2",
    "EUR/kg",
    "EUR/MWh",
    "EUR/MW",
    "GWh/d",
    "kWh/d",
]
UNITS = frozenset(UNIT_SPELLINGS.values()) | frozenset(_PLAIN)  # the vocabulary


def unit(spelling: Any) -> tuple[str | None, bool]:
    """(the one spelling, known). An unknown spelling is kept as it is and reported as not known."""
    s = str(spelling or "").strip()
    if not s or s == "None":
        return None, True
    s = UNIT_SPELLINGS.get(s, s)
    return s, s in UNITS


# ------------------------------------------------------------------ names
_SUFFIX = re.compile(r"\s+-\s+(reka|potok|jezero|morje)$")


def norm_name(s: Any) -> str:
    """A name for comparing: lower case, no diacritics, no punctuation, no " - reka" ending.

    The two older versions (``arso_hydro._norm_name``: lower case without spaces;
    ``atena._norm_name``: upper case, letters and digits only, brand names removed) differ in what
    they keep; this one folds č, š, ž as well, because the EEA writes "Bezigrad" for "Bežigrad"."""
    s = _SUFFIX.sub("", str(s or "").strip().lower())
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def slug(s: Any) -> str:
    return norm_name(s).replace(" ", "_")


# ------------------------------------------------------------------ per source: time, backend, authority
# Daily (and longer) values of these sources carry the local calendar day at 00:00 UTC (D-004,
# CURRENT_ARCHITECTURE 8.5). arso_potresi and seismic count UTC days; entsog and gie label the gas day.
LOCAL_DAY = frozenset(
    {
        "arso_hydro",
        "arso_live",
        "arso_meteo",
        "goriva",
        "police_accidents",
        "sos112",
        "calendar",
        "traffic",
        "eobs",
        "nasa_power",
        "published",
        "sistat",
        "eurostat",
        "erviss",
    }
)
# The feed has no time of its own: the collecting machine's clock is the time stamp (8.4).
FETCH_TIME_DATASETS = {"nap": frozenset({"ev", "events", "events_tisa", "roadworks"})}
FETCH_TIME_PREFIXES = {"plants_live": ("dem:",)}

LAKE = frozenset(  # plan 07 owns this list
    {
        "copernicus_cds",
        "open_meteo",
        "cmems",
        "eobs",
        "nasa_power",
        "gee",
        "cdse_stats",
        "eo_sites",
        "sistat",
        "eurostat",
        "published",
        "modis_ornl",
    }
)
FORECAST_SOURCES = frozenset({"ecmwf_opendata"})

# Measured by the authority responsible for the quantity: these may raise alerts
# (replaces the column alert_sources of thresholds.csv). For nap only the road-weather feeds.
OFFICIAL = {
    "arso_hydro": None,
    "arso_live": None,
    "arso_meteo": None,
    "arso_potresi": None,
    "eea_aq": None,
    "radioaktivnost": None,
    "eles": None,
    "eles_slovenija": None,
    "nap": frozenset({"weather_dars", "weather_drsi1", "weather_drsi2", "wind"}),
}

# Sources whose points may lie outside 44-48 N, 12-18 E.
FOREIGN_POINTS = frozenset({"entsoe", "entsog", "gie", "ecmwf_opendata", "jao"})
BOX = (44.0, 48.0, 12.0, 18.0)  # lat min, lat max, lon min, lon max

# What a source's values are when its metadata does not say: mean, sum or count over the period.
STATISTIC = {
    "eles": "mean",
    "eles_slovenija": "mean",
    "energy_charts": "mean",
    "entsoe": "mean",
    "borzen": "mean",
    "jao": "mean",
    "elektro_ljubljana": "sum",
    "entsog": "sum",
    "sos112": "count",
    "police_accidents": "count",
    "seismic": "count",
    "arso_potresi": "count",
    "lightning": "count",
    "traffic": "mean",
    "eobs": "mean",
    "nasa_power": "mean",
}
_STAT_WORDS = {
    "mean": "mean",
    "avg": "mean",
    "sum": "sum",
    "min": "min",
    "max": "max",
    "max1h": "max",
    "max8h": "max",
    "count": "count",
    "median": "median",
    "p50": "median",
    "instant": "instant",
    "stDev": "stdev",
    "p10": "p10",
    "p90": "p90",
    "sampleCount": "count",
    "noDataCount": "count",
}
_ARSO_METEO_STAT = {
    "tmax": "max",
    "t2mmax": "max",
    "veter_max_hitrost": "max",
    "tmin": "min",
    "t2mmin": "min",
    "padavine": "sum",
    "padavine_klima": "sum",
    "trajanje_so": "sum",
    "sneg_novi": "sum",
    "t2m_termin": "instant",
    "rh_termin": "instant",
    "sneg_skupni": "instant",
}

# Old and new name of the same variable at one station: both stay as series (keys are never
# renamed); the old one points at the new one in meta.same_as when that key exists.
SAME_VARIABLE = {
    ("arso_hydro", "gladina_morja_[cm]"): "water_level_cm",
    ("arso_hydro", "temperatura_morja_[°c]"): "water_temp_c",
    ("arso_hydro", "spec._elekt._prevod._vode"): "specifična_električna_prevodnost_vode",
    ("arso_hydro", "transport_suspend._materiala"): "transport_suspendiranega_materiala",
    ("arso_hydro", "vsebnost_suspend._materiala"): "vsebnost_suspendiranega_materiala",
}
# A gauge in the sea measures sea level and sea temperature, whatever the column is called.
_SEA = {"water_level": "sea_level", "water_temperature": "sea_temperature"}


# ------------------------------------------------------------------ places
@dataclass(frozen=True)
class Place:
    """Where a series is measured, as its provider names it."""

    type: str  # entity_type.code
    scheme: str  # the provider's identifier space, not the source
    code: str
    name: str
    kind: str | None = None  # subtype of a monitoring station: meteo, hydro, groundwater, air_quality, ...
    lat: float | None = None
    lon: float | None = None
    geom_quality: str = "unknown"
    elevation: float | None = None
    access_class: str | None = None  # only when the place itself has one; else ``entities.Cluster.access`` decides
    attrs: tuple[tuple[str, Any], ...] = ()
    # The provider gives no name, only a code. ``name`` is then made of words and the code, and a thing with a
    # position is called after the settlement it stands in (``entities.apply``). Also a name that gives way to any other.
    nameless: bool = False
    source: str | None = None  # whose series stands here (``normalise`` and ``from_key`` fill it in)

    @property
    def xref(self) -> tuple[str, str]:
        return (self.scheme, self.code)


@dataclass
class NormalRecord:
    key: str
    source: str
    variable: str
    quantity_code: str | None
    unit: str | None
    statistic: str
    period: str | None
    time_label: str
    time_source: str
    kind: str
    official: bool
    backend: str
    place: Place | None
    needs_review: bool
    review: list[str] = field(default_factory=list)  # why
    meta: dict[str, Any] = field(default_factory=dict)  # goes to series.meta


def _number(x: Any) -> float | None:
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(str(x).replace(",", ".")) if isinstance(x, str) else float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def clean(value: Any) -> Any:
    """A record as JSON can hold it: NaN and infinities (the files have them) become null."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def position(source: str, m: dict[str, Any]) -> tuple[float | None, float | None, str, str | None]:
    """(lat, lon, geom_quality, problem). A position outside the box is refused, not repaired."""
    lat, lon = _number(m.get("lat")), _number(m.get("lon"))
    if lat is None or lon is None:
        return None, None, "unknown", None
    if source not in FOREIGN_POINTS and not (BOX[0] <= lat <= BOX[1] and BOX[2] <= lon <= BOX[3]):
        return None, None, "unknown", f"position {lat}, {lon} is outside Slovenia"
    how = str(m.get("coord_source") or m.get("coords_note") or "").lower()
    if how.startswith("approximate (settlement)"):
        quality = "settlement"
    elif how.startswith("approximate") or m.get("approx"):
        quality = "approximate"
    else:
        quality = "exact"
    return lat, lon, quality, None


def station_code(m: dict[str, Any]) -> str | None:
    v = next((m[k] for k in STATION_KEYS if m.get(k) not in (None, "")), None)
    return None if v is None else str(v)


def station_name(m: dict[str, Any]) -> str | None:
    return next((str(m[k]) for k in NAME_KEYS if m.get(k)), None)


_COUNTRIES = {
    "SI": "Slovenia",
    "AT": "Austria",
    "HR": "Croatia",
    "HU": "Hungary",
    "IT": "Italy",
    "EU": "European Union",
}
# The travel time of a road section is there only when a car happened to drive over it: single readings, not a
# time series (the owner, 2026-12-22, D-126). They are kept as rows of ``series`` but never counted or listed as such.
ROAD_READINGS = "nap:fcd:"
READING = "reading"
_NUTS3 = re.compile(r"^SI0\d\d$")
_NAP_PLACES = {
    "weather_dars": ("monitoring_station", "road_weather"),
    "weather_drsi1": ("monitoring_station", "road_weather"),
    "weather_drsi2": ("monitoring_station", "road_weather"),
    "wind": ("monitoring_station", "road_weather"),
    "fcd": ("road_segment", None),
    "traveltimes": ("road_segment", None),
    "ev": ("charging_site", None),
    "parking": ("car_park", None),
    "truckparking": ("car_park", None),
}
# What a thing is called while nothing better is known than its number: never by the code of the feed alone.
_NAP_WORDS = {
    "weather_dars": "Road weather station",
    "weather_drsi1": "Road weather station",
    "weather_drsi2": "Road weather station",
    "wind": "Wind station",
    "fcd": "Road section",
    "traveltimes": "Road section",
    "ev": "Charging site",
    "parking": "Car park",
    "truckparking": "Truck park",
}
# Stations 1 to 36 of BicikeLJ where they stand today (feed of 2026-12-22): lat, lon. The crawl of 2014 has the same
# numbers; a station of 2014 is today's when it also stood within BICIKELJ_SAME metres.
BICIKELJ_SAME = 150
_BICIKELJ = {
    "1": (46.0514, 14.5065),
    "2": (46.0511, 14.5072),
    "3": (46.0504, 14.5046),
    "4": (46.0524, 14.5033),
    "5": (46.0465, 14.5051),
    "6": (46.0457, 14.5062),
    "7": (46.0542, 14.5071),
    "8": (46.0568, 14.5055),
    "9": (46.0574, 14.5103),
    "10": (46.0576, 14.5143),
    "11": (46.0600, 14.5130),
    "12": (46.0636, 14.5131),
    "13": (46.0476, 14.4957),
    "14": (46.0464, 14.5013),
    "15": (46.0499, 14.5163),
    "16": (46.0526, 14.5193),
    "17": (46.0531, 14.5135),
    "18": (46.0446, 14.4867),
    "19": (46.0595, 14.4982),
    "20": (46.0634, 14.4946),
    "21": (46.0693, 14.4897),
    "22": (46.0402, 14.5120),
    "23": (46.0408, 14.4995),
    "24": (46.0544, 14.5298),
    "25": (46.0558, 14.5342),
    "26": (46.0514, 14.4927),
    "27": (46.0651, 14.5091),
    "28": (46.0694, 14.5105),
    "29": (46.0742, 14.5111),
    "30": (46.0759, 14.5201),
    "31": (46.0826, 14.5202),
    "32": (46.0334, 14.4825),
    "33": (46.0871, 14.4754),
    "34": (46.0688, 14.5463),
    "35": (46.0653, 14.5440),
    "36": (46.0631, 14.5479),
}
_PLANTS = {"krsko": ("monitoring_station", "meteo"), "sava_nek": ("monitoring_station", "hydro")}
_POINT_SOURCES = {  # model points: the towns and grid points of ingest/geo.py share one scheme
    "copernicus_cds": "point",
    "eobs": "point",
    "nasa_power": "point",
    "open_meteo": "point",
    "cmems": "cmems_point",
}


def country(code: str) -> Place:
    code = code.upper()
    return Place("country", "iso3166", code, _COUNTRIES.get(code, code))


def region_place(region: str | None, name: str | None = None) -> Place | None:
    """The administrative entity a series without a station belongs to."""
    r = str(region or "").strip()
    if not r:
        return None
    if _NUTS3.match(r):
        return Place("statistical_region", "nuts", r, name or r)
    if r.upper() in _COUNTRIES:
        return country(r)
    if r in ("Slovenia", "Slovenija"):
        return country("SI")
    if r.upper() == "IT_NORD":
        return Place("bidding_zone", "bidding_zone", "IT_NORD", "Italy North")
    return None


def _bicikelj_today(number: str, lat: float | None, lon: float | None) -> bool:
    """Whether a station of the crawl of 2014 is the one that has its number today."""
    today = _BICIKELJ.get(number)
    if today is None or lat is None or lon is None:
        return False
    north, east = (lat - today[0]) * 111_200, (lon - today[1]) * 111_200 * math.cos(math.radians(lat))
    return math.hypot(north, east) <= BICIKELJ_SAME


def place_of(source: str, m: dict[str, Any]) -> tuple[Place | None, str | None]:
    """(place, problem) of one record. ``scheme`` is the provider's identifier space: an ARSO river
    gauge is ``arso_hydro`` whether the archive, the live feed or the 2020 crawl reports it."""
    code, name = station_code(m), station_name(m)
    lat, lon, quality, problem = position(source, m)
    elev = _number(m.get("elevation"))
    dataset, domain = str(m.get("dataset") or ""), str(m.get("domain") or "")
    key = str(m.get("series_id") or "")

    def at(
        type_: str,
        scheme: str,
        code_: Any,
        name_: str | None = None,
        kind: str | None = None,
        access: str | None = None,
        nameless: bool = False,
        **attrs: Any,
    ) -> tuple[Place | None, str | None]:
        nm = name_ or name or str(code_)
        if type_ == "grid_point" and _NUTS3.match(nm):  # the code of its region where a name would be
            where = f"{lat:.2f} N {lon:.2f} E" if lat is not None and lon is not None else str(code_)
            nm, nameless = f"Grid point {where}", True
        a = tuple(sorted((k, v) for k, v in attrs.items() if v not in (None, "")))
        return Place(type_, scheme, str(code_), nm, kind, lat, lon, quality, elev, access, a, nameless), problem

    amp2020 = source == "atena" and dataset.startswith("arso_amp_2020")  # the crawl of ARSO's station pages (D-026)
    if (source in ("arso_hydro", "arso_live") and (source == "arso_hydro" or domain == "hydro") and code) or amp2020:
        sea = "morje" in str(m.get("water_body") or "").lower()
        ground = m.get("kind") == "ground" or ":ground:" in key
        kind = "sea" if sea else "groundwater" if ground else "hydro"
        if not amp2020:
            return at("monitoring_station", "arso_hydro", code, kind=kind, water_body=m.get("water_body"))
        if m.get("arso_sifra") not in (None, ""):
            return at("monitoring_station", "arso_hydro", m["arso_sifra"], kind=kind, water_body=m.get("water_body"))
        if code:  # four wells whose ARSO code is not known keep a code of the crawl
            return at("monitoring_station", "atena_amp", code, kind=kind, water_body=m.get("water_body"))
    if source == "arso_live" and code:
        if domain == "aq":
            return at("monitoring_station", "arso_aq", code, kind="air_quality")
        return at("monitoring_station", "arso_live_meteo", code, kind="meteo")
    if source == "arso_meteo" and code:
        return at("monitoring_station", "arso_meteo", code, kind="meteo", station_type=m.get("station_type"))
    if source == "eea_aq" and m.get("station_code"):
        return at(
            "monitoring_station",
            "eea_station",
            m["station_code"],
            name_=name or f"Air quality station {m['station_code']}",
            kind="air_quality",
            nameless=name is None,
            station_type=m.get("station_type"),
        )
    if source == "nib_buoy" and code:
        return at("monitoring_station", "nib_buoy", code, kind="sea", operator=m.get("operator"))
    if source == "radioaktivnost" and code:
        return at("monitoring_station", "radioaktivnost", code, kind="radiation")
    if source == "pc_fvg" and code:
        at_sea = m.get("kind") == "sea" or str(code) in {str(i) for i in pc_fvg.COAST}
        kind = "sea" if at_sea else "meteo" if m.get("kind") == "meteo" else "hydro"
        return at("monitoring_station", "pc_fvg", code, kind=kind, country="IT", water_body=m.get("river"))
    if source == "ehyd" and code:
        return at("monitoring_station", "ehyd", code, kind="hydro", country="AT", water_body=m.get("river"))
    if source == "dhmz" and code:  # (D-224)
        return at("monitoring_station", "dhmz", code, kind="meteo", country="HR", operator="DHMZ")
    if source == "styria_hydro" and code:  # (D-226)
        return at("monitoring_station", "styria_hydro", code, kind="groundwater", country="AT")
    if source == "bike_share" and code:
        return at("bike_station", "bike_share", code, system=m.get("system"), docks=m.get("docks_total"),
                  country=m.get("country") if m.get("country") != "SI" else None)  # fmt: skip
    if source == "gorenjska_bike" and code:  # nothing without a login (D-229)
        return at("bike_station", "gorenjska_bike", code, system="GORENJSKA.BIKE", docks=m.get("docks_total"),
                  access="restricted")  # fmt: skip
    if source == "eimv" and code:
        water = "Paka" if code == "YY" else None  # nothing of EIMV without a login (D-208)
        return at("monitoring_station", "eimv", code, kind="hydro" if water else "air_quality", access="restricted",
                  operator="EIMV", water_body=water)  # fmt: skip
    if source == "sora_quality" and code:  # beside ARSO's gauge Zminec, not with it; nothing without a login (D-232)
        return at("monitoring_station", "sora_quality", code, kind="hydro", access="restricted",
                  water_body=m.get("river"))  # fmt: skip
    if source == "hrastnica" and code:  # no position known: it belongs to the municipality it names (D-239)
        return at("monitoring_station", "hrastnica", code, kind="hydro", access="restricted",
                  water_body=m.get("river"), municipality=m.get("municipality"))  # fmt: skip
    if (
        source == "nova_gorica_traffic" and code
    ):  # the counters of published:telraam_nova_gorica: one place, public if that set has it
        return at("traffic_counter", "telraam", code)
    if source == "airport_reports" and m.get("arso_station"):  # the airport where ARSO's station stands (D-217)
        return at("monitoring_station", "arso_live_meteo", m["arso_station"], kind="meteo")
    if source == "maribor_air" and code:  # beside ARSO's old weather station of Tezno, not with it (D-213)
        return at("monitoring_station", "maribor_air", code, kind="air_quality", access="restricted", operator="NLZOH")
    if source == "ovf_soil" and code:  # nothing without a login (D-225)
        return at(
            "monitoring_station", "ovf_soil", code, kind="meteo", country="HU", access="restricted", operator="OVF"
        )
    if source == "siwn" and code:  # amateur stations, as those of posocje (D-222)
        operator = "Slovenia Weather Network"
        return at("monitoring_station", "siwn", code, kind="meteo", access="restricted", operator=operator)
    if source == "posocje" and code:  # amateur stations, beside ARSO's; nothing without a login (D-221)
        return at("monitoring_station", "posocje", code, kind="meteo", access="restricted", operator="Vreme v Posočju")
    if source == "sensware" and code:  # stations of towns, not of the official network; nothing without a login (D-220)
        return at("monitoring_station", "sensware", code, kind=m.get("station_kind"), access="restricted",
                  operator="Alfa Proxima")  # fmt: skip
    if source == "port_koper" and code:  # no positions published; nothing without a login (D-211)
        kind = str(code).split("_")[0]  # noise or dust: dust of no stated kind is no air quality station
        return at("monitoring_station", "port_koper", code, kind=kind, access="restricted", operator="Luka Koper")
    if source == "lpt_parking" and code:
        # nothing of LPT without a login (D-152); its number of spaces stays with the series, which need a grant
        return at("car_park", "lpt_parking", code, access="restricted", operator="LPT")
    if source == "geosphere" and code:
        return at("monitoring_station", "geosphere", code, kind="meteo", country="AT")
    if source == "sensor_community" and code:
        return at("monitoring_station", "sensor_community", code, kind="citizen")
    if source == "nap":
        if dataset in _NAP_PLACES and code:
            type_, nap_kind = _NAP_PLACES[dataset]
            if dataset == "ev" and code == "SI":  # the sum of all sites
                name = "All charging sites in Slovenia"
            # the lines of all road sections are a table of NAP, which has no public licence (D-108)
            # its stations, car parks and charging sites stay public, though its series are not
            access = "restricted" if dataset == "fcd" else "public"
            # DARS and DRSI number their stations independently: one scheme per feed, never merged
            return at(type_, f"nap_{dataset}", code, name_=name or f"{_NAP_WORDS[dataset]} {code}", kind=nap_kind,
                      access=access, nameless=name is None)  # fmt: skip
        return country("SI"), problem
    if source == "traffic" and code:
        return at("traffic_counter", "drsi_counter", code, road=m.get("road"), section=m.get("section"))
    if source == "atena":
        if dataset == "drsc_counters" and code:
            return at("traffic_counter", "nap_counter", code.removeprefix("counter-"), road=m.get("road"))
        if dataset == "bicikelj" and code:
            number = code.removeprefix("bicikelj-")
            if _bicikelj_today(number, lat, lon):
                return at("bike_station", "bike_share", f"bicikelj:{number}", system="BicikeLJ")
            return at("bike_station", "atena_bicikelj", number, system="BicikeLJ")
        if dataset == "miren_lamps" and code:
            return at("street_light", "atena_lamp", code.removeprefix("miren_lamp-"), access="internal")
    if source == "goriva":
        if m.get("station_id") not in (None, ""):
            return at("fuel_station", "goriva", m["station_id"], franchise=m.get("franchise"))
        return country("SI"), problem
    if source == "plants_live" and code:
        type_, plant_kind = _PLANTS.get(code, ("power_plant", None))
        return at(type_, "plants_live", code, kind=plant_kind)
    if source == "entsog" and code:
        return at("gas_point", "entsog", code, point_type=m.get("point_type"), operator=m.get("operator"))
    if source == "eo_sites" and code:
        return at("land_patch", "eo_site", code, land_cover=m.get("land_cover"), area_ha=m.get("area_ha"))
    if source in _POINT_SOURCES and code:
        return at("grid_point", _POINT_SOURCES[source], code)
    if source == "gee" and m.get("zone"):
        if m.get("zone_type") == "town":
            return at("grid_point", "point", m["zone"])
        return region_place(m["zone"], m.get("zone_name")), problem
    if source == "sunseed":
        if dataset == "smart meters" and m.get("meter") not in (None, ""):
            return at(
                "smart_meter", "sunseed_meter", m["meter"], name_=m.get("label"), access="internal", area=m.get("area")
            )
        if m.get("meter") not in (None, ""):
            return at("smart_meter", "sunseed_history", m["meter"], name_=m.get("label"), access="internal")
        if code:
            return at("grid_point", "sunseed_weather", code)
    if source == "published":
        if dataset == "gw_ljubljana" and m.get("site"):
            return at("monitoring_station", "published_gw", m["site"], kind="groundwater", aquifer=m.get("aquifer"))
        if dataset.startswith("telraam") and m.get("segment"):
            city = m.get("city")
            if str(city).casefold() in ("nova", "nova gorica"):  # the files write it in three ways
                city = "Nova Gorica"
            name_ = ", ".join(str(x) for x in (m.get("street"), city) if x) or None
            return at("traffic_counter", "telraam", m["segment"], name_=name_)
        if dataset == "stream_transformers" and m.get("transformer"):
            return at("substation", "stream_transformer", m["transformer"], access="restricted")
        if dataset == "sloclim_v2" and m.get("point_id"):
            return at("grid_point", "point", m["point_id"])
        parts = key.split(":")
        if dataset == "energy_ljubljana" and len(parts) > 3:  # published:energy_ljubljana:<building>:...
            return at("smart_meter", "published_building", parts[2], name_=parts[2].replace("_", " ").capitalize())
        if dataset == "household_load" and m.get("domain"):
            return at("smart_meter", "published_building", "household", name_="Household (published load profile)")
        if dataset == "hydro_inflows" and m.get("domain"):
            return country("SI"), problem
        return None, problem
    if source == "sos112":
        r = str(m.get("region") or "")
        nm = str(m.get("region_name") or "").split(" (")[0] or None
        if r.startswith("obcina:"):
            return Place("municipality", "obcina", r.split(":", 1)[1], nm or r), problem
        if r.startswith("reco:"):
            return Place("admin_unit", "sos112_reco", r.split(":", 1)[1], (nm or r) + " (112 centre region)"), problem
        return country("SI"), problem
    if source == "police_accidents":
        r = str(m.get("region") or "")
        if ":ue:" in key and r:
            return Place(
                "admin_unit", "upravna_enota", r, r.replace("_", " ").title() + " (administrative unit)"
            ), problem
        return country("SI"), problem
    if source in ("gurs_etn", "pis_permits"):
        r = str(m.get("region") or "")
        if r.startswith("obcina:"):  # the register writes names in capitals: any other source's name is better
            name = m.get("region_name") or r
            return Place("municipality", "obcina", r.split(":", 1)[1], name, nameless=True), problem
        return country("SI"), problem
    if source == "river_quality" and m.get("site"):
        return at("monitoring_station", "eea_water", m["site"], kind="water_quality", water_body=m.get("river"))
    if source == "arso_river_quality" and m.get("site"):
        # the places of ``river_quality`` are the same places (21 of the 24 have samples here): same number, name and samples (D-206)
        known = f"SIV{m['site']}"
        scheme, code_ = ("eea_water", known) if known in river_quality.STATIONS else ("arso_water_quality", m["site"])
        return at("monitoring_station", scheme, code_, kind="water_quality", water_body=m.get("river"))
    if source == "drinking_water":
        r = str(m.get("region") or "")
        if r.startswith("supply_area:"):  # not public: how the water of a few houses is, by the name of the place
            code_ = r.split(":", 1)[1]
            return Place(
                "drinking_water_area",
                "mpv_area",
                code_,
                names.spelled(m.get("region_name") or code_),
                access_class="restricted",
            ), problem
        return country("SI"), problem
    if source == "sistat":
        return None, problem  # table cells: a place is one of the dimensions, not the series' own
    if source == "lightning" or source == "cdse_stats":
        return region_place(m.get("region"), m.get("region_name")), problem
    by_region = region_place(m.get("region"), m.get("region_name"))
    if by_region is None and m.get("region") in (None, ""):
        by_region = country("SI")  # national series that name no place: calendar, earthquakes
    return by_region, problem


# ------------------------------------------------------------------ the record
def _statistic(source: str, m: dict[str, Any], key: str, variable: str, period: str | None) -> tuple[str, str | None]:
    """(statistic, what the metadata called it when that says more)."""
    said = m.get("statistic")
    if said in _STAT_WORDS and source != "cdse_stats":
        return _STAT_WORDS[said], (str(said) if _STAT_WORDS[said] != said else None)
    if source == "cdse_stats":
        return _STAT_WORDS.get(variable, "mean"), None
    tail = key.rsplit(":", 1)[-1]
    m_ = re.match(r"^1[dh]_(mean|max|min|sum)", tail)
    if m_:
        return m_.group(1), tail
    if source == "arso_meteo":
        return _ARSO_METEO_STAT.get(variable, "mean"), None
    if source == "eea_aq" or (source == "arso_live" and m.get("domain") == "aq"):
        return "mean", None  # concentrations are means over the hour or the day
    if "energy" in variable and period is not None and source in ("sunseed", "published"):
        return "sum", None  # energy per metering interval
    if source in ("arso_hydro",) and period == "1 day":
        return "mean", None
    if source in STATISTIC:
        if "magnitude" in variable:
            return "max", None
        return ("sum" if variable.startswith(("cost", "personnel")) else STATISTIC[source]), None
    return "instant", None


def _time_label(source: str, m: dict[str, Any], period: str | None, statistic: str) -> str:
    said = str(m.get("time_label") or "")
    if said in ingest_meta.TIME_LABELS:
        return said
    if source == "arso_meteo" and str(m.get("series_id") or "").startswith("arso:meteo:halfhourly:"):
        return "instant" if statistic == "instant" else "period_end"  # shown by the data, see the connector
    note = " ".join(str(m.get(k) or "") for k in ("time_label", "timestamp_means", "timestamp_note")).lower()
    if "calendar day" in note or "local date" in note or "monday of the reporting week" in note:
        return "local_day"
    if "end of" in note:
        return "period_end"
    if "start of" in note:
        return "period_start"
    if "time of reading" in note:
        return "instant"
    if source in LOCAL_DAY and period and period.split()[1].rstrip("s") in ("day", "week", "month", "year"):
        return "local_day"
    return "period_start" if period and statistic != "instant" else "instant"


def _time_source(source: str, m: dict[str, Any], key: str) -> str:
    if m.get("time_source") in ingest_meta.TIME_SOURCES:
        return str(m["time_source"])
    if m.get("dataset") in FETCH_TIME_DATASETS.get(source, ()):
        return "fetch"
    if key.startswith(FETCH_TIME_PREFIXES.get(source, ("\0",))) or key.endswith(":snapshot"):
        return "fetch"
    return "feed"


def backend(source: str, m: dict[str, Any]) -> str:
    if source in FORECAST_SOURCES or (source == "open_meteo" and m.get("api") == "prevruns"):
        return "forecast"
    if source == "copernicus_cds" and "forecast" in str(m.get("product") or ""):
        return "forecast"
    return "lake" if source in LAKE else "db"


def _with_unit_name(source: str, m: dict[str, Any]) -> dict[str, Any]:
    """The record with a readable name of the unit of a power plant. That of ``events/eic.csv`` goes first: ENTSO-E
    calls the whole of Krško "NE Krško SLO" (D-166). A unit without a name keeps its code."""
    if source != "entsoe" or not m.get("unit_eic"):
        return m
    from soca_fm.events import outages  # events import the registry: not at the top

    eic = str(m["unit_eic"])
    return {**m, "unit_name": outages.codes().get(eic, {}).get("name") or m.get("unit_name") or eic}


def normalise(source: str, record: dict[str, Any], table: Any = None) -> NormalRecord:
    """Fixed fields of one ``series.jsonl`` record of ``source``.

    ``table``: ``semantics.rows()``, for callers that normalise many records."""
    m = record
    key = str(m.get("series_id") or "")
    review: list[str] = []
    table = table or semantics.rows()
    lookup_meta = m
    if source == "arso_hydro" and m.get("variable") == "gw_level_m_asl" and key.endswith(":hourly"):
        # hourly files written before the connector was corrected hold the level relative to the
        # surface in cm under the name of the level above the sea (CURRENT_ARCHITECTURE 8.6)
        lookup_meta = {**m, "variable": "gw_level_rel_surface_cm", "unit": "cm"}
    sem = semantics.lookup(source, _with_unit_name(source, lookup_meta), table)
    variable = semantics.variable_of(m)
    place, problem = place_of(source, m)
    if problem:
        review.append(problem)

    dataset_record = source == "published" and not m.get("domain")  # describes a dataset, holds no values
    quantity = sem.get("quantity_code") or None
    if place is not None and place.kind == "sea" and place.scheme == "arso_hydro":
        quantity = _SEA.get(quantity or "", quantity)
    if place is not None and place.kind == "sea" and place.scheme == "pc_fvg" and quantity == "water_temperature":
        quantity = "sea_temperature"  # its water level stays: the zero is not that of Koper's sea level
    if not sem["matched"] and not dataset_record:
        review.append("no row in the semantic table")
    kind = "metadata" if dataset_record else (sem["kind"] or "measured")
    if key.startswith(ROAD_READINGS):
        kind = READING

    said_unit = sem["unit"] if lookup_meta is m else "cm"
    u, known = unit(said_unit)
    if not known:
        review.append(f"unit {u!r} is not in the vocabulary")
    described = kind not in ("statistic", "metadata") and sem["matched"]
    if u is None and described:
        review.append("no unit")
    if quantity is None and described:
        review.append("no quantity")
    if place is None and described:
        review.append("no place")

    period = m.get("period") if isinstance(m.get("period"), str) else None
    period = ingest_meta.period(period) or ingest_meta.period(m.get("freq"))
    statistic, said = _statistic(source, m, key, variable, period)
    official_in = OFFICIAL.get(source, ())
    official = kind == "measured" and (official_in is None or m.get("dataset") in official_in)

    meta: dict[str, Any] = {"raw": clean({k: v for k, v in m.items() if k != "source"}), "name": sem["long_name"]}
    if source == "goriva" and (named := fuel_series(key, variable)):
        meta["name"] = named  # the semantic table has one row for all fuels
    for k in ("valid_min", "valid_max"):
        if sem.get(k) is not None:
            meta[k] = sem[k]
    if key.startswith("arso:hydro:ground:") and key.endswith(":live"):
        # a third of the wells report once a day; the rule ``stale`` waits this long before it calls one silent
        meta["silent_after_h"] = 36
    if said:
        meta["statistic_detail"] = said
    if said_unit and u != str(said_unit):
        meta["unit_as_written"] = str(said_unit)
    if (source, variable) in SAME_VARIABLE:
        new = SAME_VARIABLE[(source, variable)]
        meta["same_as_variable"] = new  # series.sync turns it into meta.same_as when that key exists
    if review:
        meta["review"] = review
    return NormalRecord(
        key=key,
        source=source,
        variable=variable,
        quantity_code=quantity,
        unit=u,
        statistic=statistic,
        period=period,
        time_label=_time_label(source, m, period, statistic),
        time_source=_time_source(source, m, key),
        kind=kind,
        official=official,
        backend=backend(source, m),
        place=place and dataclasses.replace(place, source=source),
        needs_review=bool(review),
        review=review,
        meta=meta,
    )


# ------------------------------------------------------------------ series that have no metadata
# The loader meets keys nobody described (NAP counters, ECMWF points): what the key itself says.
_KEY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ecmwf_opendata", re.compile(r"^ecmwf:(?P<lat>-?\d+(?:\.\d+)?)_(?P<lon>-?\d+(?:\.\d+)?):(?P<variable>[^:]+)$")),
    ("traffic", re.compile(r"^nap:counter:(?P<counter>[^:-]+)-(?P<lane>[^:]+):(?P<variable>[^:]+)$")),
    ("goriva", re.compile(r"^goriva:(?P<station>\d+):(?P<fuel>[^:]+):snapshot$")),
]


def from_key(source: str, key: str, table: Any = None) -> NormalRecord:
    """A series known only by its key: registered with ``needs_review`` and what the key tells."""
    m: dict[str, Any] = {"series_id": key}
    for src, pattern in _KEY_PATTERNS:
        hit = pattern.match(key) if src == source else None
        if not hit:
            continue
        g = hit.groupdict()
        if source == "ecmwf_opendata":
            code = f"{g['lat']}_{g['lon']}"
            m.update(variable=g["variable"], point_id=code, lat=float(g["lat"]), lon=float(g["lon"]))
            m["point_name"] = f"ECMWF grid point {g['lat']} N {g['lon']} E"
        elif source == "traffic":
            m.update(variable=g["variable"], site=g["counter"], lane_id=f"{g['counter']}-{g['lane']}")
        else:
            m.update(variable=f"price_{g['fuel']}", station_id=g["station"], fuel=g["fuel"])
    rec = normalise(source, m, table)
    if source == "ecmwf_opendata" and "point_id" in m:
        lat, lon = float(m["lat"]), float(m["lon"])
        rec.place = Place("grid_point", "ecmwf_point", m["point_id"], m["point_name"], None, lat, lon, "exact")
    elif source == "traffic" and "site" in m and key.startswith("nap:counter:"):
        rec.place = Place("traffic_counter", "nap_counter", m["site"], f"Counter {m['site']}")
    rec.place = rec.place and dataclasses.replace(rec.place, source=source)
    rec.needs_review = True
    rec.review = [*rec.review, "registered from data: no metadata record"]
    rec.meta["review"] = rec.review
    return rec
