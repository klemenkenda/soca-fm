"""Power cuts, planned and unplanned, as three of Slovenia's five electricity distributors announce them.

maribor    GET https://www.elektro-maribor.si/api/network/planned-shutdowns   announced cuts: transformer station,
             planned begin and end, reason, cancelled or not
           GET https://www.elektro-maribor.si/api/network/outages             stations now out or with work today, with position
gorenjska  POST https://www.elektro-gorenjska.si/sl/_ajax  method=getNotices  announced cuts (HTML)
primorska  POST https://elektro-primorska.si/wp-admin/admin-ajax.php  action=get_ajax_posts
             planned, unplanned and cancelled cuts by street (HTML)

These are the requests the public pages make themselves, without a key. Not here, so that an empty map there does
NOT mean that nobody is without power: Elektro Ljubljana and Elektro Celje, whose terms forbid passing the data on without
their written permission.

The answers name the houses that are cut off. House numbers are dropped before anything is stored: what is kept
is the station, the street or the settlement. The branch of a station ("feeder") is dropped too, since it
can be named after a house.

Each run stores one file per distributor, files/<yyyymmdd>/<distributor>_<stamp>.json.gz, only when its list
changed since the last stored one. A distributor that does not answer is an error of the run, but the others are stored first.
No series: the cuts are events (``events/power_cuts.py``). Nobody keeps an archive: ours starts with the job.
"""

from __future__ import annotations

import datetime as dt
import gzip
import html
import json
import logging
import re
from collections.abc import Callable
from typing import Any

import requests

from .common import save_raw, source_dir
from .contract import Connector, Options, Product
from .http import calm_session

NAME = "power_cuts"
DOMAIN = "energy"
DESCRIPTION = "Planned and unplanned power cuts of Elektro Maribor, Gorenjska and Primorska, as events"
AUTH = None
PROVENANCE = dict(
    publisher="Elektro Maribor d.d., Elektro Gorenjska d.d., Elektro Primorska d.d.",
    landing="https://www.elektro-maribor.si/stanje-omrezja",
    endpoints=[
        "https://www.elektro-maribor.si/api/network/planned-shutdowns",
        "https://www.elektro-maribor.si/api/network/outages",
        "https://www.elektro-gorenjska.si/sl/_ajax",
        "https://elektro-primorska.si/wp-admin/admin-ajax.php",
    ],
    licence="non-commercial use only: Gorenjska and Primorska. Maribor: use within the law, with the source named",
    licence_short="non-commercial use only",
    licence_url="https://www.elektro-gorenjska.si/pravna-obvestila",
    attribution="Vir: Elektro Maribor d.d., Elektro Gorenjska d.d., Elektro Primorska d.d.",
    conditions=[
        "non-commercial use only (Elektro Gorenjska, https://www.elektro-gorenjska.si/pravna-obvestila; "
        "Elektro Primorska, https://elektro-primorska.si/pravno-obvestilo)",
        "Elektro Maribor is named as the source, with a link (https://www.elektro-maribor.si/pravno-obvestilo)",
        "only for users with a login; no house numbers are kept",
    ],
    notes="For information only, and it may be late. The areas of Elektro Ljubljana and Elektro Celje are missing.",
    checked="2026-12-22",
)

MARIBOR = "https://www.elektro-maribor.si/api/network/"
GORENJSKA = "https://www.elektro-gorenjska.si/sl/_ajax"
PRIMORSKA = "https://elektro-primorska.si/wp-admin/admin-ajax.php"
TIMEOUT = 40
STATIONS = "stations_maribor.json"  # code -> [lat, lon], every station seen so far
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
            every=dt.timedelta(minutes=15),
            job="power_cuts",
            title="Power cuts (Maribor, Gorenjska, Primorska)",
            timeout=dt.timedelta(minutes=5),
            late=dt.timedelta(minutes=90),
            chunked=False,
        )
    ],
)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def without_numbers(address: str) -> str:
    """ "KRANJ SAVSKA LOKA 31, 33 A" -> "KRANJ SAVSKA LOKA": everything from the first house number on goes."""
    return re.split(r"[\s,]+(?=\d)", address.strip(), maxsplit=1)[0].strip(" ,;-")


