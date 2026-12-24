"""Sources in plain words, in both languages: ``plain.csv`` (D-174)."""

from __future__ import annotations

import csv
import functools
from pathlib import Path

WORDS = Path(__file__).with_name("plain.csv")


@functools.cache
def words() -> dict[str, dict[str, str]]:
    """{source: its name and what it brings, in both languages}."""
    with WORDS.open(encoding="utf-8", newline="") as f:
        return {r["source"]: r for r in csv.DictReader(f)}
