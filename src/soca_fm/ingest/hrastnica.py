"""Water level of the stream Hrastnica at three places, from files that the owner of the gauges hands over (D-239).

    <data>/raw/hrastnica/files/1/*.csv     the files of place 1; 2 and 3 likewise. Their names do not matter
    <data>/raw/hrastnica/places.json       what the places are called and what is marked there

Nothing is downloaded: the platform that shows these gauges forbids programs in its terms. A new file is put beside the
others and ``python -m soca_fm.ingest hrastnica`` is run again. The repository is public and the source is not, so the names
of the places, the marks and the municipality are only in ``places.json``::

    {"municipality": "...", "places": {"1": {"name": "...", "marks": [{"name": "...", "value": 0}], "lat": null, "lon": null}}}

- **What:** two columns, a time with its offset and the level in cm. The gauges read about every 10 minutes; a file has some
  1,000 rows, so a long period comes in **means over long steps** (six months: 6 h 26 min, a week: about 10 minutes).
- **The time is the beginning of the step:** the last step of a file, cut short when it was made, has the mean of fewer
  readings than the others. That last one is left out, as it is not whole.
- **Files of different steps are one series, and the finer one leads.** A longer step that begins inside a shorter one is
  taken back: stored without a value and with the flag ``replaced``, which hides it.
- **Where a gauge was silent the platform repeats its last value.** Such steps are ``filled``: stored without a value. The first of
  a run is kept, as it was measured. Two rules (``CALM``, ``SAME``), chosen on the files of 2026: a whole number that stands for
  more than 60 hours (this small stream stood still for up to 51 hours, and the silent times are 70 hours and longer), and a mean
  with a fraction that comes at least six times in a row over more than six hours (by chance it does up to five times).
  A shorter silence at a whole number cannot be told from a calm stream. When it is known from elsewhere, it is written into
  ``places.json`` beside ``marks``, as ``"silent": [["2026-07-01T10:05:00+02:00", "2026-07-02T00:00:00+02:00"]]``: the steps
  that begin after its start and before its end are ``filled`` too. The step in which it begins stays. When a later file still
  repeats the value, the end has to be moved.
- **The zero point** of each gauge is its own, and is not known; nor is the position. Without a position a place still belongs
  to the municipality that ``places.json`` names (``entity.parent_id``).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import save_frame, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .meta import SeriesMeta

log = logging.getLogger("soca_fm.ingest")

NAME = "hrastnica"
DOMAIN = "hydro"
DESCRIPTION = "Water level of the stream Hrastnica at three places, from files handed over"
AUTH = None
PROVENANCE = dict(
    publisher="Owner of the gauges on the stream Hrastnica",
    landing=None,
    unnamed="the owner hands over files; nothing is downloaded (D-239)",
    endpoints=[],
    docs=None,
    licence="not stated by the publisher; cooperation in preparation",
    licence_short="not stated",
    licence_url=None,
    attribution="Local gauges on the stream Hrastnica",
    conditions=["with a login only (D-239)"],
    notes="Raw values, unchecked. Means over steps as long as each file has them.",
    watch=["licence, positions and zero points of the gauges are to be settled with the owner"],
    checked="2026-12-31",
)
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("files", mode="import", chunked=False)],  # when there are new ones
    default=("files",),
)
PLACES = ("1", "2", "3")
VARIABLE = "water_level_cm"
REPLACED, FILLED = "replaced", "filled"  # store/flags.py hides them
CALM = pd.Timedelta(hours=60)  # a whole number that stands longer was not measured
# nor was a mean with a fraction that comes so often, and for longer than this
SAME, SAME_FOR = 6, pd.Timedelta(hours=6)
Span = tuple[pd.Timestamp, pd.Timestamp]


def read(path: Path) -> tuple[pd.DataFrame, pd.Timedelta]:
    """The whole steps of a file that have a value (``timestamp``, ``value``), and how long a step is."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        head, *rows = csv.reader(f)
    if len(head) != 2 or head[0] != "time" or len(rows) < 3:
        raise ValueError(f"[{NAME}] not a file of times and levels")
    # "Thu Jan 15 2026 12:00:00 GMT+0100 (Central European Standard Time)"
    times = [dt.datetime.strptime(t.partition(" (")[0], "%a %b %d %Y %H:%M:%S GMT%z") for t, _ in rows]
    df = pd.DataFrame(
        {"timestamp": pd.to_datetime(times, utc=True), "value": [float(v) if v else None for _, v in rows]}
    )
    steps = df["timestamp"].diff().dropna().unique()
    if len(steps) != 1 or steps[0] <= pd.Timedelta(0):
        raise ValueError(f"[{NAME}] the times of a file are not evenly spaced")
    return df.iloc[:-1].dropna(subset=["value"]).reset_index(drop=True), pd.Timedelta(steps[0])