def _local(day: str, clock: str) -> str:
    """ "5.1.2027", "9:00" -> "2027-01-05T09:00:00" (local time, as the pages give it)."""
    return dt.datetime.strptime(f"{day.strip()} {clock.strip()}", "%d.%m.%Y %H:%M").isoformat()


# --------------------------------------------------------------------------- what each answer says
def positions(now_out: dict[str, Any]) -> dict[str, list[float]]:
    """Where the stations of the second list are, by code."""
    return {str(p["code"]): [p["lat"], p["lng"]] for p in now_out["points"] if p.get("lat") and p.get("lng")}


def maribor(planned: dict[str, Any], now_out: dict[str, Any], seen: dict[str, list[float]] | None = None) -> list[Cut]:
    """Both lists of Elektro Maribor. Only the second one gives positions, and only of today's stations;
    ``seen``: those of earlier days, so that a cut announced for later has one as well."""
    points = now_out["points"]
    at = {**(seen or {}), **positions(now_out)}
    cuts = []
    for i in planned["items"]:
        code = str(i["substationCode"])
        lat, lon = at.get(code, (None, None))
        cuts.append(
            {"kind": "planned", "state": "cancelled" if i["cancelled"] else "announced", "code": code,
             "station": i["substation"], "area": i["area"], "start": i["startsAt"], "end": i["endsAt"],
             "reason": i["reason"], "lat": lat, "lon": lon}
        )  # fmt: skip
    for p in points:
        if p["onOutageMap"]:
            cuts.append(
                {"kind": "unplanned", "state": "announced", "code": str(p["code"]), "station": p["name"],
                 "start": p["startedAt"], "end": None, "lat": p.get("lat"), "lon": p.get("lng")}
            )  # fmt: skip
    return cuts


