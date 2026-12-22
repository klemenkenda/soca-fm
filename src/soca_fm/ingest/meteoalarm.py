"""Official warnings for Slovenia: ARSO's weather, avalanche and flood warnings, from MeteoAlarm's feed.

Feed: https://feeds.meteoalarm.org/api/v1/warnings/feeds-slovenia (JSON, no auth), the CAP messages of
  ARSO's two services: weather (sender dezurni.prognostik, six regions and the sea, Slovenian and
  English) and waters (hidroprognoza.arso, river areas, English only), each with the outline of
  its area. One feed in place of ARSO's own pages: those give weather only, a file per region and hazard.

A message that another one replaced leaves the feed at once; one that ran out stays for about four
days. So a warning that is missing before its end was replaced or withdrawn (``events/warnings.py``
works with that), and polls may be missed for days without losing what was in force.

Each run stores the payload as it came, files/<yyyymmdd>/warnings_<stamp>.json.gz, but only when a
message came or went since the last stored one. No series: the warnings are events.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import logging

from .common import get_session, save_raw, source_dir
from .contract import Connector, Options, Product

NAME = "meteoalarm"
DOMAIN = "meteo"
DESCRIPTION = "Official warnings of ARSO (weather, avalanches, floods) from MeteoAlarm, as events"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO), through EUMETNET MeteoAlarm",
    landing="https://meteoalarm.org/en/live/region/SI",
    endpoints=["https://feeds.meteoalarm.org/api/v1/warnings/feeds-slovenia"],
    docs="https://feeds.meteoalarm.org/",
    licence="CC BY 4.0, as the feeds' page states for all MeteoAlarm feeds",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="Vir: ARSO, prek EUMETNET MeteoAlarm (https://meteoalarm.org)",
    notes="A warning is always shown with who issued it and when. What is in force is said by ARSO "
    "(https://meteo.arso.gov.si/met/sl/warning/); a copy may be minutes late.",
    watch=[],
    checked="2026-12-21",
)

URL = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-slovenia"
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "warnings",
            mode="periodic",
            every=dt.timedelta(minutes=10),
            job="meteoalarm",
            title="Official warnings of ARSO",
            timeout=dt.timedelta(minutes=5),
            late=dt.timedelta(minutes=60),
            hosts=("sentinel", "atena"),
            chunked=False,
        )
    ],  # a replaced message cannot be had later
)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def identifiers(payload: bytes) -> set[str]:
    """The messages in a payload. Anything else than a list of warnings is an error: a page of
    apology must not read as "no warnings"."""
    warnings = json.loads(payload)["warnings"]
    if not isinstance(warnings, list):
        raise ValueError(f"[{NAME}] the feed is not a list of warnings")
    return {w["alert"]["identifier"] for w in warnings}


def last_stored() -> set[str] | None:
    """The messages of the newest stored payload, None before the first."""
    files = sorted((source_dir(NAME) / "files").glob("*/warnings_*.json.gz"))
    return identifiers(gzip.decompress(files[-1].read_bytes())) if files else None


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return ["warnings"]
    fetched = _now()
    r = get_session().get(URL, timeout=60)
    r.raise_for_status()
    now = identifiers(r.content)
    if now == last_stored():
        log.info("[%s] %d messages, none new", NAME, len(now))
        return []
    save_raw(gzip.compress(r.content), NAME, f"{fetched:%Y%m%d}/warnings_{fetched:%Y%m%dT%H%M%S}.json.gz")
    log.info("[%s] %d messages stored", NAME, len(now))
    return ["warnings"]
