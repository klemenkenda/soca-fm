"""What we learned from faults before: ``lessons.json``, picked by hand from docs/DECISIONS.md and docs/CHANGELOG.md.

Public like those: no values, people, machines, paths or addresses. A note of an operator that is worth keeping for good
is written there. A lesson reaches the model only when it fits the problem (``cases.similar``).
"""

from __future__ import annotations

import datetime as dt
import json
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FILE = Path(__file__).with_name("lessons.json")
WORDS = 100  # of all texts of a lesson together


class Lesson(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z0-9-]{3,60}$")  # never changed: it is how the store knows the lesson
    day: dt.date
    kind: str = Field(pattern=r"^[a-z_]{3,40}$")  # a key of bundle.KINDS, "run", a code of a rule, or a word of its own
    job: str | None  # a job of jobs/services.py, if only this one
    source: str | None  # a name in registry/sources.py ACCESS; None: our own system, or any source
    title: str = Field(min_length=5, max_length=120)  # how it showed
    signs: str  # words of the error text, as a program writes them: they are searched for
    cause: str
    cause_known: Literal["shown", "likely", "not known"]
    recognised_by: str
    helped: str  # empty: nothing was done
    passes_by_itself: Literal["yes", "no", "sometimes", "unknown"]
    written_in: str | None = Field(pattern=r"^(D-\d+|#\d+)$")

    @property
    def ended(self) -> str:
        return {"yes": "by_itself", "no": "by_hand"}.get(self.passes_by_itself, "unknown")

    @property
    def really(self) -> str:
        """The lesson in one text, as it leaves."""
        cause = {
            "shown": self.cause,
            "likely": f"Likely, not shown: {self.cause}",
            "not known": f"The cause is not known. {self.cause}",
        }
        parts = [cause[self.cause_known].strip()]
        parts += [f"Recognised by: {self.recognised_by}"] if self.recognised_by else []
        parts += [f"What helped: {self.helped}"] if self.helped else []
        parts += ["It passes by itself only sometimes."] if self.passes_by_itself == "sometimes" else []
        return " ".join(parts)


@cache
def lessons() -> tuple[Lesson, ...]:
    return tuple(Lesson.model_validate(x) for x in json.loads(FILE.read_text(encoding="utf-8")))