def gorenjska(page: str) -> list[Cut]:
    """The notices of Elektro Gorenjska: all are planned work."""
    if "izklopiSeznam" not in page:
        raise ValueError(f"[{NAME}] Elektro Gorenjska: the answer is not the list of notices")
    cuts = []
    for item in re.split(r'<div class="item ', page)[1:]:

        def field(icon: str, item: str = item) -> str:
            m = re.search(rf"stanje_omrezja_{icon}\.svg\">(.*?)</div>", item, re.S)
            if not m:
                raise ValueError(f"[{NAME}] Elektro Gorenjska: a notice without {icon!r}")
            return _text(m[1])

        day, (begins, ends) = field("datum"), field("cas").split(" - ")
        said = [_text(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", item, re.S)]
        # the paragraphs: cause, notice, one per settlement and street, footnote
        places = [without_numbers(p) for p in said if p and not re.match(r"Vzrok:|Obveščamo|\*", p)]
        reason = next((p.removeprefix("Vzrok:").strip() for p in said if p.startswith("Vzrok:")), None)
        cuts.append(
            {"kind": "planned", "state": "announced", "station": field("trans").removeprefix("Transformatorska postaja").strip(),
             "area": field("kraj").removeprefix("KN ").strip(), "start": _local(day, begins), "end": _local(day, ends),
             "reason": reason, "places": sorted({p for p in places if p})}
        )  # fmt: skip
    return cuts


def primorska(rows: str) -> list[Cut]:
    """The rows of Elektro Primorska's table. Kind 0 is planned, 2 unplanned, 9 a planned cut called off."""
    kinds = {"0": ("planned", "announced"), "2": ("unplanned", "announced"), "9": ("planned", "cancelled")}
    cuts = []
    for row in re.findall(r"<tr\b[^>]*>", rows):
        a = {k: html.unescape(v).strip() for k, v in re.findall(r"data-([\w-]+)='([^']*)'", row)}
        if a["tip-value"] not in kinds:
            continue  # the exchange of meters: a quarter of an hour at single houses
        kind, state = kinds[a["tip-value"]]
        cuts.append(
            {"kind": kind, "state": state, "town": re.sub(r"\s*-\s*\d{4}$", "", a["kraj"]),
             "places": [without_numbers(a["ulica-naziv"])], "start": _local(*a["start-datetime"].split()),
             "end": _local(*a["end-datetime"].split())}
        )  # fmt: skip
    if not cuts and rows.strip() and "<tr" not in rows and "<td" not in rows:
        log.info("[%s] Elektro Primorska says: %s", NAME, _text(rows)[:120])
    return cuts


# --------------------------------------------------------------------------- fetch and keep
def _ask(session: requests.Session, method: str, url: str, **kw: Any) -> requests.Response:
    r = session.request(method, url, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r


def _maribor(s: requests.Session) -> list[Cut]:
    planned, now_out = (_ask(s, "GET", MARIBOR + what).json() for what in ("planned-shutdowns", "outages"))
    path = source_dir(NAME) / "files" / STATIONS
    seen = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    known = {**seen, **positions(now_out)}
    if known != seen:
        save_raw(json.dumps(known, sort_keys=True).encode(), NAME, STATIONS)
    return maribor(planned, now_out, known)


def _gorenjska(s: requests.Session) -> list[Cut]:
    ajax = {"X-Requested-With": "XMLHttpRequest"}
    text = _ask(s, "POST", GORENJSKA, data={"method": "getNotices"}, headers=ajax).text
    if text.lstrip().startswith("{"):
        answer = json.loads(text)
        if answer["data"] is None and answer["success"] == 1:
            return []  # no notices: {"success":1,"msg":null,"data":null}, since midnight of 24 December 2026
        text = answer["data"] or ""
    return gorenjska(text)


def _primorska(s: requests.Session) -> list[Cut]:
    everything = {"action": "get_ajax_posts", "map_area": "all", "map_post": "all", "map_type": "all"}
    return primorska(_ask(s, "POST", PRIMORSKA, data=everything).text)


DISTRIBUTORS: dict[str, Callable[[requests.Session], list[Cut]]] = {
    "maribor": _maribor,
    "gorenjska": _gorenjska,
    "primorska": _primorska,
}


def packed(cuts: list[Cut]) -> bytes:
    """The same cuts always give the same bytes, whatever order they came in."""
    lines = sorted({json.dumps(c, ensure_ascii=False, sort_keys=True) for c in cuts})
    return ("[" + ",\n".join(lines) + "]").encode()


def last_stored(distributor: str) -> bytes | None:
    files = sorted((source_dir(NAME) / "files").glob(f"*/{distributor}_*.json.gz"))
    return gzip.decompress(files[-1].read_bytes()) if files else None


def empty_for_the_first_time(source: str, distributor: str, before: bytes | None, content: bytes) -> bool:
    """An empty list ends every announced cut, and it may be a fault of the site: it counts only when the next answer
    is empty as well."""
    once, empty = source_dir(source) / f"empty_once_{distributor}", packed([])
    if content != empty:
        once.unlink(missing_ok=True)
    elif before not in (None, empty) and not once.exists():
        once.touch()
        log.warning("[%s] %s: the list is empty: kept as it was until the next answer says the same", source, distributor)
        return True
    return False


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return [product]
    session, stored, failed = calm_session(), 0, []
    for name, read in DISTRIBUTORS.items():
        fetched = _now()
        try:
            content = packed(read(session))
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            log.warning("[%s] %s: %s", NAME, name, e)
            failed.append(name)
            continue
        before = last_stored(name)
        if empty_for_the_first_time(NAME, name, before, content) or content == before:
            continue
        save_raw(gzip.compress(content, mtime=0), NAME, f"{fetched:%Y%m%d}/{name}_{fetched:%Y%m%dT%H%M%S}.json.gz")
        stored += 1
    log.info("[%s] %d of %d lists changed", NAME, stored, len(DISTRIBUTORS))
    if failed:
        raise RuntimeError(f"[{NAME}] no usable answer from: {', '.join(failed)}")
    return [product] if stored else []
