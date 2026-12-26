"""Air, weather and noise at the stations of twelve Slovenian towns and places, live (D-220).

GET https://iot.sensware.si/api/dataseries/getAll?locationId=<station>&culture=sl    all series of one station

The platform SensWare of Alfa Proxima d.o.o. shows the stations that it runs for municipalities. This is the request that
its page makes for any visitor. The company sells access to its data, so only this public part is read: nothing that needs a
login, no other periods and no addresses that the page does not use.

- **Indicative:** low-cost sensors on lamp posts, not the official network. They were compared with ARSO's nearest stations
  over two days in December 2026 only, which is a first look and no judgement:

  - dust went well with ARSO where a station of ARSO is near; at the bus station of Škofja Loka it was far too low;
  - nitrogen dioxide and ozone did not go with ARSO at all;
  - temperature went well with ARSO at twelve stations in Kranj; many others were some degrees too warm;
  - a second look on 26 December added Idrija, where ARSO measures 1 km away: temperature and humidity agreed both times.

  What did not agree is **kept raw only**, and so is the humidity where the temperature is. It is in ``files/`` if it is explained
  one day. The platform's own index of air quality rests on those gases and is not taken.
- **Time:** the platform names the beginning of the hour in local time: the temperature at Kranj goes with ARSO's at zero
  shift. That was in winter. **To be looked at again after 28 March 2027:** if its clock does not change, summer is an hour off.
  The hour that comes twice in October is left out, as nothing says which of the two a value is of.
- **Only what has ended:** the platform shows the running hour for some series; it is left out until it is over.
- **Noise** is a level: every 15 minutes at Piran, elsewhere one value a day for the night and one for day, evening and night
  (Ldvn). It is no measurement by the rules on limit values.
- **Vehicles are never read.** A station in Kranj counts vehicles with the speed of each; it is not in the list, and a series of
  that class is dropped before anything is stored.
- **Requests:** one for each of the 43 stations every three hours, 20 seconds apart. The page holds 48 hours, so a day without
  the job loses nothing. A refusal ends the round and stops the job for 24 hours. A station that is gone (404) is passed over.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from . import common
from ._resting import RestingPoller
from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "sensware"
DOMAIN = "aq"
DESCRIPTION = "Air, weather and noise at stations of twelve towns (SensWare), live"
AUTH = None
SITE = "https://iot.sensware.si"
URL = f"{SITE}/api/dataseries/getAll"
PROVENANCE = dict(
    publisher="Alfa Proxima d.o.o.",
    landing=SITE,
    endpoints=[f"{URL}?locationId=<station>&culture=sl"],
    docs="https://alfa-proxima.com/digitalna-platforma/",
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url=SITE,
    attribution="Alfa Proxima d.o.o., SensWare (iot.sensware.si)",
    conditions=["with a login only (D-220)", "indicative: low-cost sensors, not the official network"],
    notes="No terms of use on the platform or on the company's site (looked for on 2026-12-24); robots.txt leaves all open. "
    "The company sells access to data; only what the page shows to any visitor is read.",
    watch=["neither the company nor the municipalities state a licence, and they have not been asked yet"],
    checked="2026-12-24",
)
EVERY = dt.timedelta(hours=3)
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "live",
            mode="poll",
            every=EVERY,
            job=NAME,
            args="live",
            title="Stations of twelve towns: air, weather and noise",
            feeds={"stations": dt.timedelta(hours=8)},
        )
    ],
)
ZONE = "Europe/Ljubljana"
PAUSE_S = 20.0  # between two stations
FAULTS = 3  # so many in a row end the round
QUARTER, HOUR, DAY = 10, 30, 40  # the platform's codes of a step
STEPS = {QUARTER: ("15 minutes", pd.Timedelta(minutes=15)), HOUR: ("1 hour", pd.Timedelta(hours=1)), DAY: ("1 day", None)}
VEHICLES = 5  # the platform's class of series on single vehicles


class Quantity(NamedTuple):
    variable: str
    theirs: str  # unit on the page
    unit: str
    label: str
    statistic: str = "mean"


_NIGHT = Quantity("noise_night", "dB(A)", "dB(A)", "Noise level at night")
_ALL_DAY = Quantity("noise_den", "dB(A)", "dB(A)", "Noise level of day, evening and night (Ldvn)")
QUANTITIES = {  # (their code, their step)
    ("PM10", HOUR): Quantity("pm10", "μg/m3", "µg/m3", "PM10"),
    ("PM25", HOUR): Quantity("pm25", "μg/m3", "µg/m3", "PM2.5"),
    ("PM1", HOUR): Quantity("pm1", "μg/m3", "µg/m3", "PM1"),
    ("T", HOUR): Quantity("air_temp_c", "°C", "°C", "Air temperature"),
    ("RH", HOUR): Quantity("humidity_pct", "%", "%", "Relative humidity"),
    ("P", HOUR): Quantity("pressure_hpa", "mbar", "hPa", "Air pressure at the station"),
    ("WsAvg", HOUR): Quantity("wind_speed_ms", "m/s", "m/s", "Mean wind speed"),
    ("WsMax", HOUR): Quantity("wind_gust_ms", "m/s", "m/s", "Highest wind speed", "max"),
    ("WdVct", HOUR): Quantity("wind_dir_deg", "°", "°", "Wind direction"),
    ("PER", HOUR): Quantity("rain_mm_h", "mm/h", "mm/h", "Precipitation rate"),
    ("Leq", QUARTER): Quantity("noise", "dB(A)", "dB(A)", "Noise level (15 min)"),
    ("Leq-Lnoč", DAY): _NIGHT,
    ("Leq-Ldvn", DAY): _ALL_DAY,
    ("dBa-Lnoč", DAY): _NIGHT,
    ("dBa-Ldvn", DAY): _ALL_DAY,
}
DUST = frozenset({"pm10", "pm25", "pm1"})
TEMPERATURE = frozenset({"air_temp_c", "humidity_pct"})


class Station(NamedTuple):
    name: str
    location: str  # the platform's id
    lat: float
    lon: float
    kind: str = "air_quality"
    temperature: bool = False  # shown only where it went well with ARSO; elsewhere too warm, or nothing near to compare
    dust: bool = True


STATIONS = {  # as on the platform's map
    "krsko_solski_center": Station("Krško, Šolski center", "66c962fd-f67e-4be3-e3bc-08dd45f3296d", 45.946755, 15.486868),
    "krsko_os": Station("Krško, OŠ Krško", "1157d333-ac39-4745-e3bd-08dd45f3296d", 45.959033, 15.494231),
    "krsko_ob_potoku": Station("Krško, Ob potoku", "fba12da6-3c2a-41d5-e3be-08dd45f3296d", 45.953263, 15.501958),
    "senovo": Station("Senovo", "dffec855-e13e-4fb6-e948-08df601d107b", 46.019735, 15.476264),
    "drnovo": Station("Drnovo", "4e3027ac-977d-4059-e949-08df601d107b", 45.917725, 15.48395),
    "plavje": Station("Plavje", "0fd6d9cc-1be6-4b93-1f72-08dd7be9d84c", 45.572862, 13.802058),
    "sencur": Station("Šenčur, Dom krajanov", "68b5488a-ab1f-4c74-741a-08dd83181327", 46.243288, 14.418786),
    "portoroz_kempinski": Station("Portorož, Kempinski", "df5bb297-3ddd-4825-7700-08ddc38ee146", 45.514295, 13.591149, "noise"),
    "portoroz_cacao": Station("Portorož, Cacao", "2d65e8db-8704-4835-7701-08ddc38ee146", 45.514102, 13.593634),
    "portoroz_sencna_pot": Station("Portorož, Senčna pot", "6b9c3834-fc52-4280-7702-08ddc38ee146", 45.514397, 13.594741, "noise"),
    "portoroz_strma_pot": Station("Portorož, Strma pot", "11478b7f-f782-43c1-6bc8-08dee1a4225b", 45.5128, 13.5968, "noise"),
    "kranjska_gora_vopa": Station("Kranjska Gora, Vopa Pub", "45cfa58d-8f96-4291-07e0-08ddfb6075fc", 46.484891, 13.780692),
    "kranjska_gora_podbreg": Station("Kranjska Gora, Podbreg", "dcfbc73d-4b9f-434e-77c5-08de7e979cae", 46.4835, 13.7835, "noise"),
    "mojstrana": Station("Mojstrana", "70ba3d3b-5904-4efd-e8b3-08df43bcf410", 46.4605, 13.9388),
    "dovje": Station("Dovje", "432c68ca-a655-43e7-4805-08df4a099cf3", 46.472732, 13.936015, "meteo"),
    "poljane": Station("Poljane, Predmost", "91690c3a-bb9d-47da-4fdd-08de623781e3", 46.118194, 14.189722),
    "gabrovka": Station("Gabrovka", "7cfa76b9-323e-41fb-6bc9-08dee1a4225b", 46.00099, 14.988211),
    "gabrovka_2": Station("Gabrovka 2", "46382ecc-5977-452c-d75c-08df3f22ff7a", 46.001012, 14.986537),
    "domzale_vzhod": Station("Domžale, tržnica vzhod", "5e0e6699-2f50-4bd6-e79c-08df1a2c6e4e", 46.138108, 14.59491),
    "domzale_zahod": Station("Domžale, tržnica zahod", "7b09798e-b909-4379-e79d-08df1a2c6e4e", 46.138402, 14.594159),
    "skofja_loka_avtobusna": Station("Škofja Loka, avtobusna postaja", "58a0733e-e757-46a6-bb45-b0d100e7915e", 46.166985, 14.306628, dust=False),
    "virmase": Station("Virmaše", "601a1f66-7041-4cb2-a162-b0d100e79161", 46.177021, 14.324129),
    "godesic": Station("Godešič", "c5d260a4-4f5c-4dcd-aada-b0d100e79161", 46.16635, 14.353607),
    "trata": Station("Škofja Loka, Trata", "78359b0d-985b-448b-b802-b0d100e79161", 46.173597, 14.335163),
    "retece": Station("Reteče", "117583fe-b812-40c7-9110-b17f0093e92d", 46.156667, 14.365831),
    "kranj_zlato_polje": Station("Kranj, Zlato polje", "7a37e007-ebc9-4352-b842-08dd51ab5358", 46.248273, 14.349234, temperature=True),
    "kranj_mlaka": Station("Mlaka pri Kranju", "5d83beff-104a-481c-b843-08dd51ab5358", 46.273148, 14.351654),
    "kranj_glavni_trg": Station("Kranj, Glavni trg", "76a6ecfc-84d6-456b-e9bd-08de63ca493b", 46.239222, 14.355722, "meteo", True),
    "kranj_koroska": Station("Kranj, Koroška cesta", "e72c9cbe-4c5b-4791-e9be-08de63ca493b", 46.242568, 14.355089, "meteo", True),
    "kranj_ljubljanska": Station("Kranj, Ljubljanska cesta", "d5e0d5b2-6f55-424d-e9bf-08de63ca493b", 46.238474, 14.353648, "meteo", True),
    "kranj_postna": Station("Kranj, Poštna ulica", "7afa109d-e42f-4842-e9c0-08de63ca493b", 46.239006, 14.356808, "meteo", True),
    "kranj_presernova": Station("Kranj, Prešernova ulica", "25ea47b1-e4e2-48fe-e9c1-08de63ca493b", 46.240429, 14.356079, "meteo", True),
    "kranj_pungert": Station("Kranj, Pungert", "d81c17a9-15fe-4cdc-e9c2-08de63ca493b", 46.235999, 14.356261, "meteo", True),
    "kranj_tomsiceva": Station("Kranj, Tomšičeva ulica", "6b4e2f9e-a154-4aca-e9c3-08de63ca493b", 46.237756, 14.354799, "meteo", True),
    "kranj_cicada": Station("Kranj, Koroška cesta (vzhod)", "33cbe42d-cd4d-4e25-6a45-08def9d7c5cc", 46.242574, 14.355558, "meteo", True),
    "kranj_laze": Station("Kranj, Laze", "877b78d1-1bc3-4f44-a943-b0d200b43006", 46.231495, 14.330543),
    "kranj_orehek": Station("Kranj, Orehek", "b0930387-281c-4da8-98aa-b0d200b45f78", 46.2266, 14.3581, temperature=True),
    "kranj_planina": Station("Kranj, Planina", "f922fe6f-6fe4-4f89-ad07-b0d200b4955f", 46.241408, 14.363593, temperature=True),
    "kranj_zdravstveni_dom": Station("Kranj, Zdravstveni dom", "e83099db-f3c5-4803-9236-b0d200b4c09a", 46.247673, 14.353247, temperature=True),
    "petrovce": Station("Petrovče", "dce2ce8e-2e01-45e3-9e16-b0d200b1cd36", 46.243347, 15.189275),
    "zalec": Station("Žalec, Rista Savina", "0e3fc988-08b8-4e11-bcfc-b0d200b20242", 46.250806, 15.157503),
    "idrija": Station("Idrija, parkirišče Špar", "bfa03cea-4fe7-40b5-89fb-b0d900d4eab0", 46.000861, 14.024437, temperature=True),
    "zrece": Station("Zreče, Unior", "401c434f-bc59-4a37-6636-08dddfb87acf", 46.375058, 15.388809),
}  # fmt: skip


def shown(station: str, variable: str) -> bool:
    s = STATIONS[station]
    return (variable not in TEMPERATURE or s.temperature) and (variable not in DUST or s.dust)


def slim(answer: bytes, station: str) -> list[dict[str, Any]]:
    """The answer without colours and texts of the page, and without anything on vehicles."""
    out = []
    for x in json.loads(answer):
        if x["locationId"] != STATIONS[station].location:
            raise ValueError(f"asked for {station}, got a series of {x['locationId']}")
        values = [[p["dateTimeFrom"], p["value"]] for p in x["sensorData"] if p["value"] is not None]
        if x["dataClass"] != VEHICLES and values:
            out.append({"code": x["quantityCode"], "unit": x["unit"], "step": x["displayInterval"], "values": values})
    return out


def times(said: list[str], step: int, asked: pd.Timestamp) -> pd.Series:
    """Local beginnings in UTC, NaT for what does not exist, comes twice or has not ended; a day keeps its date."""
    at = pd.to_datetime(pd.Series(said), format="ISO8601")
    long = STEPS[step][1]
    if long is None:
        today = asked.tz_convert(ZONE).tz_localize(None).normalize()
        return at.where(at < today).dt.tz_localize("UTC")
    utc = at.dt.tz_localize(ZONE, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    return utc.where(utc + long <= asked)


def meta(station: str, q: Quantity, step: int) -> SeriesMeta:
    s = STATIONS[station]
    day = step == DAY
    return SeriesMeta(
        f"{NAME}:{station}:{q.variable}",
        domain=DOMAIN if q.variable in DUST or q.variable.startswith("noise") else "meteo",
        station_id=station,
        station_name=s.name,
        variable=q.variable,
        unit=q.unit,
        period=STEPS[step][0],
        statistic=q.statistic,
        time_label="local_day" if day else "period_start",
        time_source="feed",
        lat=s.lat,
        lon=s.lon,
        extra={
            "label": q.label,
            "covariate_type": "past",
            "station_kind": s.kind,
            "timestamp_note": "the day" if day else "UTC, beginning of the period; the platform gives local time",
        },
    )


def parse(stations: dict[str, list[dict[str, Any]]], asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """``stations``: {our code of the station: what ``slim`` made of its answer}."""
    frames, metas = [pd.DataFrame(columns=["series_id", "timestamp", "value"])], []
    for station, series in stations.items():
        found: dict[str, pd.DataFrame] = {}
        for x in series:
            q = QUANTITIES.get((x["code"], x["step"]))
            if q is None or not shown(station, q.variable):
                continue
            if x["unit"] != q.theirs:
                log.error("[%s] %s: %s has a unit that is not known: %s", NAME, station, x["code"], x["unit"])
                continue
            said, values = zip(*x["values"], strict=True)
            m = meta(station, q, x["step"])
            df = pd.DataFrame({"timestamp": times(list(said), x["step"], asked), "value": values}).dropna()
            if not df.empty:
                found[q.variable] = df.assign(series_id=m.series_id)
                metas.append(m)
        if "wind_dir_deg" in found and "wind_speed_ms" in found:  # a calm hour has no direction
            speed, way = found["wind_speed_ms"], found["wind_dir_deg"]
            found["wind_dir_deg"] = way[~way["timestamp"].isin(speed.loc[speed["value"] == 0, "timestamp"])]
        frames += [df for df in found.values() if not df.empty]
    return pd.concat(frames[1:] or frames, ignore_index=True)[["series_id", "timestamp", "value"]], metas


def described() -> set[str]:
    """The keys of the series described in an earlier round."""
    try:
        lines = (common.source_dir(NAME) / "series.jsonl").read_text("utf-8").splitlines()
    except FileNotFoundError:
        return set()
    return {json.loads(x)["series_id"] for x in lines if x.strip()}


class Towns(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"stations": FeedSpec(every=EVERY, raw_every=1)}

    def __init__(self, session: Any = None):
        self.session = session

    def ask(self, station: str) -> list[dict[str, Any]] | None:
        self.session = self.session or get_session(retries=0, retry_429=False)  # one answer, not five more tries
        params = {"locationId": STATIONS[station].location, "culture": "sl"}
        r = fetch(self.session, URL, params=params, attempts=1, timeout=60, allow_redirects=False)
        if r.status_code == 404:
            log.error("[%s] %s: the platform does not have this station any more", NAME, station)
            return None
        return slim(self.answer(r).content, station)

    def fetch(self, feed: str) -> bytes | None:
        out: dict[str, list[dict[str, Any]]] = {}
        faults = 0
        for i, station in enumerate(STATIONS):
            time.sleep(PAUSE_S if i else 0)
            try:
                got = self.ask(station)
            except Exception as e:  # the others are asked, unless this was a refusal or the platform is down
                log.error("[%s] %s: %s: %s", NAME, station, type(e).__name__, e)
                faults += 1
                if self.rests() or faults == FAULTS:
                    break
                continue
            faults = 0
            if got:
                out[station] = got
        if not out:
            raise RuntimeError("no station gave a value")
        return json.dumps(out, ensure_ascii=False).encode()  # all but vehicles is kept raw

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        """A series that is new here is only described, and its values are stored in the next round, which has them again.
        The registry reads the descriptions every half hour, the loader stores values at once: without the wait the series
        would stand for a while as one of the whole country, without a period."""
        df, metas = parse(json.loads(payload), fetched_at)
        known = described()
        new = [m for m in metas if m.series_id not in known]
        if new:
            log.info("[%s] %d new series: described now, values from the next round on", NAME, len(new))
            common.write_series_meta(NAME, new)
        return df[df["series_id"].isin(known)].reset_index(drop=True), metas


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Towns().run_product(opts.once)
