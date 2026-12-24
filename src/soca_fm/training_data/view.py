"""What the dashboard "training data" and the export are told (D-207), from the judgement that ``count`` stored.

The judgement is one table for everybody; what a caller may not see is taken out of rows **and** totals here. Counts
follow the split and the least length the reader chose, so they are added up at each request, from months.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import psycopg

from soca_fm.auth import Access
from soca_fm.registry.plain import words
from soca_fm.registry.series_names import in_language, place_in_language, slovenian

from .context import WEATHER_FROM, Beside
from .judge import Reason
from .sets import DAYS, LEFT, MEASURED, PARTS, SATELLITE, SHORT, TRAIN, WHOLE, Series, config, parts, sort

Conn = psycopg.Connection[Any]
FIRST_YEAR = 1950
SECONDS = {"1h": 3600, "1d": 86400, "1w": 604800}
ORIGINS = (MEASURED, SATELLITE)
BYTES = 7  # of a value in the files of the export, about: a time, a name and a number, packed
_DEPTH = re.compile(r"current_[en]_(\d+)m")  # of the buoy Vida: current_e_12m_cms
STATES = (WHOLE, SHORT, TRAIN, LEFT)
# the families of the pages (web/src/components/catalogue/fields.ts)
FAMILY = {
    "hydro": "water", "marine": "water", "meteo": "weather", "weather": "weather", "nwp": "weather", "climate": "weather",
    "aq": "air", "environment": "radiation", "energy": "energy", "mobility": "mobility", "traffic": "mobility",
    "safety": "mobility", "earth_observation": "earth", "satellite": "earth", "geo": "earth", "socio": "society",
    "calendar": "society", "mixed": "society",
}  # fmt: skip
# what stands beside a target and is no measured series: names, field, unit
COMPUTED = {
    "calendar": ("Calendar: day, week, holidays, school holidays", "Koledar: dan, teden, prazniki, šolske počitnice", "society", None),
    "tp": ("Rain, ECMWF forecast as issued", "Padavine, napoved ECMWF, kot je bila izdana", "weather", "mm"),
    "2t": ("Air temperature, ECMWF forecast as issued", "Temperatura zraka, napoved ECMWF, kot je bila izdana", "weather", "Cel"),
    "wind": ("Wind speed, ECMWF forecast as issued", "Hitrost vetra, napoved ECMWF, kot je bila izdana", "weather", "m/s"),
}  # fmt: skip
CALENDAR = (dt.date(FIRST_YEAR, 1, 1), dt.date(2028, 12, 31))  # it can be computed for any day, so it limits nothing
TERMS = {
    "open": ("Free to use with the source named", "Prosta uporaba z navedbo vira"),
    "inside": ("For learning here only, not passed on", "Samo za učenje pri nas, ne gre naprej"),
    "no": ("Not to be used", "Ni za uporabo"),
}


class NotYet(Exception):
    """Nothing has been judged yet."""


@dataclass(frozen=True)
class Choice:
    """What the reader chose; None: not chosen. The least lengths are in years."""

    split: str | None = None
    min_h: float | None = None
    min_d: float | None = None
    domain: str | None = None
    quantity: str | None = None
    step: int | None = None
    licence: str | None = None
    state: str | None = None
    reason: str | None = None
    q: str | None = None
    source: str | None = None
    inside: bool = False  # files only: also the series that may not be passed on
    satellite: bool = False  # files only: also the series measured from space
    origin: str | None = None
    min_w: float | None = None

    @property
    def split_id(self) -> str:
        cfg = config()
        return str(self.split if self.split in cfg["splits"] else cfg["split"])

    def least(self, step: str) -> float:
        return {"1h": self.min_h, "1d": self.min_d, "1w": self.min_w}[step] or 0.0


@dataclass
class Row:
    s: Series
    key: str
    source_id: int
    source_title: str
    access_class: str
    domain: str
    unit: str | None
    own_name: str | None
    names: tuple[str | None, str | None]  # of the quantity, English and Slovenian
    place: str | None
    place_class: str
    first: dt.date
    last: dt.date
    have: list[int]
    soon: dt.date | None
    beside: list[Beside] = field(default_factory=list)
    alone: bool = True  # no other series of its place has the same quantity and another name

    @property
    def called(self) -> str | None:
        """Its own name; the currents of the buoy have one name at all depths, and only the variable knows which."""
        if self.own_name and (m := _DEPTH.match(self.s.variable or "")):
            return self.own_name.replace("at depth", f"{m[1]} m below the surface")
        return self.own_name

    def name(self, lang: str) -> str:
        en, sl = self.names
        own = self.called
        if lang == "sl" and own and sl and slovenian(own) is None:
            # the quantity says it in Slovenian; the English name only where it alone tells two series apart
            return sl if self.alone else f"{sl} ({own})"
        return in_language(own, lang) or (sl if lang == "sl" else None) or en or self.s.variable or self.key

    def source_name(self, lang: str) -> str:
        """The short one of the page "Data and licences"."""
        said = words().get(self.s.source, {})
        return said.get(f"name_{lang}") or self.source_title


@dataclass
class Judged:
    at: dt.datetime
    rows: dict[int, Row]
    weather_days: dict[int, int]  # year -> days with a run of the weather forecast


_ROWS = """
SELECT t.series_id, t.step, t.first_day, t.last_day, t.reason, t.reason_n, t.reason_of, t.copy_of, t.stretches, t.month0,
       t.have, t.used, t.soon, r.key, r.source_id, so.name, so.title, so.domain, r.access_class, coalesce(q.code, ''),
       coalesce(r.variable, ''), coalesce(r.statistic, ''), r.unit, r.entity_id,
       NULLIF(NULLIF(r.meta ->> 'name', r.variable), r.statistic), q.name_en, q.name_sl, e.name, coalesce(e.access_class, 'public'),
       r.kind
  FROM training_series t JOIN series r USING (series_id) JOIN source so USING (source_id)
  LEFT JOIN quantity q USING (quantity_id) LEFT JOIN entity e USING (entity_id)
 ORDER BY t.series_id
