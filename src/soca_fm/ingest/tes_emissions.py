"""What the chimneys of the Šoštanj power plant give off: CO, NOx, SO2 and dust of units 5 and 6, a mean for each day (D-241).

GET https://www.te-sostanj.si/okolje/emisije-tes-2/      one page with the last 7 days, asked once a day in the evening

- **What:** the plant's own daily means in the flue gas, in mg/m3, one chart for each unit and substance. They are not
  what people breathe: in the air round the plant the stations of EIMV and ARSO measure, in µg/m3.
- **The last 7 days each time,** so a missed day is filled by the next round. The page has no history. What the days
  before brought is stored again, so a value that the plant corrects within the week is corrected here too.
- **A day is a local calendar day.** Today's is left out: it is not over.
- **Zero:** the page writes 0 for a unit that stands still, and that is stored as it is. A day without a number has no value.
- **Marks:** each day has a field for a fault ("Napaka") and one for a start-up ("Zagon"). Both become a flag of the value.
  Both were empty when we looked, so what stands in them is not known: the raw page is kept.
- **Limit:** the page gives a limit value beside each day. The newest one goes into the metadata of the series.
- **Not stated:** the reference conditions of the values (dry gas, share of oxygen), and whether they are validated.
- **Not taken:** the electricity of the same page (``entsoe`` has that of both units).

A key holds the EIC code of the unit, by which the series finds its plant on the map (``registry.series``, as for ENTSO-E).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
from html.parser import HTMLParser
from typing import Any, ClassVar

import pandas as pd

from ._resting import RestingPoller
from .contract import Connector, Options, Product
from .http import fetch, get_session
from .meta import SeriesMeta
from .poller import FeedSpec
from .timeutil import local_day_label

log = logging.getLogger("soca_fm.ingest")

NAME = "tes_emissions"
DOMAIN = "aq"
DESCRIPTION = "Emissions of the Šoštanj power plant, daily means"
AUTH = None
PAGE = "https://www.te-sostanj.si/okolje/emisije-tes-2/"
PROVENANCE = dict(
    publisher="Termoelektrarna Šoštanj d.o.o.",
    landing=PAGE,
    endpoints=[PAGE],
    docs=None,
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url=PAGE,
    attribution="Termoelektrarna Šoštanj (te-sostanj.si)",
    conditions=["with a login only (D-241)", "name the source"],
    notes="No terms of use on the site, only a copyright line. robots.txt closes /wp-admin/ only. Read on 2027-01-02.",
    watch=["the page shows 7 days: a longer silence of ours is lost"],
    checked="2027-01-02",
)
EVERY = dt.timedelta(days=1)
AT = dt.timedelta(hours=19, minutes=40)  # UTC: a calm hour, and the day before is on the page by then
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
            title="Emissions of the Šoštanj power plant",
            feed_limit=dt.timedelta(days=3),
        )
    ],
    default=("live",),
)
ZONE = "Europe/Ljubljana"
UNIT = "mg/m3"
UNITS = {"5": "28W-G-000000055L", "6": "28W-G-000000121Y"}  # EIC codes, as in events/eic.csv
SUBSTANCES = {
    "CO": ("stack_co", "Carbon monoxide"),
    "NOx": ("stack_nox", "Nitrogen oxides"),
    "SO2": ("stack_so2", "Sulphur dioxide"),
    "prah": ("stack_dust", "Dust"),
}
TITLE = re.compile(r"Blok (\d) - Dnevno povprečje (\S+)")
MARKS = ["Mejna vrednost", "Napaka", "Zagon"]  # the columns after the day and the value


class _Charts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[dict[str, str | None]] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "data-chartdata" in a:
            self.found.append(a)


def _number(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x) else None


def described(unit: str, substance: str, limit: float | None) -> SeriesMeta:
    variable, label = SUBSTANCES[substance]
    named = f"TE Šoštanj {unit}"
    return SeriesMeta(
        f"{NAME}:{UNITS[unit]}:{variable}",
        domain=DOMAIN,
        variable=variable,
        unit=UNIT,
        period="1 day",
        statistic="mean",
        time_label="local_day",
        time_source="feed",
        extra={
            "label": f"{label} in the flue gas, {named}",
            "unit_eic": UNITS[unit],
            "unit_name": named,
            "covariate_type": "past",
            "legal_limits": [] if limit is None else [{"value": limit}],
            "note": "the plant's own values in the chimney, not in the air outside",
            "timestamp_note": "the local calendar day",
        },
    )


def read(page: str, today: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """The page -> the daily means before ``today`` (a local date), and what they are."""
    parser = _Charts()
    parser.feed(page)
    rows, metas = [], []
    for chart in parser.found:
        title = TITLE.fullmatch((chart.get("data-title") or "").strip())
        if not title:  # the electricity
            continue
        unit, substance = title.groups()
        head, *days = json.loads(chart["data-chartdata"] or "[[]]")
        if unit not in UNITS or substance not in SUBSTANCES or chart.get("data-unit") != UNIT or head[2:] != MARKS:
            log.error("[%s] a chart that is not known is left out: %s [%s]", NAME, title[0], chart.get("data-unit"))
            continue
        limit, newest = None, None
        key = f"{NAME}:{UNITS[unit]}:{SUBSTANCES[substance][0]}"
        for day, value, bound, fault, start in days:
            when = pd.to_datetime(day, format="%d.%m.%Y")
            if _number(bound) is not None and (newest is None or when > newest):
                limit, newest = _number(bound), when
            if _number(value) is None or when >= today:
                continue
            flag = "fault" if str(fault or "").strip() else "start_up" if str(start or "").strip() else ""
            rows.append((key, when, _number(value), flag))
        metas.append(described(unit, substance, limit))
    if not metas:
        raise ValueError("the page has none of the charts")
    if len(metas) < len(UNITS) * len(SUBSTANCES):
        log.error("[%s] only %d of %d charts are there", NAME, len(metas), len(UNITS) * len(SUBSTANCES))
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value", "quality_flag"])
    df["timestamp"] = local_day_label(pd.to_datetime(df["timestamp"]))
    return df, metas


class Emissions(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"page": FeedSpec(every=EVERY, raw_every=1, at=AT)}

    def __init__(self, session: Any = None):
        self.session = session

    def fetch(self, feed: str) -> bytes | None:
        session = self.session or get_session(retries=0, retry_429=False)
        return self.answer(fetch(session, PAGE, attempts=1, timeout=60, allow_redirects=False)).content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        return read(payload.decode("utf-8"), fetched_at.tz_convert(ZONE).tz_localize(None).normalize())


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Emissions().run_product(opts.once)
