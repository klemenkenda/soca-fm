"""Planned power cuts of Elektro Celje, for admins only (D-202).

GET https://www.elektro-celje.si/si/rss.ashx   the company's own RSS of its notices, all four units in one answer

**For admins only** (``soca_fm.admins_only``): the company's notice allows non-commercial use only, and copying or
passing on only with its written permission. The user decided on 23 December 2026 to collect them meanwhile. If the company
says no: ``python -m soca_fm.jobs pause celje_cuts``, then ``python -m soca_fm.registry remove celje_cuts --yes``.

Kept of a notice: its number, the unit and the office, the area, begin and expected end, and the reason if it is the
usual one. **Dropped before anything is stored: the names of the stations and lines**, because many are called after
a farm, a house or a family, and some have house numbers. The answer itself is never stored.

**Only announced work.** Unplanned cuts stand on another page of the company, which had none when this was written, so their
form is not known. No cut here does not mean that nobody is without power.

The day in the text is typed by hand. Where its weekday does not fit it but fits the date of the notice, which is the day
of the cut in all others, that date holds.

An empty list would end every announced cut, and it may be a fault of the site: it counts only when the next answer is empty
as well.

Each run stores files/<yyyymmdd>/celje_<stamp>.json.gz, only when the list changed. No series and no places: the cuts
are events (``events/celje_cuts.py``). Not here: Elektro Ljubljana, whose robots.txt closes the addresses to programs.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import gzip
import logging
import re
import xml.etree.ElementTree as ET
from typing import Any

from .common import save_raw, source_dir
from .contract import Connector, Options, Product
from .http import calm_session
from .power_cuts import _text, empty_for_the_first_time, packed, without_numbers
from .xmlsafe import fromstring

NAME = "celje_cuts"
DOMAIN = "energy"
DESCRIPTION = "Planned power cuts of Elektro Celje, as events, for admins only"
AUTH = None
URL = "https://www.elektro-celje.si/si/rss.ashx"
PROVENANCE = dict(
    publisher="Elektro Celje d.d.",
    landing="https://www.elektro-celje.si/si/aktualno/obvestila-o-izklopih",
    endpoints=[URL],
    licence="Non-commercial use only; copying and passing on only with written permission, which we do not have yet",
    licence_short="no permission yet, admins only",
    licence_url="https://www.elektro-celje.si/si/elektro-celje/pravno-obvestilo",
    attribution="Vir: Elektro Celje d.d.",
    conditions=[
        "seen by admins only: no grant opens it and no token shows it (D-202)",
        "everything is deleted if the company says no (python -m soca_fm.registry remove celje_cuts)",
        "names of stations, house numbers and customers are not kept",
    ],
    notes="Announced work only. The letter asking for permission is sent (told by the user on 2026-12-23); no answer yet.",
    checked="2026-12-23",
)
MONTHS = "januarja februarja marca aprila maja junija julija avgusta septembra oktobra novembra decembra".split()  # noqa: SIM905
DAYS = "ponedeljek torek sredo četrtek petek soboto nedeljo".split()  # noqa: SIM905
USUAL = "del na distribucijskem omrežju in napravah"
_DAY = re.compile(
    rf"(?:(?P<name>{'|'.join(DAYS)}),?\s+)?(?P<d>\d{{1,2}})\.\s*(?P<m>{'|'.join(MONTHS)})\s+(?P<y>\d{{4}})", re.I
)
_HOURS = re.compile(r"med\s+(\d{1,2})[:.](\d{2})\s+in\s+(\d{1,2})[:.](\d{2})")
# typed by hand: the dash is a hyphen in most titles, an en dash (U+2013) in some
_TITLE = re.compile(r"^\s*(?:\d+\.\s*)?Nadzorništvo\s+(?P<office>.+?)\s+[-\u2013]\s+Območje\s+(?P<area>.+)$", re.I)
log = logging.getLogger(__name__)
Cut = dict[str, Any]

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "cuts",
            mode="periodic",
            every=dt.timedelta(hours=1),  # work is announced two days ahead: no need to ask more often
            job=NAME,
            title="Power cuts for admins only (Celje)",
            timeout=dt.timedelta(minutes=5),
            late=dt.timedelta(hours=6),
            chunked=False,
        )
    ],
)


def _day(said: re.Match[str], notice: dt.date | None) -> dt.date:
    day = dt.date(int(said["y"]), MONTHS.index(said["m"].lower()) + 1, int(said["d"]))
    weekday = DAYS.index(said["name"].lower()) if said["name"] else day.weekday()
    return notice if notice and day.weekday() != weekday == notice.weekday() else day


def _spans(text: str, notice: dt.date | None) -> list[tuple[str, str]]:
    """Begin and end, in local time, of every span in the text: "v sredo, 23. decembra 2026, predvidoma med 6:15 in
    7:00 uro ter predvidoma med 15:00 in 16:45 uro"."""
    found, days = [], list(_DAY.finditer(text))
    for i, said in enumerate(days):
        day = _day(said, notice if len(days) == 1 else None)
        for h in _HOURS.finditer(text, said.end(), days[i + 1].start() if i + 1 < len(days) else len(text)):
            a, b = (dt.datetime.combine(day, dt.time(int(h[k]), int(h[k + 1]))) for k in (1, 3))
            found.append((a.isoformat(), b.isoformat()))
    return found


