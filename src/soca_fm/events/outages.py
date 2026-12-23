"""Grid outages from the hourly outage tables of ENTSO-E.

The connector keeps no outage documents, only what it made of them: per generation unit the MW
unavailable in each hour, per transmission line 0 or 1, planned and forced apart
(``entsoe:si:outage_generation:<EIC>:<planned|forced>``, ``entsoe:si:outage_line:...``). An outage
is read back from them as an unbroken run of hours above zero; its magnitude is the largest MW of
the run. So times are to the hour, and two outages of one unit that touch become one.

Runs cross the yearly files, so all outage tables are read together, and what they give is
everything the source has: an outage that a later download no longer shows is deleted.

``outage_<asset>_recent`` comes every hour and ends with the hour that is running (D-177). Where it has a
series, its hours count and not those of the yearly file. An outage that is still going on ends where ENTSO-E
announces it (column ``until``), not with the last hour of the table.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .store import Parsed, band

SOURCE = "entsoe"
MW = (10.0, 50.0, 150.0, 400.0)  # severity 0 below 10 MW, ... 4 from 400 MW (generation units only)
HOUR = pd.Timedelta(hours=1)


@lru_cache(maxsize=1)
def codes() -> dict[str, dict[str, str]]:
    """``eic.csv``: what is behind the codes of Slovenia (see ``soca_fm.infra.eic``)."""
    with (Path(__file__).parent / "eic.csv").open(encoding="utf-8", newline="") as f:
        return {r["eic"]: r for r in csv.DictReader(f)}


def _read(paths: list[Path]) -> list[pd.DataFrame]:
    """The tables, those of the last days last, without what they replace in the yearly ones."""
    frames: list[pd.DataFrame] = []
    late: list[pd.DataFrame] = []
    for p in paths:
        recent = p.stem.endswith("_recent")
        d = pd.read_parquet(p) if recent else pd.read_parquet(p, columns=["series_id", "timestamp", "value"])
        d["timestamp"] = pd.to_datetime(d["timestamp"], utc=True)
        if "until" not in d:
            d["until"] = pd.Series(pd.NaT, index=d.index, dtype="datetime64[us, UTC]")
        (late if recent else frames).append(d[["series_id", "timestamp", "value", "until"]])
    for r in late:
        if r.empty:
            continue
        first, last, keys = r["timestamp"].min(), r["timestamp"].max(), set(r["series_id"])
        frames = [
            d[~(d["timestamp"].between(first, last) & d["series_id"].isin(keys))]
            if d["timestamp"].max() >= first
            else d
            for d in frames
        ]
    return frames + late


def parse(paths: list[Path]) -> Parsed:
    """``raw/entsoe/outage_*.parquet``, all of them."""
    frames = _read(paths)
    columns = ["type", "ext_id", "t_start", "t_end", "geom_quality", "severity", "magnitude", "attrs"]
    if not frames:
        return Parsed(pd.DataFrame(columns=columns), whole=True)
    d = pd.concat(frames, ignore_index=True)
    read = len(d)
    d = (
        d[d["value"] > 0]
        .drop_duplicates(["series_id", "timestamp"], keep="last")
        .sort_values(["series_id", "timestamp"])
    )
    if d.empty:
        return Parsed(pd.DataFrame(columns=columns), whole=True, rows_read=read)
    fresh = (d["series_id"] != d["series_id"].shift()) | (d["timestamp"] - d["timestamp"].shift() != HOUR)
    runs = (
        d.assign(run=fresh.cumsum())
        .groupby("run")
        .agg(key=("series_id", "first"), start=("timestamp", "min"), last=("timestamp", "max"), top=("value", "max"))
        .join(d.assign(run=fresh.cumsum()).drop_duplicates("run", keep="last").set_index("run")["until"])
    )
    end = (runs["last"] + HOUR).where(runs["until"].isna() | (runs["until"] <= runs["last"] + HOUR), runs["until"])
    part = runs["key"].str.split(":", expand=True)  # entsoe : si : outage_<asset> : <EIC> : <planned|forced>
    asset, eic, why = part[2].str.replace("outage_", "", regex=False), part[3], part[4]
    unit = asset == "generation"
    rows = pd.DataFrame(
        {
            "type": ("grid_outage_" + why).where(why.isin(["planned", "forced"]), "grid_outage").to_numpy(),
            "ext_id": (runs["key"] + "|" + runs["start"].dt.strftime("%Y-%m-%dT%H:%MZ")).to_numpy(),
            "t_start": runs["start"].to_numpy(),
            "t_end": end.to_numpy(),
            "geom_quality": "unknown",
            "severity": [band(v, MW) if u else None for v, u in zip(runs["top"], unit, strict=True)],
            "magnitude": runs["top"].where(unit).to_numpy(),
            "attrs": [
                {"asset": a, "eic": e, "series": k, "time_precision": "hour"}
                | ({"name": codes()[e]["name"]} if e in codes() else {})
                for a, e, k in zip(asset, eic, runs["key"], strict=True)
            ],
        }
    )
    return Parsed(rows, whole=True, rows_read=read)


# The unit's name is in the registry, with the series the outage was read from.
NAMES = """
UPDATE event e SET attrs = e.attrs || jsonb_build_object('name', r.meta->>'unit_name')
  FROM series r, source s
 WHERE s.name = %(source)s AND e.source_id = s.source_id AND e.type LIKE 'grid_outage%%'
   AND r.key = e.attrs->>'series' AND r.meta->>'unit_name' IS NOT NULL
   AND e.attrs->>'name' IS DISTINCT FROM r.meta->>'unit_name'
"""

__all__ = ["NAMES", "SOURCE", "codes", "parse"]
