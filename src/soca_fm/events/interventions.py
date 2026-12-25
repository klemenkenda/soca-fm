"""Emergency interventions of the 112 system SPIN (D-025): the yearly report and the live list.

Privacy, the rules of D-025 and of plan 10:

- The live list has a text per incident that can be about identifiable people. The connector does
  not store it, and this importer reads the columns it names and no others: a text that turned up
  in the file would still not reach the database.
- Help with ill people never gets a position, whatever the file says. The list can name an incident
  otherwise before or after; then no live row of its start and municipality has one (``no_place``).
- Positions of the live list are rounded to about 1 km by the connector and stay ``approximate``.
- The report names only the municipality: no geometry.

An *incident* (a distinct start time, type and municipality) is one event. The units, people and
cost of the report are summed over its rows (one row per unit); the cost, in euros, is the
magnitude. The live list and the report describe the same incidents under ids that cannot be
matched: events of the live list carry ``attrs.live = true``, and counts must take one or the other.

The live list often names what happened only some polls after the incident came. The name is part of our id,
so the row without a name then goes (``_renamed``). Two rows with different names both stay.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from soca_fm.ingest import sos112, textutil

from .store import Parsed

UNITS = (2, 3, 5, 10)  # severity 0 for one unit, 1 for two, 2 for three or four, 3 up to nine, 4 from ten
MEDICAL = 20600  # dogodekPodskupinaId: help with ill people
LIVE_COLUMNS = ["start", "reported", "type", "event", "municipality", "lat", "lon"]
# SPIN groups without a type of ours
OTHER = {"untyped", "retired"}
# incidents that began before this keep their doubled rows, and the places of these, until they are cleaned up by hand
RENAMED_FROM = pd.Timestamp("2026-12-26", tz="UTC")
_NO_PLACE = """
UPDATE event e SET geom = NULL, geom_quality = 'unknown'
  FROM event ill, source s
 WHERE s.name = 'sos112' AND e.source_id = s.source_id AND ill.source_id = s.source_id
   AND ill.type = 'intervention_medical' AND ill.t_start >= %s
   AND e.t_start = ill.t_start AND e.attrs->>'municipality' IS NOT DISTINCT FROM ill.attrs->>'municipality'
   AND starts_with(e.ext_id, 'live:') AND starts_with(ill.ext_id, 'live:') AND e.geom IS NOT NULL
