"""Groundwater along the border Mura in Styria (Austria), live: 21 wells of the Hydrographic Service (D-226).

GET https://egov.stmk.gv.at/at.gv.stmk.hydavis.service-p/rest/hydavis/station/download/grundwasserstand

The open data interface of Land Steiermark gives one file per quantity for its whole network, with the last 36 hours, about
0.85 MB. It sends neither an ETag nor a time of change. We take the wells within about 5 km of the river where it is the
border, opposite Apače and Gornja Radgona: the same gravel plain as ours, so they can tell something of our side.

- **Late values:** hours older than a day are there nearly all; of the last 24 hours many wells have every third one only.
  The rest comes later. So the whole file is read each time, and only what is new or changed is stored.
- **Every three hours.** The 36 hours in the file cover ten missed rounds for what comes at once, and two or three for the
  hours that come a day late. After a refusal nothing is asked for 24 hours.
  The server now and then closes the connection without an answer: then, and after a 5xx, it is asked once more after 10 s.
- **Height:** metres above the Adriatic, in the Austrian system (m ü. A.). Not to be compared to the centimetre with ARSO's.
- **Time:** the interface gives no zone. It is read as Central European Time without summer time, as Austrian hydrographic
  services have it. Were it summer time, values would lie an hour ahead of us from 28 March 2027 on: such are left out and
  logged as an error.
- **Raw data,** which the publisher has not checked.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any, ClassVar

import pandas as pd

from ._resting import RestingPoller
from .contract import Connector, Options, Product
from .http import calm_session, fetch
from .meta import SeriesMeta
from .poller import FeedSpec
from .updates import _save_state

log = logging.getLogger("soca_fm.ingest")

NAME = "styria_hydro"
DOMAIN = "hydro"
DESCRIPTION = "Groundwater along the border Mura in Styria (Austria), live"
AUTH = None
API = "https://egov.stmk.gv.at/at.gv.stmk.hydavis.service-p/rest/hydavis/station/download/"
PROVENANCE = dict(
    publisher="Amt der Steiermärkischen Landesregierung, Abteilung 14, Hydrografischer Dienst",
    landing="https://www.hydrografie.steiermark.at/cms/ziel/184897872/DE/",
    endpoints=[API + "grundwasserstand"],
    docs="http://app.hydrographie.steiermark.at/berichte/ogd.pdf",
    licence="CC BY 4.0, stated for the interface and in each of its records",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="CC-BY-4.0: Land Steiermark - data.gv.at",
    notes="Unchecked raw data; the publisher gives no warranty.",
    watch=[],
    checked="2026-12-25",
)
EVERY = dt.timedelta(hours=3)
ZONE = "Etc/GMT-1"  # UTC+1 all year; to be checked after 28 March 2027 (D-226)
AHEAD = pd.Timedelta(minutes=5)
KEEP = pd.Timedelta(days=3)  # how long a value is remembered; the file has 36 hours
VARIABLE, UNIT, LABEL = "gw_level_m_asl", "m a.s.l.", "Groundwater level (height above sea level)"
# the publisher's numbers (dbmsNr) of the wells within about 5 km of the border Mura (D-226)
WELLS = frozenset(
    (
        6002175, 6002204, 6002578, 6002580, 6002688, 6002689, 6002691, 6002692, 6002696, 6003371,
        6003374, 6003375, 6003379, 6003382, 6003397, 6003461, 6003495, 6003526, 6003676, 6003724,
        6003725,
    )
)  # fmt: skip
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
            title="Groundwater along the border Mura in Styria",
            feed_limit=dt.timedelta(hours=12),
        )
    ],
    default=("live",),
)


def wells(payload: bytes) -> list[dict[str, Any]]:
    """The records of our wells, also of those without a value just now."""
    found = [m for part in json.loads(payload) for m in part["messstellen"] if m["eigenschaften"]["dbmsNr"] in WELLS]
    if not found:
        raise ValueError("none of our wells is in the answer")
    for m in found:
        if (unit := m["einheiten"].get("grundwasserstand")) != "m.ü.A.":
            raise ValueError(f"well {m['eigenschaften']['dbmsNr']}: the unit {unit!r} is not known")
    return found


def described(m: dict[str, Any]) -> SeriesMeta:
    p, at = m["eigenschaften"], m["geometrie"]["koordinaten"]
    return SeriesMeta(
        f"{NAME}:{p['dbmsNr']}:{VARIABLE}",
        domain=DOMAIN,
        station_id=str(p["dbmsNr"]),
        station_name=" ".join(p["messstellenBezeichnung"].split()),
        variable=VARIABLE,
        unit=UNIT,
        period="1 hour",
        statistic="instant",
        time_label="instant",
        time_source="feed",
        lat=at["breite"],
        lon=at["laenge"],
        extra={
            "label": LABEL,
            "country": "AT",
            "kind": "ground",
            "covariate_type": "past",
            "operator": p["zustaendig"],
            "height_system": "m above the Adriatic (Austria)",
            "timestamp_note": "UTC; the publisher states no time zone, read as UTC+1 all year",
        },
    )


class Wells(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"level": FeedSpec(every=EVERY, raw_every=1)}

    def __init__(self, session: Any = None):
        self.session = session
        self.held: dict[str, dict[str, float]] | None = None  # {series: {time: value}} as of the last answer

    def fetch(self, feed: str) -> bytes | None:
        session = self.session or calm_session(only_dropped=True)  # a new one each round: three hours are long
        r = fetch(session, API + "grundwasserstand", attempts=1, timeout=120, allow_redirects=False)
        return self.answer(r).content

    def _held(self) -> dict[str, dict[str, float]]:
        try:
            return json.loads((self.root / "held.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        """What the answers before did not have, or had with another value."""
        found = wells(payload)
        if silent := len(WELLS) - len({m["eigenschaften"]["dbmsNr"] for m in found}):
            log.warning("[%s] %d of our wells are not in the answer", NAME, silent)
        metas, rows = [described(m) for m in found], []
        for meta, m in zip(metas, found, strict=True):
            rows += [(meta.series_id, w["datum"], w["wert"]) for w in m["werte"] if w["wert"] is not None]
        df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], format="ISO8601").dt.tz_localize(ZONE).dt.tz_convert("UTC")
        df["value"] = df["value"].astype(float).round(3)  # millimetres
        if (ahead := df["timestamp"] > fetched_at + AHEAD).any():
            log.error("[%s] %d values are ahead of us and left out: is the time zone right?", NAME, int(ahead.sum()))
            df = df[~ahead]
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
        return n


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Wells().run_product(opts.once)
