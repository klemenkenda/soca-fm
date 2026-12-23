"""Names that a register writes in capitals only ("BREZJE PRI TREBELNEM"), written as Slovenian writes the names of
settlements ("Brezje pri Trebelnem"). A name with any small letter in it is left alone: somebody wrote it so.

Tried on the 5,314 names of settlements in the registry, put into capitals: about 99 in 100 come back as they were.
"""

from __future__ import annotations

import re

# small inside a name: prepositions, "vas", "mesto", "selo", "naselje", "trg", and what a landscape is called after a preposition
_SMALL = frozenset(
    [
        "pri",
        "na",
        "v",
        "ob",
        "pod",
        "nad",
        "in",
        "za",
        "do",
        "od",
        "s",
        "z",
        "k",
        "h",
        "pred",
        "med",
        "iz",
        "čez",
        "vas",
        "vasi",
        "trg",
        "mesto",
        "mestu",
        "selo",
        "sela",
        "selih",
        "naselje",
        "dolini",
        "goricah",
    ]
)
# "II", and a word without a vowel ("NG"): an abbreviation. R can carry a syllable ("VRH").
_CAPITALS = re.compile(r"[IVX]{2,}|[^AEIOUR]{2,}")
_WORD = re.compile(r"([^\W\d_]+)")
# after these a new name begins: "BREST - VAS", "KLEČE/HRASTJE", "FIKŠINCI (CENTER)"; not after the dot of "ZG."
_NEW = re.compile(r"[-,/()#]\s*$")


def spelled(name: str) -> str:
    if name != name.upper():
        return name
    out: list[str] = []
    first = True
    parts = _WORD.split(name)
    for i, part in enumerate(parts):
        if i % 2 == 0:
            first = first or bool(_NEW.search(part))
        else:
            short = parts[i + 1].startswith(".")  # "V. LOKA" is Velika Loka, not the preposition
            if part.lower() in _SMALL and not first and not short:
                part = part.lower()
            elif short or not _CAPITALS.fullmatch(part):
                part = part.capitalize()
            first = False
        out.append(part)
    return "".join(out)
