"""Water quality of rivers, 2015 to 2025: the samples of ARSO's monitoring, one Excel file a year (D-206).

ARSO publishes them on "Podatki o kakovosti voda", with the licence CC BY-ND 4.0: values and units are kept **as they
stand in the files**, phosphorus as PO4 too, and the files themselves are stored. This is a source of its own beside
``river_quality`` (the same samples of 24 stations up to 2021, by way of the EEA), and is not joined with it.

17 quantities of the first sheet are taken: what is measured at nearly every station. Its some 200 metals, pesticides and
other substances, and the sheets on sediment and organisms, are only in the stored files.

"<0,02" is the value 0.02 with the flag ``below_detection``: less than that. In these files it is the least amount the
laboratory can measure with enough certainty (LOQ).

**History, not live:** one file a year, of samples taken some times a year. It is run by hand, and ARSO is asked once for
each file, through the gate that all its jobs share (``_arso_net``). Its robots.txt is read first, and no file is asked for
if it forbids one of them. ARSO replaces files by corrected ones under new names: where an address is gone, the page of
that year is read once for the present one.

Series: ``arso_river_quality:<station>:<variable>``, by day of sampling.
"""

from __future__ import annotations

import datetime as dt
import html
import io
import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlsplit

import pandas as pd

from .chunks import Archive, Chunk
from .common import out_path, save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .meta import SeriesMeta
from .timeutil import local_to_utc

NAME = "arso_river_quality"
DOMAIN = "hydro"
DESCRIPTION = "Water quality of rivers: ARSO's samples, 2015 to 2025"
AUTH = None
BASE = "https://www.arso.gov.si/vode/podatki/arhiv/"
ROBOTS = "https://www.arso.gov.si/robots.txt"
PAGE = BASE + "kakovost_arhiv{}.html"  # one for each year, with the links to its files
LINKS = "links.json"  # where each file came from, and when
MOST = 12  # requests in a run
# as ARSO's pages linked to them in April to October 2026; 2015 to 2019 are corrected files as of June 2025
FILES = {
    2015: "Podatki - reke 2015 - voda in sediment_popravek_K.xlsx",
    2016: "Podatki - reke 2016_popravek_K.xlsx",
    2017: "Podatki - reke 2017_popravek_K.xlsx",
    2018: "Podatki - reke 2018_popravek_K.xlsx",
    2019: "Podatki - reke 2019_popravek_K.xlsx",
    2020: "REKE_izpis podatkov za leto 2020_popravek_K.xlsx",
    2021: "REKE_izpis podatkov za leto 2021_popravek_K.xlsx",
    2022: "Reke_izpis podatkov za leto 2022_popravek_K.xlsx",
    2023: "Reke_izpis_podatov za leto 2023_popravek_K.xlsx",
    2024: "Reke_izpis_podatkov za leto 2024_26.05.2025.xlsx",
    2025: "Reke_izpis_podatkov za leto 2025_10jul2026.xlsx",
}
PROVENANCE = dict(
    publisher="Slovenian Environment Agency (ARSO)",
    landing="https://www.arso.gov.si/vode/podatki/",
    endpoints=[BASE + quote(f) for f in FILES.values()],
    licence="CC BY-ND 4.0, stated on ARSO's pages of these data",
    licence_short="CC BY-ND 4.0",
    licence_url="https://creativecommons.org/licenses/by-nd/4.0/deed.sl",
    attribution="Vir: Agencija RS za okolje (ARSO), Podatki o kakovosti voda, CC BY-ND 4.0",
    credit="ARSO, Podatki o kakovosti voda (CC BY-ND 4.0)",
    conditions=[
        "no altered versions: values and units stay as in the files, and nothing is converted or joined with other sources",
        "whether ARSO sees a database of its values as an altered version is not asked yet (D-206)",
    ],
    notes="ARSO takes no responsibility for the use of the data. Public by the user's decision of 24 December 2026.",
    checked="2026-12-24",
)
# name of the column -> (variable, unit, spellings of the unit in the files; 2025 writes the ions with their charge)
COLUMNS = {
    "Temperatura vode": ("water_temperature", "°C", ("°C", "0C")),
    "pH": ("ph", "1", ("-",)),
    "Električna prevodnost (25 0C)": ("conductivity", "uS/cm", ("µS/cm",)),
    "Kisik sonda": ("oxygen", "mg/L", ("mg O2/l",)),
    "Nasičenost s kisikom - sonda": ("oxygen_saturation", "%", ("%",)),
    "Suspendirane snovi po sušenju": ("suspended_solids", "g/m3", ("mg/l",)),  # the same number in both units
    "KPK s K2Cr2O7": ("cod", "mg/L", ("mg O2/l",)),
    "BPK5": ("bod5", "mg/L", ("mg O2/l",)),
    "DOC": ("dissolved_organic_carbon", "mg/L", ("mg C/l",)),
    "Skupni dušik TN": ("total_nitrogen", "mg/L", ("mg N/l",)),
    "Amonij": ("ammonium", "mg/L", ("mg NH4/l", "mg NH4+/l")),
    "Nitriti": ("nitrite", "mg/L", ("mg NO2/l", "mg NO2-/l")),
    "Nitrati": ("nitrate", "mg/L", ("mg NO3/l", "mg NO3-/l")),
    "Sulfati": ("sulfate", "mg/L", ("mg/l",)),
    "Kloridi": ("chloride", "mg/L", ("mg/l",)),
    "Celotni fosfor - nefiltriran": ("total_phosphorus_po4", "mg/L", ("mg PO4/l", "mg PO43-/l")),
    "Ortofosfati": ("orthophosphate", "mg/L", ("mg PO4/l", "mg PO43-/l")),
}
RIVER, PLACE, CODE, DAY = "vodotok", "ime postaje", "šifra postaje", "datum"
SAME = {"vodotoki": RIVER, "merilno mesto": PLACE}  # other words in the headings of 2018 and of 2025
KNOWN_TO = 2024  # the newest year whose stations were compared with those before
RENAMED = {("6060", "Grušovje", "Grušovlje")}  # 2025 corrects the name of the village; the same place
MOVED = 0.01  # degrees, about 1 km
# The older files give places in the former grid (D48/GK), those since 2024 in the present one (D96/TM). The 132 places
# that are in both and did not move differ by this much, to a few metres.
SHIFT = (485.0, -370.0)
# common nouns, which are written small: "PUŠENSKI POTOK" is Pušenski potok
_NOUNS = re.compile(r"(?<=\w )(Potok|Vodotok|Kanal|Jarek|Graben)\b")
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    lane="arso",
    products=[Product("archive", mode="backfill")],  # by hand: no queue asks ARSO for it (D-206)
)


