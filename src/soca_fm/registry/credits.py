"""Who to credit, in full: the wording of a connector with its gaps filled in from the files we hold.

A licence may ask for the date of the data or for the years. A connector then writes its ``PROVENANCE["attribution"]``
as a template, and every sync of the registry fills it in, so that it stays right after a new download:

    <date>          the day in the names of the newest files, ``files/<layer>_<yyyymmdd>.*``
    <date:a,b>      the same, of the layers whose names begin so
    <fetched>       the day the newest file was fetched, for files without a day in their name
    <years:a,b>     the years of the tables whose names begin so
    <tables>        the names of the tables
    [, <date>]      left out as a whole when what is asked for in it is not known

A day is written 2026-12-14, which reads the same in every language; several as the first and the last.

``PROVENANCE["credit"]`` may hold a shorter wording for beside the data, where the full one names what is not shown
there. The full text is on the page Data and licences, and with what needs all of it.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

_GAP = re.compile(r"<(\w+)(?::([\w,]+))?>")
_PART = re.compile(r"\[([^\[\]]*)\]")
_DAY = re.compile(r"^(.+)_(\d{8})\.")
_YEAR = re.compile(r"_((?:19|20)\d\d)(?:\d{4})?(?=_|$)")


def _span(values: list[str]) -> str | None:
    """One value, or the first and the last."""
    if not values:
        return None
    first, last = min(values), max(values)
    return first if first == last else f"{first} \u2013 {last}"


def _known(folder: Path, what: str, starts: tuple[str, ...]) -> str | None:
    """What stands in place of a gap; None when the files do not tell."""
    if what == "date":
        newest: dict[str, str] = {}
        for f in (folder / "files").glob("*"):
            if f.suffix != ".part" and (m := _DAY.match(f.name)) and m[1].startswith(starts):
                newest[m[1]] = max(newest.get(m[1], ""), m[2])
        return _span([f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in newest.values()])
    if what == "fetched":
        times = [
            f.stat().st_mtime
            for d in (folder, folder / "files")
            for f in d.glob("*")
            if f.suffix in (".parquet", ".gz")
        ]
        return dt.datetime.fromtimestamp(max(times), dt.UTC).date().isoformat() if times else None
    names = [f.stem for f in folder.glob("*.parquet") if f.name.startswith(starts)]
    if what == "years":
        return _span([y for n in names for y in _YEAR.findall(n)])
    if what == "tables":
        return ", ".join(sorted(names)) or None
    return None


def fill(text: str, folder: Path | None) -> str:
    """The wording with its gaps filled in from the files of ``folder`` (``raw/<source>``)."""

    def value(m: re.Match[str]) -> str | None:
        return _known(folder, m[1], tuple((m[2] or "").split(","))) if folder is not None else None

    def part(m: re.Match[str]) -> str:
        inner = m[1]
        for gap in _GAP.finditer(m[1]):
            found = value(gap)
            if found is None:
                return ""
            inner = inner.replace(gap[0], found)
        return inner

    return _PART.sub(part, text)


def filled(provenance: dict[str, Any], folder: Path | None) -> dict[str, Any]:
    """The provenance of a source with its wordings filled in."""
    return {k: fill(str(v), folder) if k in ("attribution", "credit") and v else v for k, v in provenance.items()}
