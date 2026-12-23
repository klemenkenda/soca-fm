"""The new days of an archive that is on disk: asked for alone, added to its file, and missed when they stay away.

For the jobs that keep an open part (the running year, the running month) up to date (D-188)::

    def fetch_one(c):
        have = recent.held(NAME, c, opts)
        since = recent.since(c, have, back=10)     # the first day to ask for
        return recent.joined(have, <the days from since on>, since)

    def run(product, opts):
        return recent.watched(NAME, "gee_recent", opts, work, quiet={"s1": 28, ...}, again=7)

A file with the whole history of a place is not written anew for a month of new days (the lake would read
decades again): they go to a file of their own for each year (``tails``).

A corrected value replaces ours, and one that the provider no longer gives is taken back, both within the days
asked for. What is corrected further back comes when the part closes and is fetched whole once more.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq

from .chunks import SKIPPED, Chunk, StopRun
from .common import out_path, source_dir
from .contract import Options

LOST = 0.1  # an answer without more than this share of the values we have of its days is not believed
FEW = 24  # but so many may always go
KEY = ["series_id", "timestamp"]
log = logging.getLogger(__name__)


def _read(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    return df.assign(timestamp=pd.to_datetime(df["timestamp"], utc=True))


def held(source: str, c: Chunk, opts: Options | None = None) -> pd.DataFrame | None:
    """What we have of a part: its file, or the newest of those it will replace. None with ``--force``."""
    if opts is not None and opts.force:
        return None
    own = out_path(source, c.name)
    if own.exists():
        return _read(own)
    old = [p for n in c.supersedes if not set("*?[") & set(n) and (p := out_path(source, n)).exists()]
    return _read(max(old, key=lambda p: p.stat().st_mtime)) if old else None


def since(c: Chunk, have: pd.DataFrame | None, back: int) -> dt.date:
    """The first day to ask for: ``back`` days before the newest value we have. A closed part is asked for whole."""
    assert c.start is not None
    if have is None or not c.open:
        return c.start
    newest = have.loc[have["value"].notna(), "timestamp"].max()
    return c.start if pd.isna(newest) else max(c.start, newest.date() - dt.timedelta(days=back))


def joined(have: pd.DataFrame | None, new: pd.DataFrame | None, first: dt.date | pd.Timestamp, careful: bool = True):
    """Ours before ``first``, then what came. What came lacks but we have is taken back: a row without a value and
    with a flag, since the store keeps what no file takes back. ``SKIPPED`` if nothing differs from ours.

    ``careful``: an answer that lacks too much of ours is an error and changes nothing."""
    if have is None:
        return new
    if new is None:
        new = have.head(0)
    new = new.assign(timestamp=pd.to_datetime(new["timestamp"], utc=True))
    start = pd.Timestamp(first)
    start = start.tz_localize("UTC") if start.tzinfo is None else start
    old, late = have[have["timestamp"] < start], have[have["timestamp"] >= start]
    gone = late[~pd.MultiIndex.from_frame(late[KEY]).isin(pd.MultiIndex.from_frame(new[KEY]))]
    lost, had = int(gone["value"].notna().sum()), int(late["value"].notna().sum())
    if careful and lost > max(FEW, LOST * had):
        raise RuntimeError(f"the answer lacks {lost} of our {had} values since {start:%Y-%m-%d}; ours are kept")
    if len(gone):
        gone = gone.assign(value=float("nan"), quality_flag="invalid")
    if lost:
        log.info("%d value(s) taken back by the provider", lost)
    parts = [p for p in (old, new, gone) if len(p)]
    out = pd.concat(parts, ignore_index=True) if parts else new
    return SKIPPED if _same(have, out) else out


def _same(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    if len(a) != len(b):
        return False
    a, b = (x.sort_values(KEY, ignore_index=True) for x in (a, b))
    if not (a["series_id"].astype(str).equals(b["series_id"].astype(str)) and (a["timestamp"] == b["timestamp"]).all()):
        return False
    va, vb = a["value"].astype(float), b["value"].astype(float)
    if not (((va - vb).abs() <= 1e-9 * va.abs().clip(lower=1)) | (va.isna() & vb.isna())).all():
        return False
    fa, fb = (
        x["quality_flag"].astype(object).where(x["quality_flag"].notna(), "") if "quality_flag" in x else pd.Series("", x.index)
        for x in (a, b)
    )
    return bool((fa == fb).all())


def newest(source: str, names: Iterable[str]) -> pd.Timestamp | None:
    """The time of the newest value in the files of these parts."""
    found = []
    for n in names:
        if (p := out_path(source, n)).exists():
            df = pd.read_parquet(p, columns=["timestamp", "value"])
            found.append(pd.to_datetime(df.loc[df["value"].notna(), "timestamp"], utc=True).max())
    return max((t for t in found if not pd.isna(t)), default=None)


NEW_YEAR = dt.timedelta(days=20)  # so long a year has no part of its own in ``tails``
MONTHLY = dt.timedelta(days=20)  # a part a monthly job has fetched is not asked again when the job is repeated


def history(source: str, c: Chunk) -> Path | None:
    """The newest file of a whole history: under its own name or an older one with its end date."""
    names = [c.name, *c.supersedes]
    found = [p for n in names for p in source_dir(source).glob(out_path(source, "x").name.replace("x", n, 1))]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def _end(path: Path) -> dt.date:
    """The last day in a file, from its index: such a file has millions of rows."""
    meta = pq.ParquetFile(path).metadata
    col = next(i for i in range(meta.num_columns) if meta.row_group(0).column(i).path_in_schema == "timestamp")
    return max(meta.row_group(i).column(col).statistics.max for i in range(meta.num_row_groups)).date()


def tails(
    source: str, histories: Iterable[Chunk], end: dt.date, settle: dt.timedelta
) -> tuple[list[Chunk], dict[str, dt.date]]:
    """The days after each whole history, a part for every year: ``<history>_new<year>``, and where each history
    ends. A year that is over is fetched whole once more, ``settle`` after its end, with its corrections. A year that
    has just begun waits for the next run: a request for every place for a few days is not worth it."""
    out, ends = [], {}
    for h in histories:
        path = history(source, h)
        if path is None:
            log.warning("[%s] %s: no history yet, the download queue brings it", source, h.name)
            continue
        last = _end(path)
        for y in range(last.year, end.year + 1):
            if last.year < y == end.year and end < dt.date(y, 1, 1) + NEW_YEAR:
                continue
            name = f"{h.name}_new{y}"
            ends[name] = last
            out.append(
                Chunk(name, dt.date(y, 1, 1), min(dt.date(y, 12, 31), end), y == end.year, h.item, settle=settle)
            )
    return out, ends


def first_day(c: Chunk, have: pd.DataFrame | None, ended: dt.date, back: int) -> dt.date:
    """``since`` for a part of ``tails``: the first time from before the end of the history."""
    if have is not None or not c.open:
        return since(c, have, back)
    assert c.start is not None
    return max(c.start, ended - dt.timedelta(days=back))


def counted(fetch_one: Callable[[Chunk], Any], failed: list[str]) -> Callable[[Chunk], Any]:
    """``fetch_one`` that notes what failed. A monthly job must not leave it for a month (``all_came``)."""

    def call(c: Chunk) -> Any:
        try:
            return fetch_one(c)
        except StopRun:  # a quota that is used up is no failure
            raise
        except Exception as e:
            failed.append(f"{c.name}: {e}")
            raise

    return call


def all_came(failed: list[str], written: list[str]) -> list[str]:
    """The run fails if a part did: the next day only what is missing is asked for."""
    if failed:
        raise RuntimeError(f"{len(failed)} part(s) failed, {len(written)} written; {failed[0][:200]}")
    return written


def used_up(source: str, why: str, today: dt.date | None = None) -> None:
    """The quota of the month is used up: nothing is asked of ``source`` before the 2nd of the next one."""
    d = today or dt.date.today()
    until = dt.date(d.year + d.month // 12, d.month % 12 + 1, 2)
    save_state(source, "quota", {"until": until.isoformat(), "why": why, "day": d.isoformat()})


def quota_wait(source: str, whose: str, today: dt.date | None = None) -> str | None:
    """Why nothing is asked now, None if it may be."""
    state = read_state(source, "quota")
    if (today or dt.date.today()).isoformat() < state.get("until", ""):
        return f"the quota of {whose} is used up, nothing is asked before {state['until']} ({state.get('why')})"
    return None


def read_state(source: str, name: str) -> dict:
    try:
        return json.loads((source_dir(source) / "_asked" / f"{name}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(source: str, name: str, state: Mapping) -> None:
    path = source_dir(source) / "_asked" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(state), "utf-8")
    tmp.replace(path)


def _clock() -> str:
    return dt.datetime.now().strftime("%H:%M")


def watched(
    source: str,
    job: str,
    opts: Options,
    work: Callable[[], list[str]],
    *,
    latest: Callable[[], Mapping[str, pd.Timestamp | None]],
    quiet: Mapping[str, int],
    again: int,
) -> list[str]:
    """Run ``work``, and fail if an item of ``quiet`` has had no newer value for so many days.

    ``latest()`` gives the time of the newest value of each item, after the work. The scheduler tries a failed
    job again within the hour. The answer is then the same error, without a request: until the next day if the
    work failed or was stopped, and until the job would be due anyway (``again`` days) if a provider is silent; on
    that day not before the hour at which this run began, which is the job's own and not the middle of the night."""
    if opts.dry_run:
        return work()
    state = read_state(source, job)
    today, began = opts.today.isoformat(), _clock()
    if state.get("error") and (today, began) < (state.get("until", ""), state.get("hour", "")) and not opts.force:
        raise RuntimeError(state["error"])

    def fail(why: str, days: int) -> str:
        until = (opts.today + dt.timedelta(days=days)).isoformat()
        state.update(error=f"[{source}] {why}", until=until, hour=began)
        save_state(source, job, state)
        return state["error"]

    fail("the last run was stopped before its end", 1)  # what holds if the scheduler ends this one at its time limit
    try:
        written = work()
    except Exception as e:
        fail(str(e).removeprefix(f"[{source}] "), 1)
        raise
    seen, now = state.setdefault("newest", {}), latest()
    silent = []
    for item, days in quiet.items():
        t = now.get(item)
        if item not in seen or (t is not None and t.isoformat() > (seen[item][0] or "")):
            seen[item] = [t.isoformat() if t is not None else None, today]
        last, day = seen[item]
        if (opts.today - dt.date.fromisoformat(day)).days > days:
            silent.append(f"{item} (newest {last[:10] if last else 'none'}, the same since {day})")
    if silent:
        raise RuntimeError(fail("no newer value for longer than usual: " + ", ".join(silent), again))
    state.update(error=None, until="", hour="")
    save_state(source, job, state)
    return written