# ------------------------------------------------------------------ what a file says
def lat_lon(n: float, e: float) -> tuple[float, float]:
    """D96/TM (GRS80, 15° E, 0.9999, 500 km, -5000 km) to degrees, to the millimetre."""
    a, f = 6378137.0, 1 / 298.257222101
    e2 = f * (2 - f)
    ep2, e1 = e2 / (1 - e2), (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    mu = (n + 5_000_000) / 0.9999 / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    p = mu + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu) + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
    p += 151 * e1**3 / 96 * math.sin(6 * mu)
    s, c, t = math.sin(p), math.cos(p), math.tan(p) ** 2
    nu, rho = a / math.sqrt(1 - e2 * s * s), a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    k, d = ep2 * c * c, (e - 500_000) / (nu * 0.9999)
    lat = p - nu * math.tan(p) / rho * (
        d**2 / 2
        - (5 + 3 * t + 10 * k - 4 * k * k - 9 * ep2) * d**4 / 24
        + (61 + 90 * t + 298 * k + 45 * t * t - 252 * ep2 - 3 * k * k) * d**6 / 720
    )
    lon = d - (1 + 2 * t + k) * d**3 / 6 + (5 - 2 * k + 28 * t - 3 * k * k + 8 * ep2 + 24 * t * t) * d**5 / 120
    return round(math.degrees(lat), 6), round(15 + math.degrees(lon / c), 6)


class Odd(ValueError):
    """What is not understood in a file, all of it, and the places that could be read none the less."""

    def __init__(self, text: str, places: dict[str, dict[str, Any]]):
        super().__init__(text)
        self.places = places


def _words(cell: Any) -> str:
    return " ".join(str(cell).split())


def _code(cell: Any) -> str:
    return _words(cell).removesuffix(".0")


def reading(cell: Any) -> tuple[float, str] | None:
    """The number and its flag; None for an empty cell. Anything else is an error: no text is guessed at."""
    if isinstance(cell, (int, float)) and not isinstance(cell, bool):
        return float(cell), ""
    text = _words(cell)
    if not text:
        return None
    m = re.fullmatch(r"(<?)\s*(\d+(?:[.,]\d+)?)", text)
    if not m:
        raise ValueError(f"neither a number nor a limit: {text[:40]!r}")
    return float(m[2].replace(",", ".")), "below_detection" if m[1] else ""


