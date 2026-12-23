"""What kind of error a text names, and how many of each there were in a run (D-203).

A run of hundreds of parts used to end with "360 chunk(s) failed and nothing was written", which tells nobody why. The
same words now go on with the kinds: "... nothing was written: 340 x HTTPError 403, 20 x ReadTimeout. The first: ...".
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

OTHER = "other"
KINDS_SHOWN, SAMPLE = 4, 110
_COUNTED = re.compile(r"nothing was written: ((?:\d+ x [A-Za-z0-9_ ]{1,120}(?:, )?)+)")


def error_kind(text: str) -> str:
    """The kinds of error a text names and the HTTP status, nothing else of it: "HTTPError 502"."""
    kinds = re.findall(r"\b[A-Z][A-Za-z]{2,40}(?:Error|Exception|Timeout|Refused|Reset)\b", text)
    status = re.findall(r"(?i)(?:\bHTTP(?:/\d(?:\.\d)?)?|status(?: code)?|error)[\"' :=]*([45]\d\d)\b", text)
    status += re.findall(r"\b([45]\d\d) (?:Client|Server) Error", text)
    return " ".join([*dict.fromkeys(kinds), *dict.fromkeys(status)][:4])


def counted(errors: Sequence[BaseException]) -> str:
    """The end of the sentence "nothing was written": the kinds by number, and the first error of the commonest kind."""
    named = [(error_kind(f"{type(e).__name__}: {e}") or type(e).__name__, str(e)) for e in errors]
    kinds = Counter(k for k, _ in named).most_common()
    shown = [f"{n} x {k}" for k, n in kinds[:KINDS_SHOWN]]
    rest = sum(n for _, n in kinds[KINDS_SHOWN:])
    first = " ".join(next((text for k, text in named if k == kinds[0][0]), "").split())
    return ", ".join([*shown, *([f"{rest} x {OTHER}"] if rest else [])]) + (
        f". The first: {first[:SAMPLE]}" if first else ""
    )


def read(text: str) -> dict[str, int]:
    """The kinds and their numbers from such a text. Only words that ``error_kind`` knows: nothing else of it."""
    found = _COUNTED.search(text)
    out: Counter[str] = Counter()
    for n, kind in re.findall(r"(\d+) x ([A-Za-z0-9_ ]+)", found[1] if found else ""):
        out[error_kind(kind) or OTHER] += int(n)
    return dict(out)
