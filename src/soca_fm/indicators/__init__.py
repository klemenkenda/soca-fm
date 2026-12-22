"""Indicators (plan 16, part B): numbers with a name, a written definition, a formula, a unit and an owner.

``indicators.csv`` is the list; what is on a dashboard and is more than a measurement has a line there. ``kind``:

    query    worked out when it is asked for (``store.queries.indicators``), as the caller may see it: ``GET /indicators/{code}``
    series   a series that somebody else computes; ``series`` is a pattern over the key
    widget   what a widget of a dashboard counts by itself

``scope`` ``ops``: for operators only.

    python -m soca_fm.indicators             the list
    python -m soca_fm.indicators river_state what it is now
"""

from __future__ import annotations

import csv
import functools
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).with_name("indicators.csv")
KINDS = ("query", "series", "widget")


@dataclass(frozen=True)
class Indicator:
    code: str
    kind: str
    series: str
    scope: str
    unit: str
    update: str
    owner: str
    title_en: str
    title_sl: str
    definition_en: str
    definition_sl: str
    formula: str
    basis_url: str

    def said(self, lang: str) -> dict[str, str | None]:
        """What the API says about it, in one language."""
        return {
            "code": self.code,
            "kind": self.kind,
            "title": self.title_sl if lang == "sl" else self.title_en,
            "definition": self.definition_sl if lang == "sl" else self.definition_en,
            "formula": self.formula,
            "unit": self.unit or None,
            "update": self.update,
            "owner": self.owner,
            "basis_url": self.basis_url or None,
            "series": self.series or None,
            "scope": self.scope or None,
        }


@functools.cache
def load() -> dict[str, Indicator]:
    with FILE.open(encoding="utf-8", newline="") as f:
        return {r["code"]: Indicator(**r) for r in csv.DictReader(f)}
