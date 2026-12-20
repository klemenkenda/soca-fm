"""Traffic accidents from the yearly files of the police, one event per accident.

The files have one row per person involved. Of an accident only what the heatmap keeps is taken
(D-024): when, how serious, where, and the administrative unit. Nothing about the people: no
age, sex, injury, alcohol, citizenship, role.

Places are in the national grid: D48/GK up to 2014 and D96/TM from 2015 (D-024: the other way
round the motorway accidents lie some 600 m from the motorway). They are transformed in the
database. The police give the hour of the day, not the minute: ``attrs.time_precision``.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pandas as pd

from soca_fm.ingest import limits, timeutil

from .store import Parsed

D96_SINCE = 2015
KEPT = ["ZaporednaStevilkaPN", "KlasifikacijaNesrece", "UpravnaEnotaStoritve", "DatumPN", "UraPN",
        "GeoKoordinataX", "GeoKoordinataY"]  # fmt: skip
SEVERITY = (("SMRTNIM", 4), ("HUDO", 3), ("LAŽJO", 2), ("MATERIALNO", 1))
# The grid inside which Slovenia lies; outside it the coordinate is a typing mistake or a zero.
EAST, NORTH = (370_000, 630_000), (25_000, 200_000)


def _severity(text: object) -> int | None:
    return next((n for word, n in SEVERITY if isinstance(text, str) and word in text.upper()), None)


def parse(path: Path) -> Parsed:
    """``raw/police_accidents/files/pn<year>.zip``."""
    m = re.search(r"pn(\d{4})\.zip$", path.name)
    if not m:
        raise ValueError(f"{path.name}: not a yearly file of the police")
    year = int(m[1])
    with zipfile.ZipFile(path) as z:
        b = limits.member(z, next(n for n in z.namelist() if n.lower().endswith(".csv")))
    try:
        text = b.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = b.decode("cp1250")
    d = pd.read_csv(io.StringIO(text), sep=";", dtype=str, usecols=lambda c: c in KEPT)
    people = len(d)
    d = d.drop_duplicates("ZaporednaStevilkaPN")
    day = pd.to_datetime(d["DatumPN"], format="%d.%m.%Y", errors="coerce")
    d, day = d[day.notna()], day[day.notna()]
    hour = pd.to_numeric(d["UraPN"].str.replace(",", ".", regex=False), errors="coerce") if "UraPN" in d else None
    known = hour.between(0, 24, inclusive="left") if hour is not None else pd.Series(False, index=d.index)
    local = day + pd.to_timedelta(hour.where(known, 0).astype(int) if hour is not None else 0, unit="h")
    start = timeutil.local_to_utc(local, ambiguous="first", nonexistent="shift_forward")
    north, east = (pd.to_numeric(d[c], errors="coerce") for c in ("GeoKoordinataX", "GeoKoordinataY"))
    placed = east.between(*EAST) & north.between(*NORTH)
    attrs = [
        {"local_day": f"{a:%Y-%m-%d}", "time_precision": "hour" if k else "day", "admin_unit": ue, "class": cls}
        for a, k, ue, cls in zip(day, known, d["UpravnaEnotaStoritve"], d["KlasifikacijaNesrece"], strict=True)
    ]
    rows = pd.DataFrame(
        {
            "type": "traffic_accident",
            "ext_id": (f"{year}-" + d["ZaporednaStevilkaPN"]).to_numpy(),
            "t_start": start.to_numpy(),
            "x": east.where(placed).to_numpy(),
            "y": north.where(placed).to_numpy(),
            "srid": 3794 if year >= D96_SINCE else 3912,
            "geom_quality": ["exact" if p else "unknown" for p in placed],
            "severity": [_severity(c) for c in d["KlasifikacijaNesrece"]],
            "attrs": attrs,
        }
    )
    return Parsed(rows, rows_read=people)


__all__ = ["D96_SINCE", "parse"]
