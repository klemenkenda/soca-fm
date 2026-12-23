"""Names of road sections as people write them.

The cadastre writes them in capitals and shortens them each in its own way: ``KR.GORA-ERIKA`` is
Kranjska Gora, a dash, Erika. ``section_names.csv`` holds the shortened names of all state roads and the few that the
rule gets wrong; the rest is a rule: a capital for every word but the small ones. What is shortened and not
in the table stays as it is.
"""

from __future__ import annotations

import csv
import re
from functools import cache
from importlib import resources

# prepositions, and the common nouns that settlements and streets are written with
SMALL = frozenset(
    [
        "na",
        "pri",
        "ob",
        "v",
        "pod",
        "nad",
        "za",
        "po",
        "do",
        "in",
        "k",
        "s",
        "z",
        "mesto",
        "trg",
        "vas",
        "selo",
        "cesta",
        "ulica",
        "obvoznica",
        "obvoznici",
        "koča",
    ]
)
DASH = "\u2013"
_WORD = re.compile(r"[^\W\d_]+")


@cache
def _table() -> tuple[re.Pattern[str], dict[str, str]]:
    text = resources.files(__package__).joinpath("section_names.csv").read_text(encoding="utf-8")
    names = {r["cadastre"].replace(" ", ""): r["name"] for r in csv.DictReader(text.splitlines())}
    rows = sorted((r["cadastre"] for r in csv.DictReader(text.splitlines())), key=lambda x: (-len(x), x))
    forms = "|".join(re.escape(x).replace(r"\.\ ", r"\. ?") for x in rows)
    return re.compile(rf"(?<!\w)(?:{forms})(?!\w)"), names


def readable(name: str) -> str:
    """The name in normal letters. One that is not all in capitals is somebody's own spelling and stays."""
    if name != name.upper():
        return name
    pattern, names = _table()
    out, at = [], 0

    def plain(text: str, first: bool) -> str:
        text = re.sub(r"\bC\.", "CESTA ", text)
        text = re.sub(r"\s*-\s*", DASH, re.sub(r"(?<=\w)\(", " (", text))
        begin = 0 if first else -1

        def one(m: re.Match[str]) -> str:
            before = text[: m.start()].rstrip(" ")
            start = m.start() == begin or before.endswith((DASH, "(", ","))
            word = m[0].lower()
            return word if word in SMALL and not start else word.capitalize()

        return _WORD.sub(one, text)

    for m in pattern.finditer(name):
        out += [plain(name[at : m.start()], at == 0), names[m[0].replace(" ", "")]]
        at = m.end()
    out.append(plain(name[at:], at == 0))
    text = re.sub(r"(?<=\w)\(", " (", re.sub(r" {2,}", " ", "".join(out)))
    text = re.sub(rf" (?=[){DASH}])", "", text).strip()
    return text[:1].upper() + text[1:]
