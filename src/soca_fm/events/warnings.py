"""Official warnings from the stored polls of MeteoAlarm (connector ``meteoalarm``).

One event per office, hazard, area and beginning: a message that only changes the colour or the end of a
warning changes the event. ``severity`` is the colour (1 yellow, 2 orange, 3 red); a green message
says that there is no warning and makes no event.

A message leaves the feed when it is replaced or withdrawn, and only days after it ran out otherwise.
``close`` uses that: an event that the newest poll no longer has, though its time is not over, ends at
that poll; one that had not begun is deleted, because it never was in force.

The words are the office's own. Its area is an outline, not a point; it is not linked to a
municipality, since it covers many.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from .store import Parsed

SOURCE = "meteoalarm"
FILE = re.compile(r"warnings_(\d{8}T\d{6})\.json\.gz$")
# MeteoAlarm's awareness types
TYPES = {
    1: "warning_wind",
    2: "warning_snow",
    3: "warning_thunderstorm",
    5: "warning_heat",
    6: "warning_cold",
    7: "warning_coast",
    8: "warning_fire",
    9: "warning_avalanche",
    10: "warning_rain",
    12: "warning_flood",
    13: "warning_flood",
}
OFFICES = {"hidroprognoza.arso": "waters", "dezurni.prognostik": "weather"}  # by the sender's name before the @


def poll_time(path: Path) -> dt.datetime:
    m = FILE.search(path.name)
    if not m:
        raise ValueError(f"{path.name}: not a stored poll of the official warnings")
    return dt.datetime.strptime(m[1], "%Y%m%dT%H%M%S").replace(tzinfo=dt.UTC)


def _number(info: dict[str, Any], name: str) -> int | None:
    """The number in front of a parameter such as "2; yellow; Moderate"."""
    text = next((p["value"] for p in info.get("parameter", []) if p.get("valueName") == name), "")
    m = re.match(r"\s*(\d+)\s*;", text)
    return int(m[1]) if m else None


def outline(areas: list[dict[str, Any]]) -> str | None:
    """The polygons of a CAP message ("lat,lon lat,lon ...") as WKT."""
    rings = []
    for area in areas:
        for text in area.get("polygon", []):
            points = [p.split(",") for p in text.split()]
            if len(points) >= 4 and points[0] == points[-1]:
                rings.append("((" + ", ".join(f"{float(lon)} {float(lat)}" for lat, lon in points) + "))")
    return f"MULTIPOLYGON({', '.join(rings)})" if rings else None


def _place(info: dict[str, Any]) -> str:
    """ "Slovenija / severovzhod" -> "severovzhod"; the rivers' areas come without the country."""
    return ", ".join(re.sub(r"^Sloveni[aj]a?\s*/\s*", "", a["areaDesc"]).strip() for a in info["area"])


def rows(payload: bytes) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    alerts = [w["alert"] for w in json.loads(payload)["warnings"]]
    for a in sorted(alerts, key=lambda a: pd.Timestamp(a["sent"])):  # of two for the same event the later one holds
        said = {i["language"][:2]: i for i in a["info"]}
        info = said.get("sl") or a["info"][0]
        level, hazard = _number(info, "awareness_level"), _number(info, "awareness_type")
        if a["status"] != "Actual" or a["msgType"] == "Cancel" or level is None or level < 2:
            continue
        begins, ends = pd.Timestamp(info.get("onset") or info["effective"]), pd.Timestamp(info["expires"])
        if ends <= begins:
            continue
        begins, ends = begins.tz_convert("UTC"), ends.tz_convert("UTC")
        sender = a["sender"].split("@")[0]
        office = OFFICES.get(sender, sender)
        place = _place(info)
        english = said.get("en", {})
        geom = outline(info["area"])
        ext_id = f"{office}:{hazard}:{place}:{begins:%Y%m%dT%H%M}"
        out[ext_id] = {
            "type": TYPES.get(hazard or 0, "warning_other"),
            "ext_id": ext_id,
            "t_start": begins,
            "t_end": ends,
            "wkt": geom,
            "geom_quality": "approximate" if geom else "unknown",
            "severity": min(level, 4) - 1,
            "attrs": {
                "identifier": a["identifier"],
                "issued": pd.Timestamp(a["sent"]).tz_convert("UTC"),
                "issuer": info.get("senderName"),
                "office": office,
                "area": place,
                "area_en": _place(english) if english else None,
                "headline_sl": said["sl"].get("event") if "sl" in said else None,
                "headline_en": english.get("event"),
                "text_sl": said["sl"].get("description") if "sl" in said else None,
                "text_en": english.get("description"),
                "advice_sl": said["sl"].get("instruction") if "sl" in said else None,
                "advice_en": english.get("instruction"),
                "certainty": info.get("certainty"),
                "web": info.get("web"),
                "ended_early": False,
            },
        }
    return list(out.values())


def parse(path: Path) -> Parsed:
    """One stored poll, ``raw/meteoalarm/files/<day>/warnings_<stamp>.json.gz``."""
    got = rows(gzip.decompress(path.read_bytes()))
    columns = ["type", "ext_id", "t_start", "t_end", "wkt", "geom_quality", "severity", "attrs"]
    return Parsed(pd.DataFrame(got, columns=columns), rows_read=len(got))


_MISSING = "s.source_id = e.source_id AND s.name = %(source)s AND e.last_seen < %(at)s AND e.t_end > %(at)s"


def close(conn: psycopg.Connection[Any], path: Path) -> int:
    """End what the poll no longer has though its time is not over. An old poll read late ends nothing
    that a newer one still showed."""
    params = {"source": SOURCE, "at": poll_time(path)}
    never = conn.execute(
        f"DELETE FROM event e USING source s WHERE {_MISSING} AND e.t_start >= %(at)s", params
    ).rowcount
    ended = conn.execute(
        f"""UPDATE event e SET t_end = %(at)s, attrs = e.attrs || '{{"ended_early": true}}' FROM source s WHERE {_MISSING}""",
        params,
    ).rowcount
    return int(never + ended)
