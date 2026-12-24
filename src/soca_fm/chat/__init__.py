"""The helper on our pages (D-205): finds things on the site, reads data, computes a little, and shows the result.

    compute    the fixed analyses: plain functions, no model
    words      the text of an answer: our numbers in the place holders, and no other number
    tools      what the model may choose, with the rights of the person who asks

    talk       the rules, the request and its answer
    store      conversations, what is left of the money, and what the page reads
    worker     ``python -m soca_fm.chat worker``: one question after another; the only place that calls

The model chooses and writes, our server computes. It works with all that the person who asks may
see, but the values of what is not public are put into its words here (D-209). It only reads.
"""

from __future__ import annotations

import dataclasses
import re

from soca_fm.assist import Setup
from soca_fm.assist import setup as assist_setup
from soca_fm.config import value

A_DAY = 20  # questions of one person
PROVIDER = "OpenRouter"


def setup() -> Setup:
    """The settings now: a switch of its own, the key and the limits of the assistant for problems (D-203)."""
    now = assist_setup()
    return dataclasses.replace(now, on=value("SOCA_FM_CHAT_ON") == "1", model=value("SOCA_FM_CHAT_MODEL") or now.model)


def model_name(model: str) -> str:
    """The name of a model as people write it, from the setting: ``mistralai/mistral-5-flash`` is Mistral 5 Flash."""
    words = re.split(r"[-_ ]+", model.split("/")[-1].split(":")[0])
    return " ".join(w[:1].upper() + w[1:] for w in words if w)