def filled(df: pd.DataFrame) -> pd.Series:
    """Which steps (``timestamp``, ``end``, ``value``) only repeat the last value of a gauge that was silent."""
    run = df.groupby((df["value"] != df["value"].shift()).cumsum())
    lasts = run["end"].transform("max") - run["timestamp"].transform("min")
    broken = (df["value"] - df["value"].round()).abs() > 1e-6
    often = broken & (run["value"].transform("size") >= SAME) & (lasts > SAME_FOR)
    return ((lasts > CALM) | often) & (run.cumcount() > 0)


def spans(about: dict[str, Any]) -> list[Span]:
    """The known silent times of a place. A time without an offset, or an end before its start, is refused."""
    out = []
    for pair in about.get("silent") or []:
        start, end = (dt.datetime.fromisoformat(t) for t in pair)
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            raise ValueError(
                f"[{NAME}] a silent time in places.json needs a start and a later end, both with an offset"
            )
        out.append((pd.Timestamp(start), pd.Timestamp(end)))
    return out


def joined(files: list[tuple[pd.DataFrame, pd.Timedelta]], known: Sequence[Span] = ()) -> tuple[pd.DataFrame, pd.Timedelta]:  # fmt: skip
    """One series of the files of a place (``timestamp``, ``value``, ``quality_flag``), and the longest step left in it.
    ``known``: when its gauge was silent."""
    out = pd.DataFrame({"timestamp": pd.to_datetime([], utc=True), "end": pd.to_datetime([], utc=True), "value": []})
    back = []
    # the finer first; of two alike the one that was made later
    for df, step in sorted(files, key=lambda f: (f[1], -f[0]["timestamp"].max().timestamp() if len(f[0]) else 0)):
        df = df[~df["timestamp"].isin(out["timestamp"])]
        if len(out):
            last = np.searchsorted(out["timestamp"], df["timestamp"], side="right") - 1
            until = out["end"].cummax().to_numpy()[np.maximum(last, 0)]
            inside = (last >= 0) & (df["timestamp"].to_numpy() < until)
            back.append(df.loc[inside, ["timestamp"]])
            df = df[~inside]
        if len(df):
            parts = [out, df.assign(end=df["timestamp"] + step)]
            out = pd.concat([p for p in parts if len(p)]).sort_values("timestamp", ignore_index=True)
    longest = (out["end"] - out["timestamp"]).max()
    silent = filled(out)
    for start, end in known:
        silent |= (out["timestamp"] > start) & (out["timestamp"] < end)
    out = out.drop(columns="end").assign(value=out["value"].mask(silent), quality_flag=np.where(silent, FILLED, ""))
    gone = pd.concat(back).drop_duplicates() if back else pd.DataFrame({"timestamp": []})
    gone = gone[~gone["timestamp"].isin(out["timestamp"])]
    if len(gone):
        out = pd.concat([out, gone.assign(value=np.nan, quality_flag=REPLACED)])
    return out.sort_values("timestamp", ignore_index=True), longest


def described(code: str, about: dict[str, Any], municipality: str | None, step: pd.Timedelta) -> SeriesMeta:
    placed = about.get("lat") is not None and about.get("lon") is not None
    return SeriesMeta(
        f"{NAME}:{code}:{VARIABLE}",
        domain=DOMAIN,
        station_id=code,
        station_name=about.get("name") or f"Hrastnica {code}",
        variable=VARIABLE,
        unit="cm",
        period=f"{round(step.total_seconds() / 60)} minutes",
        statistic="mean",
        time_label="period_start",
        time_source="feed",
        lat=about["lat"] if placed else None,
        lon=about["lon"] if placed else None,
        extra={
            "kind": "surface",
            "river": "Hrastnica",
            "municipality": municipality,
            "covariate_type": "past",
            "marked_levels": [{"name": str(m["name"]), "value": float(m["value"])} for m in about.get("marks") or []],
            "note": "unchecked values of local gauges, each above a zero point of its own; means over steps of "
            "different length, the longest is given",
            "timestamp_note": "UTC, beginning of the step",
        },
    )


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    root = source_dir(NAME)
    try:
        about = json.loads((root / "places.json").read_text("utf-8-sig"))
    except FileNotFoundError:
        about = {}
        log.warning("[%s] no places.json: the places get numbers for names and belong to no municipality", NAME)
    frames, metas = [], []
    for code in PLACES:
        files = [read(p) for p in sorted((root / "files" / code).glob("*.csv"))]
        if not any(len(df) for df, _ in files):
            log.warning("[%s] no values for place %s", NAME, code)
            continue
        place = about.get("places", {}).get(code, {})
        df, longest = joined(files, spans(place))
        metas.append(described(code, place, about.get("municipality"), longest))
        frames.append(df.assign(series_id=metas[-1].series_id))
    if not frames:
        raise RuntimeError("there are no files to read")
    write_series_meta(NAME, metas)
    save_frame(
        pd.concat(frames, ignore_index=True)[["series_id", "timestamp", "value", "quality_flag"]], NAME, "levels"
    )
    return []
