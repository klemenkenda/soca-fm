"""The live services: the one place that says what runs and how often."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass(frozen=True)
class Service:
    name: str                     # job id, also the log file name
    args: str                     # what follows ``python -m``
    every: float = 1440           # minutes between runs (kind "every") or polls (kind "loop")
    kind: str = "every"           # every: start, work, exit; loop: keep one process alive
    title: str = ""
    critical: bool = False        # the provider shows only current data: a gap is lost for good
    feeds: Dict[str, float] = field(default_factory=dict)   # feed -> minutes without a write before we worry
    timeout: float = 360          # minutes after which an "every" run counts as stuck
    late: Optional[float] = None  # minutes without a good run before we worry (default below)
    on: str = "sentinel"          # comma list: sentinel, atena (in parallel), standby (atena, if sentinel is down)
    group: str = "live"

    @property
    def max_late(self) -> float:
        return self.late or (self.every * 1.5 + 60 if self.every > 60 else self.every * 3)

    @property
    def command(self) -> str:
        """The ingest command, as the dashboard names it."""
        return self.args.split("soca_fm.ingest ", 1)[-1]


def _ingest(name, args, every, **kw):
    return Service(name, "soca_fm.ingest " + args, every, **kw)


ECMWF_STEPS = "0,6,12,18,24,30,36,42,48,54,60,66,72,84,96,120,144,168,192,216,240"
_NAP = {k: 50 for k in ("weather_dars", "weather_drsi1", "weather_drsi2", "wind", "traveltimes", "fcd", "parking",
                        "truckparking", "ev", "events", "events_tisa", "roadworks", "borderdelays", "tmp")}

SERVICES = [
    # current data only: every missed poll is lost
    _ingest("nap", "nap --loop-minutes 15", 15, kind="loop", critical=True, on="sentinel,atena",
            title="NAP road feeds: weather, wind, travel times, parking, charging, events", feeds={**_NAP, "vms": 130}),
    _ingest("traffic_nap", "traffic --what nap --loop-minutes 15", 15, kind="loop", critical=True, on="sentinel,atena",
            title="NAP traffic counters", feeds={"nap": 50}),
    _ingest("plants_live", "plants_live", 15, critical=True, on="sentinel,atena", timeout=10,
            title="Drava hydropower plants and the Krško nuclear plant", feeds={"dem": 60, "nek": 60}),
    _ingest("arso_live", "arso_live --loop", 30, kind="loop", critical=True, on="sentinel,standby",
            title="ARSO air quality, weather and rivers",   # waits its turn behind ARSO backfills: wide limits
            feeds={"aq": 600, "aq_daily": 600, "meteo": 150, "hydro": 150}),
    # short history at the provider: days to weeks of slack
    _ingest("ecmwf_opendata", f"ecmwf_opendata --hours 0 --params 2t,tp,10u,10v,msl,ssrd,tcc --steps {ECMWF_STEPS}", 720,
            title="ECMWF open forecasts (kept for a few days)"),
    _ingest("arso_potresi", "arso_potresi", 1440, title="ARSO earthquakes (last 30 days)", timeout=60),
    _ingest("seismic", "seismic", 360, title="EMSC earthquakes (heatmap on the sensor map)", timeout=60),
    _ingest("lightning", "lightning", 60, title="Lightning over Slovenia (EUMETSAT satellite)", timeout=2880, late=4500),
    _ingest("goriva", "goriva --what history,wob,snapshot", 1440, title="Fuel prices"),
    _ingest("sensor_community", "sensor_community", 1440, title="Sensor.Community citizen sensors", timeout=2880, late=4500),
    _ingest("radioaktivnost_live", "radioaktivnost --latest", 30, title="Radiation: latest readings for the warnings",
            timeout=15),
    _ingest("radioaktivnost", "radioaktivnost", 1440, title="Radiation monitoring network", timeout=2880, late=4500),
    _ingest("sos112_live", "sos112 --live", 15, title="112 emergency incidents: live list (about a day and a half)",
            timeout=15),
    # full archive at the provider: a late run catches up
    _ingest("eles", "eles", 360, title="ELES grid: load, production, exchange"),
    _ingest("eles_slovenija", "eles_slovenija", 360, title="ELES line flows"),
    _ingest("borzen", "borzen", 720, title="Borzen imbalances and prices"),
    _ingest("jao", "jao", 720, title="Cross-border capacity auctions"),
    _ingest("gie", "gie", 720, title="Gas storage and LNG in the region"),
    _ingest("entsog", "entsog", 1440, title="Gas flows"),
    _ingest("entsoe", "entsoe --queries all", 1440, title="ENTSO-E electricity market and generation", timeout=2880,
            late=4500),
    _ingest("sos112", "sos112", 360, title="112 emergency interventions (SPIN archive)", timeout=120),
    _ingest("elektro_ljubljana", "elektro_ljubljana", 10080, title="Elektro Ljubljana load", timeout=1440),
    # the system itself
    Service("dashboard", "soca_fm.dashboard --port 80", 1440, kind="loop", title="This web site", group="system"),
    Service("pull_backup", "soca_fm.jobs.pull_backup", 30, title="Fill gaps from the backup on atena", group="system",
            timeout=60, late=240),
    Service("backup", "soca_fm.jobs.backup", 1440, title="Backup of data and settings", group="system",
            timeout=600, late=2880),
]

# profile:lane entries of bulk.py that a service above already covers
COVERED_LANES = {"credentials:entsoe", "credentials:entsoe_market", "credentials:entsoe_units", "credentials:gie",
                 "noauth:ecmwf"}
# one-off downloads outside the bulk profiles: lane -> commands
EXTRA_DOWNLOADS = {"noauth:arso_hydro_stations": ["arso_hydro --mode stations --wait-wfs 12"]}


def services(role: str) -> list[Service]:
    """The services this machine runs; on atena standby ones wait for sentinel to fail."""
    if role == "sentinel":
        return [s for s in SERVICES if "sentinel" in s.on.split(",")]
    return [s for s in SERVICES if {"atena", "standby"} & set(s.on.split(","))]


def covering(command: str) -> Service | None:
    """The live service that does what this download command does."""
    command = " ".join(command.split())
    for s in SERVICES:
        c = s.command
        if command == c or command == c.split(" --loop")[0] or command.startswith(c + " --loop") \
                or command.startswith(c + " --repeat") or command == c.split()[0] \
                or (s.name == "entsoe" and command.startswith("entsoe")):
            return s
    return None


def lanes() -> dict[str, list[str]]:
    """{profile:lane: commands} of the one-off downloads, without what the live services cover."""
    from ..ingest.bulk import PROFILES
    out = {}
    for prof in ("noauth", "credentials"):
        for lane, cmds in PROFILES[prof].items():
            key = f"{prof}:{lane}"
            if key in COVERED_LANES:
                continue
            left = [" ".join(c.split()) for c in cmds if covering(c) is None and not c.startswith("arso_live ")]
            if left:
                out[key] = left
    return {**out, **EXTRA_DOWNLOADS}
