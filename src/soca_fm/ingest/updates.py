"""Copies of a provider's tables kept up to date: only what the provider updated since our copy is fetched.

For providers that publish one list with the time of the last update of every table (SURS, Eurostat; D-162).
The connector reads the list and fetches a table; which are due, what is remembered and what fails is here.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from .common import out_path, source_dir
from .contract import Options

SHRUNK = 0.9  # a new table with fewer rows than this share of ours does not replace it by itself
log = logging.getLogger(__name__)


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(state), "utf-8")
    tmp.replace(path)


def fetched_before(source: str, table: str, moment: pd.Timestamp) -> bool:
    """Whether our copy is older than this, by the time of its file; also if there is none."""
    path = out_path(source, table)
    return not path.exists() or moment.timestamp() > path.stat().st_mtime


def check_whole(source: str, table: str, df: pd.DataFrame) -> None:
    """The file is replaced by what came: not by an empty table or one that lost much of what we have."""
    path = out_path(source, table)
    had = len(pd.read_parquet(path, columns=["value"])) if path.exists() else 0
    if df.empty or len(df) < SHRUNK * had:
        raise RuntimeError(f"{len(df)} values in place of {had}; ours is kept (--force replaces it)")


def refresh(
    source: str,
    tables: list[str],
    opts: Options,
    *,
    listed: Callable[[], dict[str, str | None]],
    older: Callable[[str, str], bool],
    fetch: Callable[[str], list[str]],
    final: Callable[[str], bool] = lambda updated: True,
) -> list[str]:
    """Fetch the tables whose time of update in the provider's list is not that of our copy.

    ``older(table, updated)`` judges a copy fetched before the job began; ``final(updated)`` says whether what
    is fetched now has everything of that update, else the table is due again the next time.

    A table that failed, is gone from the list or came back much smaller fails the run, after the others were
    fetched. The scheduler would then try again every hour: until the next day the answer is the same error,
    without a request."""
    path = source_dir(source) / "_asked" / "updated.json"
    try:
        state = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        state = {}
    have = state.setdefault("updated", {})
    today = opts.today.isoformat()
    if opts.dry_run:
        return []
    if state.get("error") and state.get("day") == today and not opts.force:
        raise RuntimeError(state["error"])
    there = listed()
    if not there:
        raise RuntimeError(f"[{source}] the list of tables is empty")
    written: list[str] = []
    wrong = []
    for table in tables:
        updated = there.get(table)
        if not updated:
            wrong.append(f"{table}: {'without a time of update' if table in there else 'not'} in the list of tables")
            continue
        if not opts.force and (have[table] == updated if table in have else not older(table, updated)):
            have[table] = updated
            continue
        try:
            written += fetch(table)
            if final(updated):
                have[table] = updated
        except Exception as e:  # one table must not stop the others; the run fails at the end
            log.error("[%s] %s: %s", source, table, e)
            wrong.append(f"{table}: {e}")
    state["day"], state["error"] = today, f"[{source}] " + "; ".join(wrong) if wrong else None
    _save_state(path, state)
    log.info("[%s] %d of %d tables updated since our copy", source, len(written), len(tables))
    if wrong:
        raise RuntimeError(state["error"])
    return written
