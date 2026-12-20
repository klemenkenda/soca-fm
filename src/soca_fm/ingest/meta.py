"""Series metadata in one form (plan 09 step 5; the field names are those of plan 05 section C).

A connector describes a series with ``SeriesMeta``; ``write_series_meta`` takes these or the dicts
of the older connectors. The fixed fields:

    series_id      the series key
    station_id     the provider's code of the place (station, counter, zone, point)
    station_name   its name
    variable       what is measured
    unit           unit of the stored value
    period         length of the interval a value stands for: "15 minutes", "1 hour", "1 day",
                   "1 month", ... ; None for irregular series and single instants
    statistic      mean, sum, min, max, instant, ... over that period
    time_label     what the timestamp means: instant, period_start, period_end, local_day
    time_source    where the timestamp comes from: feed (the provider) or fetch (our clock)
    lat, lon       numbers (WGS84) or None
    coord_source   where the position comes from, when it is not the provider's own

Everything else a connector wants to keep goes into ``extra`` and is written beside the fixed
fields. During the change-over ``aliases`` repeats a fixed field under the name older readers
expect (``{"station": "station_id", "freq": "period"}``); see D-029.
"""

from __future__ import annotations

import dataclasses
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("soca_fm.ingest")

FIXED = (
    "series_id",
    "station_id",
    "station_name",
    "variable",
    "unit",
    "period",
    "statistic",
    "time_label",
    "time_source",
    "lat",
    "lon",
    "coord_source",
)
TIME_LABELS = ("instant", "period_start", "period_end", "local_day")
TIME_SOURCES = ("feed", "fetch")
_PERIOD = re.compile(r"^[1-9]\d* (second|minute|hour|day|week|month|year)s?$")
# spellings found in the files written so far -> the one spelling (plan 05 step 9)
_UNITS = {
    "s": "second",
    "sec": "second",
    "min": "minute",
    "t": "minute",
    "h": "hour",
    "d": "day",
    "w": "week",
    "m": "month",
    "mo": "month",
    "y": "year",
    "a": "year",
}
_ISO = re.compile(r"^P(?:(\d+)([YMWD]))$|^PT(\d+)([HMS])$")
_ISO_UNITS = {"Y": "year", "M": "month", "W": "week", "D": "day", "H": "hour", "S": "second"}

# Names that the older connectors write at the top level and that mean something to a reader
# (plan 05 section C lists them as aliases). Other names in a plain dict draw one warning per source.
KNOWN_LEGACY = frozenset(
    {
        "datex_type",  # nap: the DATEX II type of the measurement, in the records since the first poll
        "source",
        "domain",
        "region",
        "covariate_type",
        "description",
        "freq",
        "name",
        "station",
        "site",
        "site_name",
        "point_id",
        "point_name",
        "zone",
        "zone_name",
        "region_name",
        "label",
        "sampling_point",
        "station_code",
        "station_pk",
        "meter",
        "point_key",
        "pollutant",
        "param",
        "band",
        "timestamp_note",
        "timestamp_means",
        "elevation",
        "alt",
        "altitude",
        "approx",
        "dataset",
        "table",
        "table_title",
        "dims",
        "product",
        "kind",
        "river",
        "basin",
        "municipality",
        "country",
        "type",
        "title",
        "url",
        "note",
        "notes",
        "quality_flags",
    }
)
_warned: set[tuple[str, str]] = set()


def period(spelling) -> str | None:
    """Any of the spellings in use ("1D", "1d", "15min", "P10D", "1 day") -> the one spelling;
    None for irregular or unknown ones ("~5min", "1-2min", "irregular", None)."""
    if spelling is None:
        return None
    s = str(spelling).strip()
    if _PERIOD.match(s):
        n, unit = s.split(" ")
        return f"{n} {unit.rstrip('s')}{'s' if int(n) != 1 else ''}"
    m = _ISO.match(s)
    if m:
        n, u = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        unit = "minute" if (m.group(3) and u == "M") else _ISO_UNITS[u]
        return f"{int(n)} {unit}{'s' if int(n) != 1 else ''}"
    m = re.fullmatch(r"(\d+)\s*([A-Za-z]+)", s)
    if not m:
        return None
    n, u = int(m.group(1)), m.group(2)
    unit = {
        "M": "month",
        "MS": "month",
        "ME": "month",
        "Y": "year",
        "YS": "year",
        "A": "year",
        "T": "minute",
        "W": "week",
        "D": "day",
        "H": "hour",
        "S": "second",
    }.get(u) or _UNITS.get(u.lower())
    if unit is None or n < 1:
        return None
    return f"{n} {unit}{'s' if n != 1 else ''}"