"""


def _type(group: str) -> str:
    return "intervention_other" if group in OTHER else f"intervention_{group}"


def parse_archive(path: Path) -> Parsed:
    """``raw/sos112/files/interventions_<year>.json.gz``: the report of one year, one row per unit."""
    js = json.loads(gzip.decompress(path.read_bytes()))
    rows = js["value"] if isinstance(js, dict) else js
    if not rows:
        return Parsed(pd.DataFrame(columns=["type", "ext_id", "t_start"]))
    d = pd.DataFrame(rows)
    for c in ("dogodekSkupinaId", "dogodekPodskupinaId", "dogodekId"):
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(-1).astype(int)
    year = pd.to_datetime(d["nastanekCas"], format="ISO8601").dt.year
    cost = pd.to_numeric(d[sos112.MEASURES["cost_eur"][0]], errors="coerce").fillna(0.0)
    d["cost"] = cost.where(year > 2006, cost / sos112.SIT_PER_EUR)  # tolars until the end of 2006
    d["people"] = pd.to_numeric(d[sos112.MEASURES["personnel"][0]], errors="coerce").fillna(0)
    d["injured"] = pd.to_numeric(d[sos112.MEASURES["injured_rescuers"][0]], errors="coerce").fillna(0)
    g = d.groupby(["nastanekCas", "dogodekId", "obcinaMID"], sort=False, dropna=False)
    inc = g.agg(
        group=("dogodekSkupinaId", "first"),
        subgroup=("dogodekPodskupinaId", "first"),
        municipality=("obcinaNaziv", "first"),
        centre=("coezrNaziv", "first"),
        units=("nastanekCas", "size"),
        people=("people", "sum"),
        injured=("injured", "sum"),
        cost=("cost", "sum"),
    ).reset_index()
    group = inc["group"].map(lambda c: sos112.GROUPS.get(c, ("other",))[0])
    kind = [
        "intervention_medical" if sub == MEDICAL else _type(grp)
        for sub, grp in zip(inc["subgroup"], group, strict=True)
    ]
    known = {f"intervention_{s}" for s, _ in sos112.GROUPS.values()} | {"intervention_medical"}
    kind = [k if k in known else "intervention_other" for k in kind]
    attrs = [
        {
            "subtype": sos112.TYPES.get(r["subgroup"], (None,))[0],
            "spin_event": r["dogodekId"] if r["dogodekId"] > 0 else None,
            "municipality": r["municipality"],
            "municipality_mid": r["obcinaMID"],
            "centre": r["centre"],
            "units": r["units"],
            "people": int(r["people"]),
            "injured_rescuers": int(r["injured"]) or None,
            "cost_eur": round(float(r["cost"]), 2) or None,
        }
        for r in inc.to_dict("records")
    ]
    out = pd.DataFrame(
        {
            "type": kind,
            "ext_id": (
                inc["nastanekCas"].astype(str) + "|" + inc["dogodekId"].astype(str) + "|" + inc["obcinaMID"].astype(str)
            ).to_numpy(),
            "t_start": sos112._utc(inc["nastanekCas"]).to_numpy(),
            "geom_quality": "unknown",
            # the municipality by the identifier of the report (MID): an entity once the register is in
            "entity_key": [f"gurs_obcina_mid:{m}" if pd.notna(m) else None for m in inc["obcinaMID"]],
            "severity": [sum(1 for e in UNITS if n >= e) for n in inc["units"]],
            "magnitude": inc["cost"].round(2).where(inc["cost"] > 0).to_numpy(),
            "attrs": attrs,
        }
    )
    return Parsed(out, rows_read=len(d))


def _live_id(start: pd.Timestamp, municipality: Any, name: str) -> str:
    return "live:" + hashlib.sha1(f"{start.isoformat()}|{municipality}|{name}".encode()).hexdigest()[:20]


def _renamed(d: pd.DataFrame, names: pd.Series, ids: list[str]) -> list[tuple[str, str]]:
    """(id without a name, id with it) of the incidents that have a name, unless the list still has both."""
    have = set(ids)
    pairs = [
        (_live_id(s, m, ""), i)
        for s, m, n, i in zip(d["start"], d["municipality"], names, ids, strict=True)
        if n and s >= RENAMED_FROM
    ]
    return [(old, new) for old, new in pairs if old not in have]


def parse_live(path: Path) -> Parsed:
    """``raw/sos112/files/live_events.parquet``: what the connector keeps of the list behind the
    public map."""
    import pyarrow.parquet as pq

    have = set(pq.read_schema(path).names)
    d = pd.read_parquet(path, columns=[c for c in LIVE_COLUMNS if c in have])  # these columns, whatever else is there
    d = d.dropna(subset=["start"])
    name = d["event"].fillna("").astype(str)
    ill = name.str.lower().str.contains("obolel")
    kind = d["type"].map(lambda t: _type(sos112.LIVE_TYPES[t][0]) if t in sos112.LIVE_TYPES else "intervention_other")
    kind = kind.where(~ill, "intervention_medical")
    placed = d["lat"].notna() & d["lon"].notna() & ~ill
    ids = [_live_id(s, m, e) for s, m, e in zip(d["start"], d["municipality"], name, strict=True)]
    attrs: list[dict[str, Any]] = [
        {"live": True, "municipality": m, "subtype_name": e or None, "reported": r}
        for m, e, r in zip(d["municipality"], name, d["reported"], strict=True)
    ]
    out = pd.DataFrame(
        {
            "type": kind.to_numpy(),
            "ext_id": ids,
            "t_start": d["start"].to_numpy(),
            "x": d["lon"].where(placed).to_numpy(),
            "y": d["lat"].where(placed).to_numpy(),
            "srid": 4326,
            "geom_quality": ["approximate" if p else "unknown" for p in placed],
            # the live list has the name only: the code under which the 112 series know the municipality
            "entity_key": [
                f"obcina:{textutil.slug(m)}" if isinstance(m, str) and m.strip() else None for m in d["municipality"]
            ],
            "attrs": attrs,
        }
    )
    return Parsed(out, renamed=_renamed(d, name, ids), rows_read=len(d))


def no_place(conn: psycopg.Connection[Any], _path: Path) -> int:
    """After the events of the live list: the rows of an incident that is, or was, help with ill people lose their place."""
    return conn.execute(_NO_PLACE, [RENAMED_FROM.to_pydatetime()]).rowcount


__all__ = ["LIVE_COLUMNS", "no_place", "parse_archive", "parse_live"]
