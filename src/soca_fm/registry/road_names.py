"""What the import calls a road section, said in Slovenian: "Local road near Celje" is "Lokalna cesta, Celje".

``sections.road`` and ``sections.place`` make these descriptions, in English, for sections that have only a number.
The place stays in the nominative. A name that somebody gave is no such description and comes back as it is.
Countries have English names in the registry: "Slovenia" is "Slovenija".
The pages say them by the same rule: ``web/src/placeName.ts``.
"""

import re

from .series_names import COUNTRIES

_MADE = re.compile(
    r"(?:(?P<plain>Local road|Slip road|Motorway)|(?P<kind>Main road|Regional road|Slip road of) (?P<code>[A-Z][A-Z0-9-]*)"
    r"|(?P<sign>[AH]\d+))(?: near (?P<place>.+))?"
)
_WORDS = {
    "Local road": "Lokalna cesta",
    "Slip road": "Priključek",
    "Motorway": "Avtocesta",
    "Main road": "Glavna cesta",
    "Regional road": "Regionalna cesta",
    "Slip road of": "Priključek na",
}


def slovenian(name: str) -> str:
    m = _MADE.fullmatch(name)
    if m is None:
        return COUNTRIES.get(name, name)
    road = m["sign"] or _WORDS[m["plain"] or m["kind"]] + (f" {m['code']}" if m["code"] else "")
    return f"{road}, {m['place']}" if m["place"] else road