def notices(answer: bytes) -> list[Cut]:
    """The cuts of the RSS, one for every span of time, without the names of stations."""
    try:
        channel = fromstring(answer).find("channel")
    except ET.ParseError:
        channel = None
    if channel is None or "izklopih" not in (channel.findtext("title") or ""):
        raise ValueError(f"[{NAME}] the answer is not the list of notices")
    items, cuts, strange = channel.findall("item"), [], 0
    without = {"number": 0, "title": 0, "time": 0}
    for item in items:
        number = re.search(r"/(\d+)-[^/]*$", item.findtext("link") or "")
        title, text = _TITLE.match(item.findtext("title") or ""), _text(item.findtext("description") or "")
        date = email.utils.parsedate(item.findtext("pubDate") or "")
        try:
            spans = _spans(text, dt.date(*date[:3]) if date else None)
        except ValueError:  # the 31st of November, 25:00
            spans = []
        if not (number and title and spans):
            strange += 1
            for part, found in zip(without, (number, title, spans), strict=True):
                without[part] += not found
            continue
        for start, end in spans:
            cuts.append(
                {"kind": "planned", "state": "cancelled" if re.search(r"odpoved|preklic", text, re.I) else "announced",
                 "code": number[1], "unit": (item.findtext("category") or "").strip() or None,
                 "office": without_numbers(title["office"]), "area": without_numbers(title["area"]), "start": start,
                 "end": end, "reason": USUAL if USUAL in text else None}
            )  # fmt: skip
    if strange:  # how many, never which words: they can name a house
        log.warning("[%s] %d of %d notices have another form and are left out (without number %d, title %d, time %d)",
                    NAME, strange, len(items), *without.values())  # fmt: skip
    if items and not cuts:
        raise ValueError(f"[{NAME}] none of {len(items)} notices could be read: their form has changed")
    return cuts


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return [product]
    fetched = dt.datetime.now(dt.UTC)
    r = calm_session().get(URL, timeout=40)
    r.raise_for_status()
    content = packed(notices(r.content))
    files = sorted((source_dir(NAME) / "files").glob("*/celje_*.json.gz"))
    before = gzip.decompress(files[-1].read_bytes()) if files else None
    if empty_for_the_first_time(NAME, "celje", before, content) or before == content:
        return []
    save_raw(gzip.compress(content, mtime=0), NAME, f"{fetched:%Y%m%d}/celje_{fetched:%Y%m%dT%H%M%S}.json.gz")
    return [product]
