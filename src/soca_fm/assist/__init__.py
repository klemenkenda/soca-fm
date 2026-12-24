"""An assistant that assesses what went wrong (D-203): a language model at OpenRouter, asked by a click.

    bundle     what may leave: facts from a list of allowed fields, and texts that were cleaned
    model      the one request, only to providers that keep nothing, and its answer by schema
    cases      what went wrong before, and how it ended
    worker     ``python -m soca_fm.assist worker``: one request after another; the only place that calls
    replay     how often it would have been right about past cases, asked by the worker one at a time

It reads and advises. It closes, silences and restarts nothing, and nothing waits for its word.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from soca_fm.config import value

DAY_USD, MONTH_USD = 0.5, 5.0
MAIL_SHARE = (
    0.5  # of a limit: mails that go out by themselves may not use up what is left for clicks; the replay even less
)
REPLAY_SHARE = 0.2
CHAT_SHARE = 0.4  # the helper on the pages (D-205)
MODEL_NAME = r"[a-z0-9._-]+/[a-z0-9._-]+"  # no ":online" and the like: they send the text elsewhere too


@dataclass(frozen=True)
class Setup:
    on: bool
    has_key: bool
    model: str
    day_usd: float
    month_usd: float
    replay: bool = True

    @property
    def why_not(self) -> str | None:
        """Why nothing can be asked at all: off, no_key; None: it can."""
        return "off" if not self.on or not re.fullmatch(MODEL_NAME, self.model) else None if self.has_key else "no_key"


def _usd(name: str, default: float) -> float:
    try:
        x = float(value(name) or default)
    except ValueError:
        return 0.0  # a limit that cannot be read is no licence to spend
    return x if 0 <= x < 1e6 else 0.0


def setup() -> Setup:
    """The settings now. The key itself is not in it: only ``worker`` takes it, for the request."""
    return Setup(
        on=value("SOCA_FM_ASSIST_ON") == "1",
        has_key=bool(value("SOCA_FM_OPENROUTER_KEY")),
        model=value("SOCA_FM_ASSIST_MODEL"),
        day_usd=_usd("SOCA_FM_ASSIST_DAY_USD", DAY_USD),
        month_usd=_usd("SOCA_FM_ASSIST_MONTH_USD", MONTH_USD),
        replay=value("SOCA_FM_ASSIST_REPLAY") != "0",
    )
