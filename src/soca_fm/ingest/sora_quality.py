"""Water of the Poljanska Sora at Zminec, live: oxygen, temperature, pH and redox potential of local sensors (D-232).

GET <SOCA_FM_SORA_QUALITY_URL>/api/water-quality/series?range=24h      five series, 36 kB, asked every 15 minutes

The address is a setting of the installation: the page is a trial of its operator and not announced, so neither this file nor
a log line names it.

- **What:** two probes in the river, one reading each every 10 minutes: oxygen (mg/L and % of saturation) with the
  temperature of the water, and pH with the redox potential. Oxygen and redox come in whole numbers.
- **The last 24 hours each time,** and only what is new or changed is stored, so a missed round loses nothing. After more than
  23 hours without a round, and at the very start, the last 30 days once: the longest that the page offers for these.
- **History:** from 10 December 2026, with days missing (11 to 14, 15 to 21, 23 to 30 December). The page has no more.
- **Time:** local, without a zone. Seen on 2026-12-30 against the page's own clock in UTC. The hour that comes twice in October
  cannot be told apart and is left out.
- **Indicative:** the operator says that these are no official assessment of the state of the river. How the probes are
  calibrated is not said.
- **Place:** the page names Zminec and ARSO's gauge there. We put the probes at the gauge: assumed, not known.
- **Not taken:** level, flow and temperature of ARSO's gauge, which the page shows too and ``arso_live`` has.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any, ClassVar, NamedTuple

import pandas as pd
import requests

from . import common
from ._resting import RestingPoller
from .contract import Connector, Options, Product
from .http import _error_name, calm_session
from .meta import SeriesMeta
from .poller import FeedSpec
from .updates import _save_state

log = logging.getLogger("soca_fm.ingest")

NAME = "sora_quality"
DOMAIN = "hydro"
DESCRIPTION = "Water of the Poljanska Sora at Zminec, local sensors, live"
AUTH = "SOCA_FM_SORA_QUALITY_URL (address of the operator's page)"
PROVENANCE = dict(
    publisher="Operator of the local sensors at Zminec",
    landing=None,
    unnamed="the operator's page is a trial and not announced: its address is a setting of the installation (D-232)",
    endpoints=[],
    docs=None,
    licence="not stated by the publisher; cooperation in preparation",
    licence_short="not stated",
    licence_url=None,
    attribution="Local sensors on the Poljanska Sora at Zminec",
    conditions=["with a login only (D-232)", "indicative: no official assessment of the state of the river"],
    notes="No terms on the page and no robots.txt (looked for on 2026-12-30). Raw values, unchecked.",
    watch=["licence and exact place of the sensors are to be settled with the operator"],
    checked="2026-12-30",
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
            title="Water of the Poljanska Sora at Zminec",
            feed_limit=dt.timedelta(hours=3),
        )
    ],
)
SETTING = "SOCA_FM_SORA_QUALITY_URL"
PATH = "/api/water-quality/series"
ZONE = "Europe/Ljubljana"
AHEAD = pd.Timedelta(minutes=10)  # their clock before ours
GAP = pd.Timedelta(hours=23)  # after so long without an answer the last 24 hours may not reach back far enough
KEEP = pd.Timedelta(days=2)  # how long a value is remembered; the usual answer has one day
STATION, PLACE = "zminec", "Poljanska Sora, Zminec (lokalni senzorji)"
LAT, LON = 46.15304, 14.29021  # of ARSO's gauge Zminec


class Field(NamedTuple):
    variable: str
    unit: str  # on the page
    label: str
    ours: str = ""  # our unit, if another


FIELDS = {
    "OXYGEN_CONCENTRATION": Field("oxygen", "mg/L", "Oxygen in the Poljanska Sora"),
    "OXYGEN_SATURATION": Field("oxygen_saturation", "%", "Saturation of the Poljanska Sora with oxygen"),
    "WATER_TEMPERATURE": Field("water_temp_c", "°C", "Water temperature of the Poljanska Sora"),
    "PH": Field("ph", "", "pH of the Poljanska Sora", "1"),
    "REDOX": Field("redox_mv", "mV", "Redox potential of the Poljanska Sora"),
}


def described(f: Field) -> SeriesMeta:
    return SeriesMeta(
        f"{NAME}:{STATION}:{f.variable}",
        domain=DOMAIN,
        station_id=STATION,
        station_name=PLACE,
        variable=f.variable,
        unit=f.ours or f.unit,
        period="10 minutes",
        statistic="instant",
        time_label="instant",
        time_source="feed",
        lat=LAT,
        lon=LON,
        coord_source="approximate: that of ARSO's gauge Zminec; the place of the sensors is assumed",
        extra={
            "label": f.label,
            "kind": "surface",
            "river": "Poljanska Sora",
            "covariate_type": "past",
            "note": "unchecked values of local sensors; the place is assumed",
            "timestamp_note": "UTC, from the local time that the page gives without a zone",
        },
    )


def read(payload: bytes, asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """An answer -> all values in it, and what they are. A field or unit that is not known is left out and logged."""
    frames, metas = [], []
    for s in json.loads(payload)["series"]:
        f = FIELDS.get(s["fieldName"])
        if f is None or (s.get("unit") or "") != f.unit:
            log.error("[%s] a field that is not known is left out: %s [%s]", NAME, s["fieldName"], s.get("unit"))
            continue
        metas.append(described(f))
        rows = [
            (metas[-1].series_id, p["observedAt"], float(p["value"])) for p in s["points"] if p["value"] is not None
        ]
        frames.append(pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]))
    if not metas:
        raise ValueError("none of the fields is known")
    df = pd.concat(frames, ignore_index=True)
    local = pd.to_datetime(df["timestamp"], format="ISO8601")
    df["timestamp"] = local.dt.tz_localize(ZONE, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    if (ahead := df["timestamp"] > asked + AHEAD).any():
        log.error("[%s] %d values are ahead of us and left out: is the time still local?", NAME, int(ahead.sum()))
        df = df[~ahead]
    return df.dropna(subset=["timestamp"]).reset_index(drop=True), metas


class Sensors(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"water": FeedSpec(every=EVERY, raw_every=1)}

    def __init__(self, session: Any = None):
        self.session = session
        self.held: dict[str, dict[str, float]] | None = None  # {series: {time: value}} as of the last answer

    def fetch(self, feed: str) -> bytes | None:
        last = self._notes().get("answered")
        far = last is None or self.now() - pd.Timestamp(last) > GAP
        url = common.config.secret(SETTING).rstrip("/") + PATH
        session = self.session or calm_session(only_dropped=True)
        try:
            r = session.get(url, params={"range": "30d" if far else "24h"}, timeout=60, allow_redirects=False)
        except requests.RequestException as e:  # its text holds the address
            raise RuntimeError(f"no answer: {_error_name(e)}") from None
        if r.status_code >= 500:  # so does that of raise_for_status
            raise RuntimeError(f"no answer: HTTP {r.status_code}")
        return self.answer(r).content

    def _held(self) -> dict[str, dict[str, float]]:
        try:
            return json.loads((self.root / "held.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        """What the answers before did not have, or had with another value."""
        df, metas = read(payload, fetched_at)
        held, new = self._held(), []
        for key, t, value in df.itertuples(index=False):
            new.append(held.get(key, {}).get(t.isoformat()) != value)
            held.setdefault(key, {})[t.isoformat()] = value
        oldest = (fetched_at - KEEP).isoformat()
        self.held = {k: {t: v for t, v in seen.items() if t >= oldest} for k, seen in held.items()}
        return df[pd.Series(new, index=df.index, dtype=bool)].reset_index(drop=True), metas

    def poll_feed(self, feed: str, state: dict) -> int:
        self.held = None
        n = super().poll_feed(feed, state)
        if self.held is not None:  # only now are the values on the disk
            _save_state(self.root / "held.json", self.held)
            self._note(answered=self.now().isoformat())
        return n


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Sensors().run_product(opts.once)
