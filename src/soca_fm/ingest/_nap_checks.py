"""Readings of NAP's road weather stations that cannot be right are marked ``invalid``; none is dropped or changed.

Two rules, for the feeds of ``FEEDS``:

* **impossible**: an air temperature or a dew point outside ``RANGE``, which a sensor that is broken or not
  connected sends;
* **dead humidity**: a relative humidity of exactly 0 % at every reading for ``DEAD`` without a break. 0 % for
  some hours or days happens and stays valid: stations with good readings before and after have been at 0 for
  some days. The first other reading ends it, and is valid at once.

The poller marks what comes in, and knows from its state how long a station has been at 0. The time counts from
reading to reading; a silence longer than ``SILENCE``, of the station or of our poller, does not count and does
not end it. What was stored before is marked in the tables of the finished days; the loader takes a table that
changed by itself::

    python -m soca_fm.ingest._nap_checks --dry     how many values would be marked, per series
    python -m soca_fm.ingest._nap_checks           marks them; may be repeated

There a whole spell of 0 % is marked, from its first reading, also the week before the poller was sure. Do not run
it around midnight UTC, when the poller writes the table of the day.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from pathlib import Path

import pandas as pd

from .common import out_path, save_frame, source_dir

log = logging.getLogger("soca_fm.ingest")
NAME = "nap"
FEEDS = ("weather_dars", "weather_drsi1", "weather_drsi2")
RANGE = {"airTemperature": (-50.0, 50.0), "dewPointTemperature": (-60.0, 35.0)}  # degrees Celsius
HUMIDITY = "relativeHumidity"
DEAD = dt.timedelta(days=7)
SILENCE = dt.timedelta(days=1)
_BACK = DEAD + dt.timedelta(days=3)  # how far a poller without a state of its own looks back


def _variable(df: pd.DataFrame) -> pd.Series:
    return df["series_id"].str.rsplit(":", n=1).str[-1]


def impossible(df: pd.DataFrame) -> pd.Series:
    """Which rows hold a temperature outside of its range."""
    variable, bad = _variable(df), pd.Series(False, index=df.index)
    for name, (lo, hi) in RANGE.items():
        bad |= variable.eq(name) & ((df["value"] < lo) | (df["value"] > hi))
    return bad


def _spells(df: pd.DataFrame) -> pd.DataFrame:
    """The humidity readings of many polls in order, with ``run`` (the number of the spell of equal kind, 0 or
    not) and ``time`` (how long the spell had lasted at the reading)."""
    h = df[_variable(df).eq(HUMIDITY) & df["value"].notna()].sort_values(["series_id", "timestamp"], kind="stable")
    h = h.assign(zero=h["value"].eq(0))
    by = h.groupby("series_id")
    h["run"] = (h["series_id"].ne(h["series_id"].shift()) | h["zero"].ne(h["zero"].shift())).cumsum()
    step = by["timestamp"].diff()
    step = step.where((step <= SILENCE) & ~h["run"].ne(h["run"].shift()), pd.Timedelta(0))
    h["time"] = step.dt.total_seconds().groupby(h["run"]).cumsum()
    return h


def dead_humidity(df: pd.DataFrame) -> pd.Series:
    """Which rows of a history belong to a spell of 0 % that lasted ``DEAD``."""
    h = _spells(df)
    long = h["zero"] & h.groupby("run")["time"].transform("max").ge(DEAD.total_seconds())
    return long.reindex(df.index, fill_value=False)


def at_zero(df: pd.DataFrame) -> dict[str, list]:
    """The state after a history: {series at 0 %: [time of the last reading, seconds it has been so]}."""
    last = _spells(df).groupby("series_id").tail(1)
    last = last[last["zero"]]
    return {s: [t.isoformat(), x] for s, t, x in zip(last["series_id"], last["timestamp"], last["time"], strict=True)}


def _tables(feed: str) -> list[Path]:
    """The tables of the finished days, oldest first."""
    return sorted(source_dir(NAME).glob(f"{feed}_[0-9]*.parquet"))


def history(feed: str, now: pd.Timestamp) -> dict[str, list]:
    """``at_zero`` from what is stored, for a poller that has no state yet."""
    names = {out_path(NAME, f"{feed}_{now - dt.timedelta(days=k):%Y%m%d}") for k in range(_BACK.days + 1)}
    paths = [p for p in _tables(feed) if p in names]
    paths += sorted((source_dir(NAME) / "_polls").glob(f"*/{feed}_*.parquet"))
    frames = []
    for p in paths:
        try:
            frames.append(pd.read_parquet(p, columns=["series_id", "timestamp", "value"]))
        except Exception as e:  # one table that cannot be read must not cost the poll
            log.warning("[%s] %s not read for the check of humidity: %s", NAME, p.name, type(e).__name__)
    if not frames:
        return {}
    df = pd.concat(frames, ignore_index=True).drop_duplicates(["series_id", "timestamp"], keep="last")
    return at_zero(df)


def mark(df: pd.DataFrame, zeros: dict[str, list]) -> pd.DataFrame:
    """The frame of a poll with ``quality_flag``. ``zeros`` is the state (``at_zero``) and is brought up to date."""
    if df.empty:
        return df
    bad = impossible(df)
    h = df[_variable(df).eq(HUMIDITY) & df["value"].notna()].sort_values("timestamp", kind="stable")
    for i, key, t, value in zip(h.index, h["series_id"], h["timestamp"], h["value"], strict=True):
        if value != 0:
            zeros.pop(key, None)
            continue
        before, lasted = zeros.get(key, (None, 0.0))
        last = pd.Timestamp(before) if before else t
        if pd.Timedelta(0) < t - last <= SILENCE:
            lasted += (t - last).total_seconds()
        zeros[key] = [max(t, last).isoformat(), lasted]
        bad[i] = lasted >= DEAD.total_seconds()
    return df.assign(quality_flag=pd.Series(None, index=df.index, dtype=object).mask(bad, "invalid"))


def mark_stored(dry: bool = False) -> dict[str, int]:
    """Mark the tables of the finished days. Returns {series: values newly marked}."""
    found: dict[str, int] = {}
    for feed in FEEDS:
        tables = {p: pd.read_parquet(p) for p in _tables(feed)}
        if not tables:
            continue
        df = pd.concat(tables, names=["path", "row"])
        df = df.reset_index(level="path").reset_index(drop=True)
        had = df["quality_flag"].eq("invalid") if "quality_flag" in df else pd.Series(False, index=df.index)
        new = (impossible(df) | dead_humidity(df)) & ~had
        for key, n in df.loc[new, "series_id"].value_counts().items():
            found[str(key)] = int(n)
        if dry:
            continue
        for path, rows in df[new].groupby("path"):
            table = tables[Path(str(path))]
            flags = table["quality_flag"] if "quality_flag" in table else pd.Series(None, index=table.index)
            wrong = pd.MultiIndex.from_frame(table[["series_id", "timestamp"]]).isin(
                pd.MultiIndex.from_frame(rows[["series_id", "timestamp"]])
            )
            save_frame(table.assign(quality_flag=flags.astype(object).mask(wrong, "invalid")), NAME, Path(str(path)).stem)
    return dict(sorted(found.items()))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.ingest._nap_checks", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("--dry", action="store_true", help="only say what would be marked")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    found = mark_stored(a.dry)
    print(json.dumps({"written": not a.dry, "values": sum(found.values()), "series": found}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
