"""Road events and roadworks from the stored polls of NAP (DATEX II situation records).

Three feeds are polled every 15 minutes and kept as they came: ``events``, ``roadworks`` and
``events_tisa`` (safety-related messages: the same records as ``events``, with less said). One
situation record is one event; its id is the provider's.

An event lives as long as the polls show it. Each poll in which a record is present moves its
``last_seen``; while it is present ``t_end`` is the end the operator plans (often none). When a
poll of its feed no longer has it, ``close`` sets ``t_end`` to the last poll that had it.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pandas as pd
import psycopg

from soca_fm.ingest.xmlsafe import fromstring as xml_fromstring

from .store import Parsed

SOURCE = "nap"
FILE = re.compile(r"(?P<feed>events_tisa|events|roadworks)_(?P<stamp>\d{8}T\d{6})\.gz$")
XSI = "{http://www.w3.org/2001/XMLSchema-instance}type"
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
# DATEX II record types -> ours. A type not listed is "other": the record still becomes an event.
TYPES = {
    "Accident": "reported_accident",
    "AbnormalTraffic": "congestion",
    "MaintenanceWorks": "roadworks",
    "ConstructionWorks": "roadworks",
    "RoadOrCarriagewayOrLaneManagement": "restriction",
    "GeneralNetworkManagement": "restriction",
    "ReroutingManagement": "restriction",
    "SpeedManagement": "restriction",
    "WinterDrivingManagement": "restriction",
    "GeneralObstruction": "obstacle",
    "VehicleObstruction": "obstacle",
    "AnimalPresenceObstruction": "obstacle",
    "EnvironmentalObstruction": "obstacle",
    "InfrastructureDamageObstruction": "obstacle",
    "DisturbanceActivity": "obstacle",
    "WeatherRelatedRoadConditions": "weather_condition",
    "PoorEnvironmentConditions": "weather_condition",
    "NonWeatherRelatedRoadConditions": "weather_condition",
}
SEVERITY = {"lowest": 1, "low": 1, "medium": 2, "high": 3, "highest": 4}
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


def poll_time(path: Path) -> tuple[str, dt.datetime]:
    """(feed, when it was fetched) from the name of a stored poll."""
    m = FILE.search(path.name)
    if not m:
        raise ValueError(f"{path.name}: not a stored poll of NAP's events or roadworks")
    return m["feed"], dt.datetime.strptime(m["stamp"], "%Y%m%dT%H%M%S").replace(tzinfo=dt.UTC)


def _first(r: ElementTree.Element, path: str) -> str | None:
    return next((v for el in r.iterfind(path) if (v := (el.text or "").strip())), None)


def _said(r: ElementTree.Element) -> dict[str, str]:
    """The description for the public, per language (the first comment of each)."""
    out: dict[str, str] = {}
    for el in r.iterfind("{*}generalPublicComment//{*}value"):
        lang = el.get(LANG) or el.get("lang") or "sl"
        if (el.text or "").strip():
            out.setdefault(lang, el.text.strip())  # type: ignore[union-attr]
    return out


def _time(text: str | None) -> pd.Timestamp | None:
    if not text:
        return None
    t = pd.to_datetime(text, utc=True, errors="coerce", format="ISO8601")
    return None if pd.isna(t) else t


def records(body: bytes, feed: str, fetched: dt.datetime) -> list[dict[str, Any]]:
    """Every situation record of one payload as an event row."""
    out = []
    for r in xml_fromstring(body).iterfind(".//{*}situationRecord"):
        kind = (r.get(XSI) or "unknown").split(":")[-1]
        start = _time(_first(r, ".//{*}overallStartTime")) or _time(_first(r, "{*}situationRecordCreationTime"))
        planned = _time(_first(r, ".//{*}overallEndTime"))
        lat, lon = _first(r, ".//{*}latitude"), _first(r, ".//{*}longitude")
        said = _said(r)
        road = _first(r, ".//{*}locationDescription//{*}value") or _first(r, ".//{*}roadName//{*}value")
        management = _first(r, "{*}roadOrCarriagewayOrLaneManagementType") or ""
        what = TYPES.get(kind, "road_event_other")
        if "closed" in management.lower() or "closure" in management.lower():
            what = "closure"
        detail = next(
            (v for tag in ("accidentType", "abnormalTrafficType", "obstructionType", "roadMaintenanceType") if (v := _first(r, "{*}" + tag))),
            management or None,
        )  # fmt: skip
        attrs = {
            "feed": feed,
            "record_type": kind,
            "detail": _CAMEL.sub(" ", detail).lower() if detail else None,
            "road": road,
            "direction": _first(r, ".//{*}alertCDirectionCoded"),
            "text_sl": said.get("sl"),
            "text_en": said.get("en"),
            "capacity_remaining": _first(r, ".//{*}capacityRemaining"),
            "planned_end": planned,
            "open": True,
        }
        ext_id = r.get("id")
        if not ext_id:  # no stable id: the record is known by what and where and since when
            ext_id = "h:" + hashlib.sha1(f"{kind}|{lat}|{lon}|{road}|{start}".encode()).hexdigest()[:20]
            attrs["id_made_here"] = True
        out.append(
            {
                "type": what,
                "ext_id": ext_id,
                "t_start": start or pd.Timestamp(fetched),
                "t_end": planned,
                "x": float(lon) if lat and lon else None,
                "y": float(lat) if lat and lon else None,
                "srid": 4326,
                "geom_quality": "exact" if lat and lon else "unknown",
                "severity": SEVERITY.get(_first(r, "{*}severity") or ""),
                "attrs": attrs,
            }
        )
    return out


def parse(path: Path) -> Parsed:
    """One stored poll, ``raw/nap/files/<day>/<feed>_<stamp>.gz``."""
    feed, fetched = poll_time(path)
    rows = records(gzip.decompress(path.read_bytes()), feed, fetched)
    frame = pd.DataFrame(rows, columns=["type", "ext_id", "t_start", "t_end", "x", "y", "srid", "geom_quality", "severity", "attrs"])  # fmt: skip
    return Parsed(frame, touch=feed == "events_tisa", rows_read=len(rows))


# A record that the newer poll of its own feed does not list has ended. Only polls newer than the
# record's last sighting may say so: reading an old poll again closes nothing.
_CLOSE = """
UPDATE event e SET t_end = e.last_seen, attrs = e.attrs || '{"open": false}'
  FROM source s
 WHERE s.name = %(source)s AND e.source_id = s.source_id AND e.attrs->>'feed' = %(feed)s
   AND e.attrs @> '{"open": true}' AND e.last_seen < %(fetched)s
"""


def close(conn: psycopg.Connection[Any], path: Path) -> int:
    """After a poll is written: end the records of its feed that it no longer lists."""
    feed, fetched = poll_time(path)
    if feed == "events_tisa":  # says less than ``events`` and lists fewer: it ends nothing
        return 0
    return int(conn.execute(_CLOSE, {"source": SOURCE, "feed": feed, "fetched": fetched}).rowcount)


__all__ = ["FILE", "SOURCE", "close", "parse", "poll_time", "records"]