def _number(x, what: str, sid: str):
    if x is None:
        return None
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise TypeError(f"{sid}: {what} must be a number or None, not {type(x).__name__} {x!r}")
    x = float(x)
    return x if x == x and abs(x) != float("inf") else None


@dataclass
class SeriesMeta:
    series_id: str
    station_id: str | None = None
    station_name: str | None = None
    variable: str | None = None
    unit: str | None = None
    period: str | None = None
    statistic: str | None = None
    time_label: str | None = None
    time_source: str | None = None
    lat: float | None = None
    lon: float | None = None
    coord_source: str | None = None
    domain: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)  # old name -> fixed field repeated under it

    def __post_init__(self):
        if not isinstance(self.series_id, str) or not self.series_id:
            raise ValueError("series_id must be a non-empty string")
        sid = self.series_id
        self.lat, self.lon = _number(self.lat, "lat", sid), _number(self.lon, "lon", sid)
        if self.lat is not None and not -90 <= self.lat <= 90:
            raise ValueError(f"{sid}: lat {self.lat} out of range")
        if self.lon is not None and not -180 <= self.lon <= 180:
            raise ValueError(f"{sid}: lon {self.lon} out of range")
        if self.period is not None and not _PERIOD.match(self.period):
            raise ValueError(
                f"{sid}: period {self.period!r} is not spelled like '15 minutes' or '1 day' "
                f"(meta.period() converts the older spellings)"
            )
        if self.time_label is not None and self.time_label not in TIME_LABELS:
            raise ValueError(f"{sid}: time_label {self.time_label!r} not in {TIME_LABELS}")
        if self.time_source is not None and self.time_source not in TIME_SOURCES:
            raise ValueError(f"{sid}: time_source {self.time_source!r} not in {TIME_SOURCES}")
        if self.station_id is not None and not isinstance(self.station_id, str):
            self.station_id = str(self.station_id)
        clash = (set(self.extra) | set(self.aliases)) & (set(FIXED) | {"domain"})
        if clash:
            raise ValueError(f"{sid}: {sorted(clash)} are fixed fields, not extra ones")
        bad = [v for v in self.aliases.values() if v not in FIXED]
        if bad:
            raise ValueError(f"{sid}: aliases point at {bad}, which are not fixed fields")

    def record(self) -> dict:
        """The line written to series.jsonl: fixed fields that are set, the old names, the extras."""
        out = {"series_id": self.series_id}
        if self.domain is not None:
            out["domain"] = self.domain
        for f in FIXED[1:]:
            v = getattr(self, f)
            if v is not None:
                out[f] = v
        for old, fixed in self.aliases.items():
            v = getattr(self, fixed)
            if v is not None:
                out[old] = v
        out.update(self.extra)
        return out


def validate_record(rec: dict) -> SeriesMeta:
    """A record as written (dict) -> SeriesMeta; raises when the fixed fields are not valid."""
    known = {f.name for f in dataclasses.fields(SeriesMeta)} - {"extra", "aliases"}
    return SeriesMeta(
        **{k: v for k, v in rec.items() if k in known},
        extra={k: v for k, v in rec.items() if k not in known and k != "source"},
    )


def _coord(x):
    """Coordinates of the older connectors: numbers stay, numeric text becomes a number."""
    if isinstance(x, str):
        try:
            return float(x.replace(",", "."))
        except ValueError:
            return x
    return x


def to_records(source: str, records: Iterable) -> list[dict]:
    """What ``write_series_meta`` stores: SeriesMeta as its record; a dict as it is, with numeric
    text in ``lat``/``lon`` made a number and one warning per source for names nobody knows."""
    out = []
    for r in records:
        if isinstance(r, SeriesMeta):
            out.append(r.record())
            continue
        r = dict(r)
        for c in ("lat", "lon"):
            if c in r:
                v = _coord(r[c])
                if isinstance(v, str) and (source, c) not in _warned:
                    _warned.add((source, c))
                    log.warning("[%s] metadata: %s is not a number: %r (%s)", source, c, v, r.get("series_id"))
                r[c] = v
        unknown = sorted(k for k in r if k not in FIXED and k not in KNOWN_LEGACY)
        if unknown and (source, "names") not in _warned:
            _warned.add((source, "names"))
            log.warning(
                "[%s] metadata: names outside the fixed set: %s (use SeriesMeta(extra=...))", source, ", ".join(unknown)
            )
        out.append(r)
    return out


def write_series_meta(source: str, records: Iterable):
    """Merge records into raw/<source>/series.jsonl (see ``common.write_series_meta``)."""
    from .common import write_series_meta as _write

    return _write(source, records)
