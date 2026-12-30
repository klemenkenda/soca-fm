"""Which companies distribute electricity in a municipality, and whose power cuts we have.

The table is counted from a public register by ``scripts/distributors.py``. Two companies in a municipality each supply a
part of it; how large a part the table does not say.
"""

from __future__ import annotations

import csv
from functools import cache
from importlib import resources

# company -> the source with its power cuts; of the others there is none
CUTS = {
    "Elektro Gorenjska": "power_cuts",
    "Elektro Maribor": "power_cuts",
    "Elektro Primorska": "power_cuts",
    "Elektro Celje": "celje_cuts",
}


@cache
def companies() -> dict[int, tuple[str, ...]]:
    """{code of the municipality in the register of spatial units: its companies}."""
    text = resources.files("soca_fm.infra").joinpath("distributors.csv").read_text(encoding="utf-8")
    return {int(r["code"]): tuple(r["companies"].split(";")) for r in csv.DictReader(text.splitlines())}
