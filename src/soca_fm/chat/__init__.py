"""The helper on our pages (D-205): finds things on the site, reads data, computes a little, and shows the result.

    compute    the fixed analyses: plain functions, no model
    words      the text of an answer: our numbers in the place holders, and no other number
    tools      what the model may choose, with the rights of the person who asks

    talk       the rules, the request and its answer
    store      conversations, what is left of the money, and what the page reads
    worker     ``python -m soca_fm.chat worker``: one question after another; the only place that calls

The model chooses and writes, our server computes. It never sees a value of a source that is not public, and it only reads.
"""

from __future__ import annotations

import dataclasses

from soca_fm.assist import Setup
from soca_fm.assist import setup as assist_setup
from soca_fm.config import value

A_DAY = 20  # questions of one person


def setup() -> Setup:
    """The settings now: a switch of its own, the key and the limits of the assistant for problems (D-203)."""
    now = assist_setup()
    return dataclasses.replace(now, on=value("SOCA_FM_CHAT_ON") == "1", model=value("SOCA_FM_CHAT_MODEL") or now.model)
