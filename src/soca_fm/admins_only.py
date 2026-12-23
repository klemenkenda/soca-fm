"""Sources that only admins see (D-202), and what keeps their names and numbers from everybody else.

The class ``internal`` alone does not do it: a grant can open an internal source. For a source named here
no grant is given, one that is there already opens nothing, no token shows it (what a token reads goes to
programs and language models elsewhere), no total counts it, and operators do not find it on their pages.
"""

from __future__ import annotations

import re
from typing import Any

NAMES: frozenset[str] = frozenset({"celje_cuts"})

_SAYS_WHO = ("key", "job", "source", "command", "name", "subject", "path")


def named(text: object) -> bool:
    """Whether a text names such a source, also inside a longer word (the job "dl_celje_cuts")."""
    return isinstance(text, str) and any(re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", text.lower()) for n in NAMES)


def said(name: str) -> str:
    """A name for a log that operators read."""
    return "a source for admins only" if named(name) else name


def without(found: Any) -> Any:
    """A record of the scheduler (lists and dictionaries) without the entries of such a source."""
    if isinstance(found, dict):
        return {k: without(v) for k, v in found.items() if not named(k) and not _about(v)}
    if isinstance(found, list):
        return [without(v) for v in found if not named(v) and not _about(v)]
    return found


def _about(entry: Any) -> bool:
    return isinstance(entry, dict) and any(named(entry.get(k)) for k in _SAYS_WHO)