def _table(rows: list[list[Any]], *needed: str) -> tuple[dict[str, int], int]:
    """Column by name in lower letters, and the row of the heading."""
    for i, row in enumerate(rows[:10]):
        names = [_words(c).lower().replace("25 °c", "25 0c") for c in row]
        names = [SAME.get(n, n) for n in names]
        if all(n in names for n in needed):
            return {n: k for k, n in reversed(list(enumerate(names))) if n}, i
    raise ValueError(f"[{NAME}] no heading with {', '.join(needed)}")


def read(content: bytes, year: int) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """The samples of a file, a row for each value, and its places by code. Whatever is not understood is an error
    that names all of it at once, with counts: nothing is converted or guessed."""
    from python_calamine import CalamineWorkbook

    book = CalamineWorkbook.from_filelike(io.BytesIO(content))
    sheets = {n: book.get_sheet_by_name(n).to_python() for n in book.sheet_names}
    rows = sheets[book.sheet_names[0]]
    col, head = _table(rows, RIVER, PLACE, CODE, DAY)
    units, wanted = rows[head + 1], {}
    odd: Counter[str] = Counter()
    for name, (variable, _, spellings) in COLUMNS.items():
        k = col.get(name.lower())
        if k is None or _words(units[k]) not in spellings:
            odd[f"{name}: " + ("missing" if k is None else f"unit {units[k]!r}")] += 1
            continue
        wanted[variable] = k
    at: dict[tuple[str, str], tuple[float, float]] = {}  # 2015 has the positions on a sheet of its own
    for n, other in sheets.items():
        if "mreža" in n.lower():
            c, i = _table(other, RIVER, PLACE, "gkx", "gky")
            at = {(_words(r[c[RIVER]]), _words(r[c[PLACE]])): (r[c["gkx"]], r[c["gky"]]) for r in other[i + 1 :]}
    out, places = [], {}
    for row in rows[head + 2 :]:
        day = row[col[DAY]]
        if not isinstance(day, dt.date):
            if _words(row[col[CODE]]):
                odd["a sample without a day"] += 1
            continue  # the remark below the table
        if day.year != year:
            odd[f"a sample of {day.year}"] += 1
            continue
        code, river, place = _code(row[col[CODE]]), _words(row[col[RIVER]]), _words(row[col[PLACE]])
        if "koordinata n" in col:
            n, e = row[col["koordinata n"]], row[col["koordinata e"]]
        else:
            n, e = (row[col["koordinata x"]], row[col["koordinata y"]]) if "koordinata x" in col else at.get((river, place), ("", ""))  # fmt: skip
            n, e = (n + SHIFT[0], e + SHIFT[1]) if isinstance(n, float) and isinstance(e, float) else ("", "")
        known = isinstance(n, float) and isinstance(e, float) and 20_000 < n < 200_000 and 370_000 < e < 630_000
        places[code] = {"river": river, "place": place, "at": lat_lon(n, e) if known else None}
        for variable, k in wanted.items():
            try:
                r = reading(row[k])
            except ValueError as e:
                odd[f"{variable}: {e}"] += 1
                continue
            if r is not None:
                out.append((code, variable, pd.Timestamp(day.year, day.month, day.day), *r))
    df = pd.DataFrame(out, columns=["code", "variable", "day", "value", "flag"])
    twice = df[df.duplicated(["code", "variable", "day"])]
    for code, day in twice[["code", "day"]].drop_duplicates().itertuples(index=False):
        odd[f"two samples of one day at {code} on {day:%Y-%m-%d}"] += 1
    if odd:
        raise Odd("; ".join(f"{what} ({n}x)" for what, n in odd.most_common()), places)
    return df, places


# ------------------------------------------------------------------ fetch and build
def _file(year: int):
    return source_dir(NAME) / "files" / f"rivers_{year}.xlsx"


