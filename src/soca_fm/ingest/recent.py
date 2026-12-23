"""The new days of an archive that is on disk: asked for alone, added to its file, and missed when they stay away.

For the jobs that keep an open part (the running year, the running month) up to date (D-188)::

    def fetch_one(c):
        have = recent.held(NAME, c, opts)
        since = recent.since(c, have, back=10)     # the first day to ask for
        return recent.joined(have, <the days from since on>, since)

    def run(product, opts):
        return recent.watched(NAME, "gee_recent", opts, work, quiet={"s1": 28, ...}, again=7)

A corrected value replaces ours, and one that the provider no longer gives is taken back, both within the days
asked for. What is corrected further back comes when the part closes and is fetched whole once more.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

import pandas as pd

from .chunks import SKIPPED, Chunk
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
    work failed, and until the job would be due anyway (``again`` days) if a provider is silent."""
    if opts.dry_run:
        return work()
    state = read_state(source, job)
    today = opts.today.isoformat()
    if state.get("error") and today < state.get("until", "") and not opts.force:
        raise RuntimeError(state["error"])

    def fail(why: str, days: int) -> str:
        state.update(error=f"[{source}] {why}", until=(opts.today + dt.timedelta(days=days)).isoformat())
        save_state(source, job, state)
        return state["error"]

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
    state.update(error=None, until=None)
    save_state(source, job, state)
    return written
