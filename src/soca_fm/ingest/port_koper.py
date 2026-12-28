"""Noise and dust in the port of Koper, live (D-211).

GET https://zivetispristaniscem.si/   the front page of the port's own site, 25 kB compressed, asked every 15 minutes

It shows the last value of each instrument, in three blocks that have a date and a time of their own (local time):

- **Noise** in dB(A) at Ankaran, Koper and Bertoki. The meters stand inside the port. The page says that the values are
  informative, "saj ne izkazujejo stanja hrupa pred prvimi stanovanjskimi objekti": they do not tell how loud it is at
  the first houses. So they are compared with no limit value. Over what time a value is taken is not said.
- **Sea** at the port's station, **kept raw only**: on 2026-12-24 the surface current changed from one look to the next
  while the block still said 5:00, so the moment that a value belongs to is not known.
- **Dust** in µg/m³ at Koper; Ankaran and Markovec showed "--". Which particles is not said, so this is not PM10. It
  changes abruptly, and why is not known.

In clean air the page says "<" and a number: less than the instrument can tell. That is kept as the number with the flag
``below_detection`` (D-199), never as 0 and never without the flag. Any other text is left out and logged.

A value has the time of its block, so an old value never looks new. The same time read twice is one value: the poller
keeps the last reading for each series and time. All values are raw. The port publishes neither positions nor a history:
there are no points on the map, and our archive starts with the job.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import logging
import re
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from ._resting import RestingPoller
from .contract import Connector, Options, Product
from .http import calm_session
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "port_koper"
DOMAIN = "aq"
DESCRIPTION = "Port of Koper: noise and dust, live"
AUTH = None
URL = "https://zivetispristaniscem.si/"
PROVENANCE = dict(
    publisher="Luka Koper, pristaniški in logistični sistem, d.d.",
    landing=URL + "zeleno-pristanisce/",
    endpoints=[URL],
    docs=None,
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url=URL,
    attribution="© Luka Koper d.d., https://zivetispristaniscem.si",
    conditions=["with a login only (D-211)", "noise: informative, measured inside the port, not at the houses"],
    notes="No terms of use on the site (looked for on 2026-12-24), robots.txt leaves the page open. Raw values.",
    watch=["Luka Koper states no licence and has not been asked yet"],
    checked="2026-12-24",
)
EVERY = dt.timedelta(minutes=15)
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
            title="Port of Koper: noise and dust",
            feeds={"page": dt.timedelta(hours=3)},
        )
    ],
)
ZONE = "Europe/Ljubljana"
AHEAD = pd.Timedelta(minutes=10)  # their clock before ours


class Sensor(NamedTuple):
    station: str
    name: str
    variable: str
    label: str
    units: dict[str, str]  # unit on the page: ours


def _noise(place: str) -> Sensor:
    return Sensor(f"noise_{place.lower()}", f"Luka Koper, hrup {place}", "noise", "Noise level", {"dB(A)": "dB(A)"})


def _dust(code: str, place: str) -> Sensor:
    return Sensor(f"dust_{code}", f"Luka Koper, prah {place}", "dust", "Dust in the air", {"µg/m³": "µg/m³"})


BLOCKS: dict[str, dict[str, Sensor]] = {
    "noise": {"ankaran": _noise("Ankaran"), "koper": _noise("Koper"), "bertoki": _noise("Bertoki")},
    "dust": {
        "ankaran_air": _dust("ankaran", "Ankaran"),
        "koper_air": _dust("koper", "Koper"),
        "markovec_air": _dust("markovec", "Markovec"),
    },
}
SEA = "sea"  # kept raw only
BELOW = "below_detection"
_CLOCK = re.compile(r"(\d{1,2})\. ?(\d{1,2})\. ?(\d{4}) (\d{1,2}):(\d{2})")
_VALUE = re.compile(r"(-?|< ?)(\d+(?:[.,]\d+)?) ?(.*)")
_POINT = re.compile(r'<div id="(\w+)"[^>]*>(.*?)</span>', re.S)
_ROW = re.compile(r"<tr>\s*<th>(.*?)</th>\s*<td[^>]*>(.*?)</td>\s*</tr>", re.S)


def _text(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("μ", "µ").split())


def read(page: str) -> dict[str, tuple[str, dict[str, str]]]:
    """The page -> {block: (its date and time, {name on the page: text of the value})}; the sea with all its rows."""
    out: dict[str, tuple[str, dict[str, str]]] = {}
    for part in page.split("Datum zadnje posodobitve")[1:]:
        clock = _CLOCK.search(_text(part[:1500]))
        points = {k: _text(v.rsplit("<span", 1)[-1].split(">", 1)[-1]) for k, v in _POINT.findall(part)}
        found = {block: {k: v for k, v in points.items() if k in sensors} for block, sensors in BLOCKS.items()}
        found[SEA] = {_text(k): _text(v) for k, v in _ROW.findall(part)}
        for block, values in found.items():
            if values and clock and block not in out:
                day, month, year, hour, minute = map(int, clock.groups())
                out[block] = (f"{year}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}", values)
                break
    if not out.keys() & BLOCKS.keys():
        raise ValueError("the page has none of the blocks that are known")
    if missing := sorted({*BLOCKS, SEA} - out.keys()):
        log.warning("[%s] not on the page: %s", NAME, ", ".join(missing))
    return out


def moment(clock: str, asked: pd.Timestamp) -> pd.Timestamp:
    """The local time in UTC; in the hour that comes twice in October the later one that is not ahead of us."""
    found = {pd.Timestamp(clock).tz_localize(ZONE, ambiguous=s, nonexistent="NaT") for s in (True, False)}
    past = [t.tz_convert("UTC") for t in found if t is not pd.NaT and t <= asked + AHEAD]
    if not past:
        raise ValueError(f"the time {clock} is ahead of ours ({asked:%Y-%m-%d %H:%M} UTC) or does not exist")
    return max(past)


def parse(blocks: dict[str, Any], asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    rows, metas = [], []
    for block in BLOCKS.keys() & blocks.keys():
        clock, values = blocks[block]
        try:
            at = moment(clock, asked)
        except ValueError as e:  # the other blocks have clocks of their own
            log.error("[%s] %s: %s", NAME, block, e)
            continue
        for name, text in values.items():
            s, m = BLOCKS[block][name], _VALUE.fullmatch(text)
            if m is None:
                if not text.startswith("--"):
                    log.error("[%s] not a value: %s = %r", NAME, name, text)
                continue
            sign, number, unit = m[1].strip(), float(m[2].replace(",", ".")), m[3]
            if sign == "<" and number == 0:  # says nothing, and would read as a measured 0
                log.error("[%s] not a value: %s = %r", NAME, name, text)
                continue
            if unit not in s.units:
                log.error("[%s] a unit that is not known: %s = %r", NAME, name, text)
                continue
            key = f"{NAME}:{s.station}:{s.variable}"
            rows.append((key, at, -number if sign == "-" else number, BELOW if sign == "<" else ""))
            extra = {
                "label": s.label,
                "covariate_type": "past",
                "timestamp_note": "UTC, from the time that the page gives for this block (local time)",
            }
            if s.variable == "noise":
                extra["note"] = "informative; inside the port, not at the houses; averaging time not stated"
            metas.append(
                SeriesMeta(
                    key,
                    domain="aq",
                    station_id=s.station,
                    station_name=s.name,
                    variable=s.variable,
                    unit=s.units[unit],
                    time_label="instant",
                    time_source="feed",
                    extra=extra,
                )
            )
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value", "quality_flag"]), metas


class Port(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"page": FeedSpec(every=EVERY, raw_every=1)}

    def __init__(self, session: Any = None):
        self.session = session

    def fetch(self, feed: str) -> bytes | None:
        session = self.session or calm_session()
        blocks = read(self.answer(session.get(URL, timeout=30, allow_redirects=False)).content.decode("utf-8"))
        return json.dumps(blocks, ensure_ascii=False).encode()  # all of it is kept raw, the sea too

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        return parse(json.loads(payload), fetched_at)


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Port().run_product(opts.once)