def forbidden(robots: str, urls: list[str]) -> list[str]:
    """Those of ``urls`` that a robots.txt closes to us: the rules for all, and any for a program named as ours. The
    longest rule that fits counts, and between two as long the one that allows; ``*`` and ``$`` as in RFC 9309."""
    from .http import USER_AGENT

    rules: list[tuple[bool, str]] = []
    agents: list[str] = []
    heading = False
    for line in robots.splitlines():
        key, _, text = (x.strip() for x in line.split("#")[0].partition(":"))
        if key.lower() == "user-agent":
            agents = [*agents, text.lower()] if heading else [text.lower()]
            heading = True
        elif key.lower() in ("allow", "disallow"):
            heading = False
            if text and any(a == "*" or (a and a in USER_AGENT.lower()) for a in agents):
                rules.append((key.lower() == "allow", unquote(text)))
    out = []
    for url in urls:
        path, best = unquote(urlsplit(url).path), (0, True)
        for allowed, rule in rules:
            fits = re.escape(rule.removesuffix("$")).replace(r"\*", ".*") + ("$" if rule.endswith("$") else "")
            if re.match(fits, path):
                best = max(best, (len(rule), allowed))
        if not best[1]:
            out.append(url)
    return out


def _robots(answer: bytes | None) -> str:
    """The rules. No robots.txt (404) forbids nothing; no clear answer is not taken for a yes."""
    text = (answer or b"").decode("utf-8-sig", "replace")
    if "<" in text or (text.strip() and "user-agent" not in text.lower()):
        raise RuntimeError(f"[{NAME}] no robots.txt but something else in its place: nothing fetched")
    return text


def link_of(page: str, year: int) -> str | None:
    """The address of the file on rivers on ARSO's page of a year; None if there is not exactly one."""
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    found = set()
    for href, text in re.findall(r'<a\b[^>]*\bhref="([^"]+\.xlsx)"[^>]*>(.*?)</a>', page, flags=re.S | re.I):
        url = urljoin(PAGE.format(year), html.unescape(href))
        said = unquote(url.rsplit("/", 1)[-1]) + " " + re.sub(r"<[^>]+>", "", text)
        if url.startswith(BASE) and "reke" in said.lower() and str(year) in said:
            found.add(quote(unquote(url), safe=":/"))
    return found.pop() if len(found) == 1 else None


def originals(raw: Path) -> list[dict[str, str]]:
    """The files we were given, with their addresses, for the page of the source (``registry/credits.py``)."""
    return [{"name": y, **known} for y, known in sorted(_links(raw / NAME).items())]


def _links(folder: Path) -> dict[str, dict[str, str]]:
    path = folder / "files" / LINKS
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


class _Asking:
    """Requests to ARSO, each once, through the shared gate, and never more than ``MOST`` in a run."""

    def __init__(self) -> None:
        from ._arso_net import arso_session

        self.session, self.left = arso_session(wait=True), MOST

    def __call__(self, url: str) -> bytes | None:
        """What is there; None for a 404. Anything else, a redirect too, is an error that ends the run."""
        from ._arso_net import turn

        self.left -= 1
        with turn(NAME, yield_after=True):
            r = self.session.get(url, timeout=180, allow_redirects=False)
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise RuntimeError(f"[{NAME}] HTTP {r.status_code} for {url}: ended")
        return r.content


def fetch(force: bool = False) -> list[int]:
    """Ask ARSO for the files that are not on disk. Where an address is gone (404), the page of that year is read for
    the present one; a year without a file is left out. Any other answer ends the run. What came stays on disk."""
    from ._arso_net import backfill

    years = [y for y in FILES if force or not _file(y).exists()]
    if not years:
        return []
    fetched = []
    with backfill(NAME):
        ask = _Asking()
        robots = _robots(ask(ROBOTS))
        first = {y: BASE + quote(FILES[y]) for y in years}
        if closed := forbidden(robots, [*first.values(), PAGE.format(years[0])]):
            raise RuntimeError(f"[{NAME}] robots.txt closes {closed[0]} to us, nothing fetched")
        for year, address in first.items():
            url, content = address, ask(address) if ask.left else None
            if content is None and ask.left >= 2:
                page = ask(PAGE.format(year))
                if page is None:
                    raise RuntimeError(f"[{NAME}] ARSO's page of {year} is gone too (404): ended")
                url = link_of(page.decode("utf-8", "replace"), year) or address
                content = ask(url) if url != address and not forbidden(robots, [url]) else None
            if content is None:
                continue
            if content[:2] != b"PK":
                raise ValueError(f"[{NAME}] {year}: no workbook, it begins with {content[:200]!r}")
            save_raw(content, NAME, _file(year).name)
            known = {**_links(source_dir(NAME)), str(year): {"url": url, "fetched": dt.date.today().isoformat()}}
            save_raw(json.dumps(known, indent=1), NAME, LINKS)
            fetched.append(year)
    return fetched


