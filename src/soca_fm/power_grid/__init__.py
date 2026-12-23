"""The electricity of one day in Slovenia: plants, kinds of production, use and borders (dashboard "power-grid", D-176).

Everything is read from the store, only for who may see it: neither ELES nor ENTSO-E lets us show the values to all.

- ``day``: production by kind and use every quarter of an hour (ELES), the flow over each border (ENTSO-E), and the plants
  that have a series of their own. The parts end at different times, so each says when.
- ``lines``: what ELES measured on some lines from January 2015 to January 2017, by the hour. ELES does not document the
  sign. For the lines to Austria and Croatia it was found by comparison with the border flows of the same hours (D-176):
  plus is out of Slovenia. For all others the direction is not known, and the answer gives no sign.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from soca_fm.store import read
from soca_fm.store.queries import registry

ZONE = ZoneInfo("Europe/Ljubljana")
QUARTER, HOUR = dt.timedelta(minutes=15), dt.timedelta(hours=1)

KINDS = ("nuclear", "coal", "gas", "oil", "hydro", "pumped_storage", "solar", "wind", "biomass", "waste",
         "other_renewable", "other_nonrenewable")  # fmt: skip
PRODUCTION = "eles_slovenija:production_"
USE, PUMPING = "eles_slovenija:consumption_gross_est", "eles_slovenija:pumping_avce"
BORDERS = {"AT": "AT", "HU": "HU", "HR": "HR", "IT": "IT_NORD"}
FLOW = "entsoe:si:flow_"
UNIT = "entsoe:si:gen_units:"
# the plants with series of their own, by their EIC code: kind, what they give, and what they take (pumping)
PLANTS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "28W-G-000000119L": ("nuclear", (PRODUCTION + "nuclear",), ()),  # Krško
    "28W-G-000000080M": ("coal", (UNIT + "28W-G-000000055L", UNIT + "28W-G-000000121Y"), ()),  # Šoštanj 5 and 6
    "28W-G-000000122W": ("gas", (UNIT + "28W-G-0000000130", UNIT + "28W-G-000000014Z"), ()),  # Brestanica 4 and 5
    "28W-G-0000000009": ("pumped_storage", (PRODUCTION + "pumped_storage",), (PUMPING,)),  # Avče
}

# MW: a border that is 0 both ways, while production, use and pumping say more than this besides, has no value there.
# Of 151 such quarters in 60 days, 146 were true (within 10 MW) and 5 a gap of the source (more than 100 MW).
MISFIT = 50

# today opens only while its newest value is not older than this: it comes every hour, so a run or two may fail
FRESH = dt.timedelta(hours=4)

LINE = "eles:line_flow:"
FROM, TO = dt.date(2015, 1, 1), dt.date(2017, 1, 15)  # the whole days that ELES gave
MOST = 3000  # MW: a line cannot carry more, so such a value is an error of the source
# the lines whose sign is known: plus is out of Slovenia, into this country
OUT = {
    "220_kv_obersielach_podlog": "AT", "400_kv_maribor_kainachtal_473": "AT", "400_kv_maribor_kainachtal_474": "AT",
    "110_kv_formin_nedeljanec": "HR", "110_kv_ilirska_bistrica_matulji": "HR", "110_kv_koper_buje": "HR",
    "220_kv_divaca_pehlin": "HR", "220_kv_zerjavinec_cirkovce": "HR", "400_kv_divaca_melina": "HR",
    "400_kv_tumbri_krsko_i": "HR", "400_kv_tumbri_krsko_ii": "HR",
}  # fmt: skip
OTHERS = (
    "220_kv_bericevo_klece", "220_kv_bericevo_podlog", "220_kv_divaca_padriciano", "220_kv_klece_divaca",
    "220_kv_sostanj_podlog", "400_kv_bericevo_divaca", "400_kv_bericevo_krsko_i", "400_kv_bericevo_krsko_ii",
    "400_kv_bericevo_okroglo_i", "400_kv_bericevo_okroglo_ii", "400_kv_bericevo_podlog", "400_kv_divaca_redipuglia",
    "400_kv_maribor_krsko", "400_kv_maribor_podlog", "400_kv_sostanj_podlog",
)  # fmt: skip

Answer = tuple[dict[str, Any], set[int]]
Values = list[float | None]


def bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """The day by the clock in Slovenia, in UTC: 23, 24 or 25 hours."""
    first = dt.datetime.combine(day, dt.time(), ZONE)
    last = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), ZONE)
    return first.astimezone(dt.UTC), last.astimezone(dt.UTC)


def _columns(conn: Any, access: Any, found: Mapping[str, Any], day: dt.date, step: dt.timedelta) -> pd.DataFrame:
    """A column for every series, a row for every step of the day; no value where there is none."""
    return _read(conn, access, found, *bounds(day), step)


def _finished(conn: Any, access: Any, found: Mapping[str, Any], day: dt.date) -> pd.DataFrame:
    """The quarters of a day without the newest one of each series: both sources give it before it is complete, and it is
    too low then. One quarter of the next day is read too: if it is there, the last one of this day is complete."""
    first, end = bounds(day)
    frame = _read(conn, access, found, first, end + QUARTER, QUARTER)
    for key in frame.columns:
        newest = frame[key].last_valid_index()
        if newest is not None:
            frame.loc[newest, key] = None
    return frame.iloc[:-1]


def _read(
    conn: Any, access: Any, found: Mapping[str, Any], first: dt.datetime, end: dt.datetime, step: dt.timedelta
) -> pd.DataFrame:
    times = pd.date_range(first, end - step, freq=step)
    ids = {int(s["series_id"]): key for key, s in found.items()}
    rows = read.read_series(list(ids), first, end - step, access=access, conn=conn)
    if rows.empty:
        return pd.DataFrame(index=times, columns=list(found), dtype=float)
    wide = rows.assign(key=rows["series_id"].map(ids)).pivot_table(index="ts", columns="key", values="value")
    return wide.reindex(index=times, columns=list(found)).astype(float)


def _list(column: pd.Series) -> Values:
    return [None if pd.isna(v) else round(float(v), 1) for v in column]


def _sum(frame: pd.DataFrame, keys: tuple[str, ...]) -> pd.Series | None:
    """The sum where every part has a value; None when a part has no series."""
    if not keys or not set(keys) <= set(frame.columns):
        return None
    return frame[list(keys)].sum(axis=1, skipna=False)


def _last(column: pd.Series) -> dt.datetime | None:
    at = column.last_valid_index()
    return None if at is None else at.to_pydatetime()


def _sources(found: Mapping[str, Any]) -> set[int]:
    return {int(s["source_id"]) for s in found.values()}


def keys(view: str) -> list[str]:
    """The series behind a part of the dashboard: "day" or "archive"."""
    if view == "archive":
        return [LINE + slug for slug in (*OUT, *OTHERS)]
    flows = [k for z in BORDERS.values() for k in (f"{FLOW}si_to_{z}", f"{FLOW}{z}_to_si")]
    units = {k for _, gives, takes in PLANTS.values() for k in (*gives, *takes)}
    return sorted({*(PRODUCTION + k for k in KINDS), USE, PUMPING, *units, *flows})


def _borders(frame: pd.DataFrame, doubted: list[tuple[str, dt.datetime]]) -> dict[str, pd.Series]:
    """The flow over each border, plus is out of Slovenia. ENTSO-E sometimes has 0 both ways where a value is missing:
    where the balance of the country contradicts such a 0, it is left out. Where the balance is not known, the mark
    `suspect` in the store decides (``doubted``: series and time)."""
    pairs = {c: (f"{FLOW}si_to_{z}", f"{FLOW}{z}_to_si") for c, z in BORDERS.items()}
    net = {c: frame[a] - frame[b] for c, (a, b) in pairs.items() if a in frame and b in frame}
    made = _sum(frame, tuple(PRODUCTION + k for k in KINDS))
    misfit = pd.Series(float("nan"), index=frame.index)
    if len(net) == len(BORDERS) and made is not None and USE in frame and PUMPING in frame:
        misfit = (made - frame[USE] - frame[PUMPING] - sum(net.values())).abs()
    for c, flow in net.items():
        zero = (frame[pairs[c][0]] == 0) & (frame[pairs[c][1]] == 0)
        mark = frame.index.isin([at for key, at in doubted if key in pairs[c]])
        net[c] = flow.mask(zero & ((misfit > MISFIT) | (misfit.isna() & mark)))
    return net


def day(conn: Any, access: Any, on: dt.date | None, now: dt.datetime) -> Answer:
    """One day; without ``on`` today, or yesterday while today has less than an hour or its values have stopped."""
    today = now.astimezone(ZONE).date()
    kinds = {k: PRODUCTION + k for k in KINDS}
    found = registry.series_of_keys(conn, access, keys("day"))
    body: dict[str, Any] = {
        "allowed": bool(found), "date": None, "today": None, "first": None, "step_s": int(QUARTER.total_seconds()),
        "kinds": {}, "use": [], "pumping": [], "borders": {}, "plants": [], "until": {},
    }  # fmt: skip
    if not found:
        return body, set()
    frame = _finished(conn, access, found, on or today)
    if on is None:
        on = today
        newest = _last(frame[USE]) if USE in frame else None
        if newest is None or frame[USE].count() < HOUR / QUARTER or now - newest > FRESH:
            on = today - dt.timedelta(days=1)
            frame = _finished(conn, access, found, on)
    body |= {"date": on, "today": today, "first": bounds(on)[0]}
    body["kinds"] = {k: _list(frame[key]) for k, key in kinds.items() if key in frame}
    for name, key in (("use", USE), ("pumping", PUMPING)):
        body[name] = _list(frame[key]) if key in frame else []
    if USE in frame:
        body["until"]["production"] = _last(frame[USE])
    doubted = registry.marked(conn, access, [k for k in found if k.startswith(FLOW)], "suspect", *bounds(on))
    for country, flow in _borders(frame, doubted).items():
        body["borders"][country] = _list(flow)
        ends = [t for t in (_last(flow), body["until"].get("borders")) if t is not None]
        body["until"]["borders"] = min(ends, default=None)
    where = registry.entities_of_codes(conn, access, "eic", list(PLANTS))
    for code, (kind, gives, takes) in PLANTS.items():
        made, taken = _sum(frame, gives), _sum(frame, takes)
        if made is None or code not in where:
            continue
        net = made if taken is None else made - taken
        body["plants"].append({"entity_id": where[code], "kind": kind, "mw": _list(net), "until": _last(net)})
    return body, _sources(found)


def lines(conn: Any, access: Any, on: dt.date) -> Answer:
    """What ELES measured on its lines on one day of 2015 to 2017; both circuits of a line are added."""
    found = registry.series_of_keys(conn, access, keys("archive"))
    body: dict[str, Any] = {"allowed": bool(found), "first_day": FROM, "last_day": TO, "first": None, "step_s": 3600,
                            "lines": [], "borders": {}}  # fmt: skip
    if not found:
        return body, set()
    frame = _columns(conn, access, found, on, HOUR)
    frame = frame.where(frame.abs() <= MOST)
    body["first"] = bounds(on)[0]
    # a series that is not tied to its line belongs to the whole country: it counts for the border, but is not drawn
    drawn = registry.line_entities(conn, access, sorted({int(s["entity_id"]) for s in found.values()}))
    circuits: dict[tuple[int, str | None], list[str]] = {}
    for key, s in found.items():
        if int(s["entity_id"]) in drawn:
            circuits.setdefault((int(s["entity_id"]), OUT.get(key.removeprefix(LINE))), []).append(key)
    for (entity, out), of in sorted(circuits.items(), key=lambda c: c[0][0]):
        flow = _sum(frame, tuple(of))
        assert flow is not None
        body["lines"].append({"entity_id": entity, "out": out, "mw": _list(flow if out else flow.abs())})
    for country in ("AT", "HR"):
        total = _sum(frame, tuple(LINE + slug for slug, c in OUT.items() if c == country))
        if total is not None:
            body["borders"][country] = _list(total)
    return body, _sources(found)
