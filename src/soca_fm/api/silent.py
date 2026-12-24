"""Official live stations that bring nothing any more, on the page of missing data (D-204).

The counts of ``soca_fm.completeness`` need days to learn what is usual, and the alerts give a series up after seven
days. This list needs neither: a station is silent once its newest value is older than a day, however new it is to us.
"""

from __future__ import annotations

import datetime as dt
import gzip
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import psycopg

from soca_fm import admins_only
from soca_fm.store.queries import missing as queries

from .access import Access

Conn = psycopg.Connection[Any]
# The feeds with stations that report all day. By name: an archive, or a register of prices, has places too, and
# nobody waits for them.
FEEDS = {
    "arso_live": ("obs", "hydro", "aq"),
    "nap": ("weather_dars", "weather_drsi1", "weather_drsi2", "wind"),
    "radioaktivnost": ("",),
}
DAY = dt.timedelta(days=1)
ENOUGH = 12  # files of the last day, of 48; with fewer nothing is said of what the provider gave

# Where a station stands in ARSO's own files: the kind of file, and how it names a station
_IN_FILE = {
    "obs": ("meteo", rb"<domain_(?:meteosiId|shortTitle)>([^<]*)<"),
    "hydro": ("hydro", rb'sifra="([^"]*)"'),
}


def _instant(path: Path) -> dt.datetime | None:
    """The time in a name such as meteo_20261224T0612.xml.gz (UTC)."""
    m = re.search(r"_(\d{8}T\d{4})\.", path.name)
    return dt.datetime.strptime(m[1] + "+0000", "%Y%m%dT%H%M%z") if m else None


def _read(path: Path) -> bytes:
    raw = path.read_bytes()
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


@lru_cache(maxsize=200)  # a file does not change, and two kinds of them have 48 a day
def _listed(path: Path, feed: str) -> frozenset[str]:
    """The stations named in a file of ARSO, with values or without."""
    return frozenset(code.decode("utf-8", "replace").strip("_ ") for code in re.findall(_IN_FILE[feed][1], _read(path)))


@lru_cache(maxsize=200)
def _newest(path: Path, feed: str) -> dict[str, dt.datetime]:
    """Of each station with a value in a file of ARSO: the time of its newest one."""
    from soca_fm.ingest import arso_live
    from soca_fm.ingest.xmlsafe import fromstring

    parse: Any = arso_live.parse_meteo if feed == "obs" else arso_live.parse_hydro
    values = parse(fromstring(_read(path)))[0]
    word = 2 if feed == "obs" else 3
    found: dict[str, dt.datetime] = values.timestamp.groupby(values.series_id.str.split(":").str[word]).max().to_dict()
    return found


def _in_arso(feed: str, code: str, since: dt.datetime, now: dt.datetime) -> str | None:
    """``absent``: in no file that ARSO gave us in the last day. ``empty``: it is in them, without a value newer than
    ours. None: not known, as too few files are here, or it did bring values and the fault may be ours."""
    from soca_fm.ingest import common

    kind = _IN_FILE[feed][0]
    folder = Path(common.DATA_DIR) / "raw/arso_live/files" / kind
    paths = tuple(p for p in sorted(folder.glob(f"*/{kind}_*")) if (at := _instant(p)) and now - DAY <= at <= now)
    if len(paths) < ENOUGH:
        return None
    try:
        there = [p for p in paths if code in _listed(p, feed)]
        if not there:
            return "absent"
        if any((at := _newest(p, feed).get(code)) and at > since for p in there):
            return None
    except (OSError, EOFError, ValueError, SyntaxError):
        return None
    return "empty"


def _why(row: dict[str, Any], now: dt.datetime) -> str | None:
    if row["source"] != "arso_live" or row["feed"] not in _IN_FILE or len(row["codes"]) != 1:
        return None
    return _in_arso(row["feed"], row["codes"][0], row["since"], now)


def stations(conn: Conn, access: Access, now: dt.datetime) -> dict[str, Any]:
    """A line per silent station, those that fell silent last first; one line for a feed that is silent as a whole."""
    hidden = frozenset() if access.everything and access.via != "token" else admins_only.NAMES
    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in queries.newest(conn, access, sorted(set(FEEDS) - hidden)):
        if r["feed"] in FEEDS[r["source"]]:
            by[r["source"], r["feed"]].append(r)
    out = []
    for (source, feed), all_ in by.items():
        mute = [r for r in all_ if now - r["since"] > r["patience"]]
        line = {"source": source, "feed": feed, "of": len(all_)}
        if len(mute) == len(all_) > 1:
            since = max(r["since"] for r in mute)
            out.append({**line, "place": None, "name": None, "silent": len(mute), "since": since, "why": None})
            continue
        out += [
            {**line, "place": r["place"], "name": r["name"], "silent": 1, "since": r["since"], "why": _why(r, now)}
            for r in mute
        ]
    out.sort(key=lambda r: (-r["since"].timestamp(), r["source"], r["feed"], r["name"] or ""))
    return {"stations": out}