def _changed(places: dict[str, dict[str, Any]], found: dict[str, dict[str, Any]]) -> list[str]:
    """Station numbers of ``found`` that had another name or stood elsewhere before."""
    out = []
    for code in sorted(places.keys() & found.keys()):
        was, now = places[code], found[code]
        same = was["place"].lower() == now["place"].lower() or (code, was["place"], now["place"]) in RENAMED
        if was["river"].lower() != now["river"].lower() or not same:
            out.append(f"{code}: {was['river']}, {was['place']} -> {now['river']}, {now['place']}")
        elif was["at"] and now["at"] and max(abs(a - b) for a, b in zip(was["at"], now["at"], strict=True)) > MOVED:
            out.append(f"{code}: {was['at']} -> {now['at']}")
    return out


def build() -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """All samples and what describes their series, from the files on disk."""
    from soca_fm.registry.names import spelled

    from .river_quality import STATIONS

    parts, places = [], {}
    for year in FILES:
        if not _file(year).exists():
            continue
        try:
            wrong = []
            try:
                df, found = read(_file(year).read_bytes(), year)
            except Odd as e:
                found, wrong = e.places, [str(e)]
            # the changes up to 2024 are known and right: works that were renamed, a place that was moved
            if year > KNOWN_TO and (changed := _changed(places, found)):
                wrong.append(f"{len(changed)} stations are not as before: " + "; ".join(changed))
            if wrong:
                raise ValueError("; ".join(wrong))
        except Exception as e:  # ARSO's corrected files can be laid out anew: the other years go in, this one is kept
            log.warning("[%s] the file of %d cannot be read and is left out: %s", NAME, year, e)
            continue
        parts.append(df)
        new = len(found.keys() - places.keys())
        log.info("[%s] %d: %d values, %d places, %d of them new", NAME, year, len(df), len(found), new)
        for code, p in found.items():  # the newest name and position, but no position lost
            places[code] = {**p, "at": p["at"] or places.get(code, {}).get("at")}
    if not parts:
        raise ValueError(f"[{NAME}] no file that can be read")
    df = pd.concat(parts, ignore_index=True)
    df["series_id"] = f"{NAME}:" + df["code"] + ":" + df["variable"]
    units, meta = {v: u for v, u, _ in COLUMNS.values()}, []
    for r in df.drop_duplicates("series_id").itertuples():
        p = places[r.code]
        named = _NOUNS.sub(lambda m: m[1].lower(), spelled(p["river"]))
        river, place = STATIONS.get(f"SIV{r.code}", (named, spelled(p["place"])))
        lat, lon = p["at"] or (None, None)
        meta.append(
            SeriesMeta(
                r.series_id,
                domain=DOMAIN,
                station_id=r.code,
                station_name=f"{river}, {place}",
                lat=lat,
                lon=lon,
                variable=r.variable,
                unit=units[r.variable],
                time_label="local_day",
                time_source="feed",
                extra={"site": r.code, "river": river},
            )
        )
    out = pd.DataFrame(
        {
            "series_id": df["series_id"],
            "timestamp": local_to_utc(df["day"], ambiguous="NaT", nonexistent="NaT"),
            "value": df["value"].astype(float),
            "quality_flag": df["flag"].replace("", None),
        }
    )
    return out, meta


def _unread() -> list[int]:
    """The years whose file is on disk but not in the table that was built last."""
    days = pd.read_parquet(out_path(NAME, "samples"), columns=["timestamp"])["timestamp"]
    built = set(days.dt.tz_convert("Europe/Ljubljana").dt.year)
    return [y for y in FILES if _file(y).exists() and y not in built]


def plan(product: str, opts: Options) -> list[Chunk]:
    return [Chunk("samples")]


def run(product: str, opts: Options) -> list[str]:
    """By hand. A second run asks only for the years that are missing; with ``--force`` for all. A year whose file is
    kept but could not be read before is read again, and ARSO is not asked for it."""
    missing = [y for y in FILES if not _file(y).exists()]
    if Archive(NAME, opts.today).on_disk("samples") and not missing and not opts.force and not _unread():
        return []
    if opts.dry_run:
        return ["samples"]
    fetch(opts.force)
    df, meta = build()
    save_frame(df, NAME, "samples")
    write_series_meta(NAME, meta)
    log.info("[%s] %d series, %d values, to %s", NAME, len(meta), len(df), df["timestamp"].max())
    if missing := [str(y) for y in FILES if not _file(y).exists()]:
        log.warning("[%s] no file for %s", NAME, ", ".join(missing))
    return ["samples"]