"""
_WEATHER = """
SELECT extract(year FROM r.issue_time)::int, count(DISTINCT r.issue_time::date)::int
  FROM forecast_run r JOIN model m USING (model_id)
 WHERE m.name LIKE 'ecmwf%%' AND r.scenario_run_id IS NULL AND r.status = 'done' GROUP BY 1
"""
_lock = threading.Lock()
_kept: dict[str, Judged] = {}  # by the name of the schema


def judged(conn: Conn) -> Judged:
    """The last judgement, kept in the process until there is a newer one."""
    found = conn.execute(
        "SELECT judged_at, current_schema() FROM training_run ORDER BY judged_at DESC LIMIT 1"
    ).fetchone()
    if found is None:
        raise NotYet
    at, schema = found
    with _lock:
        have = _kept.get(schema)
        if have is not None and have.at == at:
            return have
        rows = {}
        for r in conn.execute(_ROWS).fetchall():
            (sid, step, first, last, code, n, of, copy_of, spans, month0, have_, used, soon, key, source_id, source, title,
             domain, access, quantity, variable, statistic, unit, entity, own, en, sl, place, place_class, origin) = r  # fmt: skip
            s = Series(sid, source, quantity, variable, statistic, entity, step,
                       [(dt.date.fromisoformat(a), dt.date.fromisoformat(b)) for a, b in spans], month0, used,
                       Reason(code, n, of) if code else None, copy_of, key, origin)  # fmt: skip
            rows[sid] = Row(s, key, source_id, title or source, access, FAMILY.get(domain, "other"), unit, own, (en, sl),
                            place, place_class, first, last, have_, soon)  # fmt: skip
        called = defaultdict(set)
        for row in rows.values():
            called[row.s.entity, row.s.quantity].add(row.called)
        for row in rows.values():
            row.alone = len(called[row.s.entity, row.s.quantity]) == 1
        for target, sid, known, why, what, km in conn.execute(
            "SELECT target, series_id, known, why, code, km FROM training_beside ORDER BY target, place"
        ).fetchall():
            if target in rows:
                rows[target].beside.append(Beside(sid, known, why, what or "", km))
        out = Judged(at, rows, dict(conn.execute(_WEATHER).fetchall()))
        _kept[schema] = out
        return out


# ------------------------------------------------------------------ what a caller sees of it
def seen(j: Judged, access: Access) -> list[Row]:
    memo: dict[tuple[str, int], bool] = {}

    def may(r: Row) -> bool:
        key = (r.access_class, r.source_id)
        if key not in memo:
            memo[key] = access.may_see(*key)
        return memo[key]

    return [r for r in j.rows.values() if may(r)]


def _beside(r: Row, j: Judged, access: Access) -> list[Beside]:
    return [b for b in r.beside if b.series is None
            or ((o := j.rows.get(b.series)) is not None and access.may_see(o.access_class, o.source_id))]  # fmt: skip


def group(r: Row, choice: Choice) -> str:
    return sort(r.s, config()["splits"][choice.split_id], choice.least(r.s.step))


def _matches(r: Row, choice: Choice, words: list[str], place: str | None) -> bool:
    if choice.domain and r.domain != choice.domain:
        return False
    if choice.quantity and r.s.quantity != choice.quantity:
        return False
    if choice.source and r.s.source != choice.source:
        return False
    if choice.step and SECONDS[r.s.step] != choice.step:
        return False
    if choice.licence and r.s.licence != choice.licence:
        return False
    if choice.origin and r.s.origin != choice.origin:
        return False
    if words:
        text = " ".join(
            filter(
                None,
                (
                    r.name("en"),
                    r.name("sl"),
                    r.names[0],
                    r.names[1],
                    place,
                    place_in_language(place, "sl"),
                    r.key,
                    r.source_title,
                    r.source_name("en"),
                    r.source_name("sl"),
                ),
            )
        ).lower()
        return all(w in text for w in words)
    return True


def chosen(j: Judged, access: Access, choice: Choice) -> list[tuple[Row, str, Reason | None]]:
    """The rows a choice asks for, each with its group and why it is left out."""
    words = (choice.q or "").lower().split()
    out = []
    for r in seen(j, access):
        if not _matches(r, choice, words, _place(r, access)):
            continue
        state = group(r, choice)
        why = r.s.reason
        if why is None and state == LEFT:
            why = Reason("too_short", round(r.s.usable_years, 2), choice.least(r.s.step))
        if choice.state and (state == LEFT if choice.state == "taken" else state != choice.state):
            continue
        if choice.reason and (why is None or why.code != choice.reason):
            continue
        out.append((r, state, why))
    return out


def _place(r: Row, access: Access) -> str | None:
    return r.place if access.may_see(r.place_class) else None


# ------------------------------------------------------------------ rows
def _year(row: Series, counts: Iterable[int]) -> Counter[int]:
    out: Counter[int] = Counter()
    for k, n in enumerate(counts):
        out[1970 + (row.month0 + k) // 12] += n
    return out


def _full(counts: Mapping[int, int], per_year: float, first: int, last: int, until: int) -> list[float | None]:
    return [min(100, round(100 * counts.get(y, 0) / per_year)) if first <= y <= last else None
            for y in range(FIRST_YEAR, until + 1)]  # fmt: skip


def _share(s: Series) -> float:
    steps = sum((b - a).days + 1 for a, b in s.stretches) / DAYS[s.step]
    return round(min(100.0, 100 * s.values / steps), 1) if steps else 0.0


def as_row(
    r: Row, state: str, why: Reason | None, j: Judged, access: Access, choice: Choice, lang: str
) -> dict[str, Any]:
    s = r.s
    taken = state != LEFT
    longest = s.longest
    kept = j.rows.get(s.copy_of) if s.copy_of else None
    terms = s.licence
    return {
        "id": str(s.id),
        "series_id": s.id,
        "name": r.name(lang),
        "place": place_in_language(_place(r, access), lang),
        "quantity": s.quantity or s.variable,
        "unit": r.unit,
        "step_s": SECONDS[s.step],
        "domain": r.domain,
        "origin": s.origin,
        "source": s.source,
        "source_title": r.source_name(lang),
        "licence": terms,
        "licence_title": TERMS[terms][lang == "sl"],
        "export": taken and terms == "open",
        "state": state,
        "reason": None if why is None else {
            "code": why.code, "n": why.n, "of": why.of,
            "of_series": kept.s.id if kept and access.may_see(kept.access_class, kept.source_id) else None,
        },
        "first": r.first,
        "last": r.last,
        "usable_years": round(s.usable_years, 2),
        "usable_first": longest[0] if longest else None,
        "usable_last": longest[1] if longest else None,
        "stretches": [list(x) for x in s.stretches],
        "parts": {k: round(v, 2) for k, v in parts(s, config()["splits"][choice.split_id]).items()},
        "values": s.values,
        "share": _share(s),
        "context": len(_beside(r, j, access)) if taken else 0,
        "years": _full(_year(s, r.have), config()["steps"][s.step]["per_year"], r.first.year, r.last.year, j.at.year),
    }  # fmt: skip


def _computed(b: Beside, step: str, j: Judged, lang: str) -> dict[str, Any]:
    """A row for the calendar or a field of the weather forecast."""
    en, sl, domain, unit = COMPUTED[b.code]
    weather = b.code != "calendar"
    first, last = (WEATHER_FROM, j.at.date()) if weather else CALENDAR
    if weather:
        days: Mapping[int, int] = j.weather_days
    else:
        days = dict.fromkeys(range(first.year, last.year + 1), 366)
    until = min(last, j.at.date())
    return {
        "id": b.code, "series_id": None, "name": sl if lang == "sl" else en, "place": None, "quantity": b.code, "unit": unit,
        "step_s": SECONDS[step], "domain": domain, "origin": None, "source": "ecmwf_opendata" if weather else "calendar",
        "source_title": "ECMWF Open Data" if weather else ("Koledar Slovenije" if lang == "sl" else "Calendar of Slovenia"),
        "licence": "open", "licence_title": TERMS["open"][lang == "sl"], "export": True, "state": WHOLE, "reason": None,
        "first": first, "last": last, "usable_years": round(((until - first).days + 1) / 365.25, 2), "usable_first": first,
        "usable_last": until, "stretches": [[first, until]], "parts": dict.fromkeys(PARTS, 0.0), "values": 0, "share": 100.0,
        "context": 0, "years": _full(days, 365.25, first.year, until.year, j.at.year),
    }  # fmt: skip


# ------------------------------------------------------------------ answers
def _counts() -> dict[str, int]:
    return dict.fromkeys((*STATES, "context", "values"), 0)


def _add(c: dict[str, int], r: Row, state: str, beside: bool) -> None:
    c[state] += 1
    if state != LEFT:
        c["context"] += beside
        c["values"] += r.s.values


def _soon(rows: list[Row]) -> list[dict[str, Any]]:
    """By step: how many are still too young, and when nine of ten of them are long enough."""
    by: dict[str, list[dt.date]] = defaultdict(list)
    for r in rows:
        if r.soon:
            by[r.s.step].append(r.soon)
    return [
        {"step_s": SECONDS[k], "series": len(by[k]), "by": sorted(by[k])[int(0.9 * (len(by[k]) - 1))]}
        for k in SECONDS
        if by[k]
    ]


def command(choice: Choice, inside: bool = False, satellite: bool = False) -> str:
    """``satellite``: also the series from space; with ``choice.origin`` only those of one origin."""
    satellite = satellite or choice.origin == SATELLITE
    words = ["python -m soca_fm.training_data export --out DIR", f"--split {choice.split_id}"]
    words += [f"--min-h {choice.min_h:g}"] if choice.min_h else []
    words += [f"--min-d {choice.min_d:g}"] if choice.min_d else []
    words += [f"--min-w {choice.min_w:g}"] if choice.min_w and satellite else []
    words += ["--inside"] if inside else []
    words += [f"--origin {SATELLITE}"] if choice.origin == SATELLITE else ["--satellite"] if satellite else []
    return " ".join(words)


def proposal(conn: Conn, access: Access, choice: Choice) -> tuple[dict[str, Any], set[int]]:
    """Everything but ``origins`` counts the series of one origin, the measured ones unless the caller asks for the others."""
    cfg, j = config(), judged(conn)
    origin = choice.origin or MEASURED
    both = Choice(choice.split, choice.min_h, choice.min_d, min_w=choice.min_w)
    choice = replace(both, origin=origin)
    totals, domains = _counts(), defaultdict(list)
    reasons: Counter[tuple[str, str]] = Counter()
    quantities: Counter[str] = Counter()
    origins = {k: [0, 0] for k in ORIGINS}  # series and values
    shut = dict.fromkeys(ORIGINS, 0)  # of them may not be passed on
    exported = 0
    by_source: Counter[str] = Counter()
    called: dict[str, tuple[str, str]] = {}
    sources = set()
    for r, state, why in chosen(j, access, both):
        if state != LEFT:
            origins[r.s.origin][0] += 1
            origins[r.s.origin][1] += r.s.values
            shut[r.s.origin] += r.s.licence != "open"
        if r.s.origin != origin:
            continue
        measured = state != LEFT and any(b.series is not None for b in _beside(r, j, access))
        _add(totals, r, state, measured)
        domains[r.domain].append((r, state, measured))
        if why:
            reasons[why.code, ""] += 1
        if state != LEFT:
            quantities[r.s.quantity] += 1
            sources.add(r.source_id)
            by_source[r.s.source] += 1
            called.setdefault(r.s.source, (r.source_name("en"), r.source_name("sl")))
            exported += r.s.values if r.s.licence == "open" else 0
    out: list[dict[str, Any]] = []
    for domain, some in domains.items():
        c = _counts()
        for r, state, measured in some:
            _add(c, r, state, measured)
        taken = [r for r, state, _ in some if state != LEFT]
        steps = [(k, [r for r in taken if r.s.step == k]) for k in SECONDS]
        years: Counter[int] = Counter()
        for r in taken:
            years.update(y for y, n in _year(r.s, r.s.used).items() if n)
        terms = Counter(r.s.licence for r in taken)
        out.append({
            "domain": domain, **c,
            "first": min((r.s.stretches[0][0] for r in taken), default=None),
            "last": max((r.s.stretches[-1][1] for r in taken), default=None),
            "steps": [{"step_s": SECONDS[k], "series": len(x), "values": sum(r.s.values for r in x),
                 "whole": {i: sum(sort(r.s, v, choice.least(k)) == WHOLE for r in x) for i, v in cfg["splits"].items()}} for k, x in steps if x],
            "licences": [{"code": k, "series": n} for k, n in sorted(terms.items(), reverse=True)],
            "years": [years[y] for y in range(FIRST_YEAR, j.at.year + 1)],
            "soon": _soon([r for r, _, _ in some]),
        })  # fmt: skip
    hour, day, week, whole = cfg["steps"]["1h"], cfg["steps"]["1d"], cfg["steps"]["1w"], cfg["whole"]
    space, closed = origins[SATELLITE][0], shut[origin]
    # all that is measured from space may be closed: then there is no open file of it to write
    free = command(choice) if origin == MEASURED or exported else None
    body = {
        "computed_at": j.at,
        "splits": [{"id": k, "train_until": v["train_to"], "validation_until": v["validation_to"], "test_until": j.at.date()}
                   for k, v in cfg["splits"].items()],
        "split": choice.split_id,
        "rule": {
            "floor_h": round(hour["floor"] / hour["per_year"], 2),
            "floor_d": round(day["floor"] / day["per_year"], 2),
            "floor_w": round(week["floor"] / week["per_year"], 2),
            "share": 100 * hour["filled"],
            "share_w": round(100 * week["filled"]),
            "max_gap_days": hour["hole"] / 24,
            "max_gap_days_d": day["hole"],
            "max_gap_days_w": 7 * week["hole"],
            "enough": {"train_h": whole["1h"]["train"], "train_d": whole["1d"]["train"],
                       "validation": whole["1h"]["validation"], "test": whole["1h"]["test"],
                       **{f"{p}_w": whole["1w"][p] for p in PARTS}},
        },
        "first_year": FIRST_YEAR,
        "last_year": j.at.year,
        "totals": totals,
        "origin": origin,
        "origins": [{"code": k, "series": n, "values": v} for k, (n, v) in origins.items() if n],
        "domains": sorted(out, key=lambda d: -d["values"]),
        "reasons": [{"code": k, "series": n} for (k, _), n in reasons.most_common()],
        "quantities": [{"code": k, "series": n} for k, n in quantities.most_common() if k],
        "sources": [{"code": k, "name_en": called[k][0], "name_sl": called[k][1], "series": n}
                    for k, n in by_source.most_common()],
        "export": {"values": exported, "bytes": exported * BYTES, "command": free, "inside_series": closed,
                   "inside_command": command(choice, inside=True) if closed else None,
                   "satellite_series": space,
                   "satellite_command": command(both, inside=any(shut.values()), satellite=True) if space else None},
    }  # fmt: skip
    return body, sources


RANK = {WHOLE: 0, SHORT: 1, TRAIN: 2, LEFT: 3}  # those with all three parts first
_SORT: dict[str, Callable[[Any], Any]] = {
    "usable": lambda x: (RANK[x[1]], -x[0].s.usable_years, x[0].s.id),
    "values": lambda x: (-x[0].s.values, x[0].s.id),
    "share": lambda x: (-_share(x[0].s), x[0].s.id),
}


def _page(found: list[Any], cursor: str | None, limit: int) -> tuple[list[Any], str | None]:
    at = int(cursor) if cursor and cursor.isdecimal() else 0
    return found[at : at + limit], str(at + limit) if at + limit < len(found) else None


def series(
    conn: Conn, access: Access, choice: Choice, lang: str, *, sort: str, cursor: str | None, limit: int
) -> tuple[dict[str, Any], set[int]]:
    j = judged(conn)
    found = chosen(j, access, choice)
    found.sort(
        key=_SORT.get(sort) or (lambda x: (x[0].name(lang).lower(), (_place(x[0], access) or "").lower(), x[0].s.id))
    )
    some, following = _page(found, cursor, limit)
    items = [as_row(r, state, why, j, access, choice, lang) for r, state, why in some]
    return {"total": len(found), "next_cursor": following, "items": items}, {r.source_id for r, _, _ in some}


def context_page(
    conn: Conn, access: Access, choice: Choice, lang: str, *, cursor: str | None, limit: int
) -> tuple[dict[str, Any], set[int]]:
    """The usable series with a measured one beside them, the best covered first."""
    j = judged(conn)
    found = [x for x in chosen(j, access, choice)
             if x[1] != LEFT and any(b.series is not None for b in _beside(x[0], j, access))]  # fmt: skip
    split = config()["splits"][choice.split_id]
    found.sort(key=lambda x: (RANK[x[1]], -min(parts(x[0].s, split).values()), -x[0].s.values, x[0].s.id))
    some, following = _page(found, cursor, limit)
    items, sources = [], set()
    for r, state, why in some:
        beside = []
        sources.add(r.source_id)
        for b in _beside(r, j, access):
            if b.series is None:
                row = _computed(b, r.s.step, j, lang)
            else:
                o = j.rows[b.series]
                row = as_row(o, group(o, choice), o.s.reason, j, access, choice, lang)
                sources.add(o.source_id)
            beside.append({**row, "known": b.known, "why": b.why})
        items.append({"target": as_row(r, state, why, j, access, choice, lang), "beside": beside})
    return {"total": len(found), "next_cursor": following, "items": items}, sources


# ------------------------------------------------------------------ files
_CSV = ["key", "name", "place", "quantity", "unit", "step_s", "domain", "origin", "source", "licence", "state", "usable_years",
        "usable_first", "usable_last", "train_years", "validation_years", "test_years", "values", "share", "beside", "reason",
        "found", "asked"]  # fmt: skip


def asked(r: Row, choice: Choice) -> bool:
    """A series measured from space goes into a file only when it is asked for."""
    return r.s.origin != SATELLITE or choice.satellite or choice.origin == SATELLITE


def _for_files(j: Judged, access: Access, choice: Choice) -> list[tuple[Row, str, Reason | None]]:
    """Only what may be passed on, unless the reader asked for the rest too."""
    return [x for x in chosen(j, access, choice)
            if (choice.inside or x[0].s.licence == "open") and asked(x[0], choice)]  # fmt: skip


def as_csv(conn: Conn, access: Access, choice: Choice, lang: str) -> str:
    j = judged(conn)
    out = io.StringIO()
    writer = csv.DictWriter(out, _CSV, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for r, state, why in sorted(_for_files(j, access, choice), key=lambda x: (x[0].domain, x[0].s.quantity, x[0].s.id)):
        row = as_row(r, state, why, j, access, choice, lang)
        beside = _beside(r, j, access) if state != LEFT else []
        beside = [b for b in beside if choice.inside or b.series is None or j.rows[b.series].s.licence == "open"]
        names = [j.rows[b.series].key if b.series is not None else b.code for b in beside]
        reason = row["reason"] or {}
        safe = {k: "'" + v if isinstance(v, str) and v[:1] in "=+-@" else v for k, v in row.items()}
        writer.writerow({**safe, **{f"{k}_years": v for k, v in row["parts"].items()}, "key": r.key,
                         "beside": " ".join(names), "reason": reason.get("code"), "found": reason.get("n"),
                         "asked": reason.get("of")})  # fmt: skip
    return out.getvalue()


def card_of(
    conn: Conn, taken: Sequence[tuple[Row, str]], choice: Choice, j: Judged, lang: str, written: dt.date | None = None
) -> str:
    from soca_fm.ingest import published

    from .card import write

    credit = {
        name: (title, attribution, terms, url)
        for name, title, attribution, terms, url in conn.execute(
            "SELECT name, title, attribution, licence, licence_url FROM source WHERE source_id = ANY(%s)",
            [sorted({r.source_id for r, _ in taken})],
        ).fetchall()
    }
    if "published" in credit:
        credit |= published.credits()  # each set has authors and a licence of its own
    return write(taken, choice, credit, j.at, lang, written)


def as_card(conn: Conn, access: Access, choice: Choice, lang: str) -> str:
    j = judged(conn)
    return card_of(
        conn, [(r, state) for r, state, _ in _for_files(j, access, choice) if state != LEFT], choice, j, lang
    )
