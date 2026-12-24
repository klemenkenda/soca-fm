"""What a reader has to know before using the values of a source or a set: the sentences that stand on our pages.

They are written in one place, the texts of the web application (``sourceNote`` in its two languages), and so is which
series they are about (``web/src/sourceNotes.json``). Read here when needed, so that a new text needs no copy.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
WEB = Path(__file__).resolve().parents[3] / "web" / "src"


@functools.lru_cache(maxsize=8)
def _read(path: Path, changed: int) -> dict[str, Any]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _file(*parts: str) -> dict[str, Any]:
    """A file of the web application; an answer without its notes is better than none."""
    path = WEB.joinpath(*parts)
    try:
        return _read(path, path.stat().st_mtime_ns)
    except (OSError, ValueError):
        log.warning("no notes of sources: %s cannot be read", path.name)
        return {}


def text(code: str, lang: str) -> str | None:
    said = _file("i18n", "locales", f"{lang}.json").get("sourceNote", {}).get(code)
    return str(said) if said else None


def code_of(source: str, key: str | None = None, first: dt.datetime | None = None) -> str | None:
    """Which note is about values of this source, or of the series with this ``key``, from ``first`` on; None: none."""
    rules = _file("sourceNotes.json")
    before = rules.get("before", {}).get(source)
    if before and first and first >= dt.datetime.fromisoformat(before):
        return None
    if key and any(key.startswith(start) and key.endswith(end) for start, end in rules.get("without", [])):
        return None  # not about this one: the count of the dark itself lacks nothing
    code = next((c for start, c in rules.get("sets", []) if key and key.startswith(start)), source)
    return code if text(code, "en") else None
