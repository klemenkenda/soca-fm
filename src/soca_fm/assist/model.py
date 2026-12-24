"""The one request to OpenRouter (D-203), and its answer by schema.

Only providers that keep nothing (``zdr``) and do not collect (``data_collection: deny``) and that know every parameter
we send are asked; where there is none OpenRouter refuses, and so nothing is sent on. ``zdr`` alone lets providers in that
keep prompts to look for abuse: that is shut out in the account, by "ZDR only" (DEPLOYMENT.md §3.17).
Read 23 December 2026: openrouter.ai/docs/guides/routing/provider-selection, .../features/zdr, .../structured-outputs.
"""

from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from soca_fm.config import value

from . import Setup, bundle

URL = "https://openrouter.ai/api/v1/chat/completions"
KEY_URL = "https://openrouter.ai/api/v1/key"
TIMEOUT_S = 60
TOKENS_OUT = 4000  # with what a model thinks before it answers
PRICE_MAX = {"prompt": 3, "completion": 15}  # USD for a million tokens: a dearer provider is not taken
ANSWER_MAX = 400_000  # bytes
WORDS = 600  # characters of a field that we keep


class Failed(Exception):
    """No assessment. ``code`` is for the page; ``cost`` in USD, None: not told, so the highest it can have been.
    ``reason``: for our log, the HTTP status, the kind of fault or what was wrong with an answer; never a word of it."""

    def __init__(self, code: str, cost: float | None = 0.0, reason: str | None = None) -> None:
        super().__init__(code)
        self.code, self.cost, self.reason = code, cost, reason

    @property
    def told(self) -> str:
        """For our log."""
        return f"{self.code} ({self.reason})" if self.reason else self.code


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    what_en: str = Field(min_length=1)
    what_sl: str = Field(min_length=1)
    cause_en: str | None
    cause_sl: str | None
    sure: Literal["low", "medium", "high", "unknown"]
    urgency: Literal["nothing", "watch", "today", "now"]
    passes: Literal["yes", "no", "unknown"]
    next_en: str = Field(min_length=1)
    next_sl: str = Field(min_length=1)
    command: str | None
    cases: list[int]


@dataclass(frozen=True)
class Reply:
    answer: Answer
    model: str
    tokens_in: int
    tokens_out: int
    cost: float


def schema(commands: list[str]) -> dict[str, Any]:
    text, maybe = {"type": "string"}, {"type": ["string", "null"]}
    fields: dict[str, Any] = {
        "what_en": text, "what_sl": text, "cause_en": maybe, "cause_sl": maybe,
        "sure": {"type": "string", "enum": ["low", "medium", "high", "unknown"]},
        "urgency": {"type": "string", "enum": ["nothing", "watch", "today", "now"]},
        "passes": {"type": "string", "enum": ["yes", "no", "unknown"]},
        "next_en": text, "next_sl": text,
        "command": {"anyOf": [{"type": "string", "enum": commands}, {"type": "null"}]},
        "cases": {"type": "array", "items": {"type": "integer"}},
    }  # fmt: skip
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def highest_cost(text: str) -> float:
    """The most a request with this text can cost, USD: a token is at least two bytes here."""
    return (len(text.encode()) / 2 * PRICE_MAX["prompt"] + TOKENS_OUT * PRICE_MAX["completion"]) / 1e6


def body(model: str, rules: str, facts: str, commands: list[str]) -> dict[str, Any]:
    return {
        "model": model,
        "messages": [{"role": "system", "content": rules}, {"role": "user", "content": facts}],
        "max_tokens": TOKENS_OUT,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "assessment", "strict": True, "schema": schema(commands)},
        },
        "provider": {"zdr": True, "data_collection": "deny", "require_parameters": True, "max_price": PRICE_MAX},
    }


_STATUS = {401: "refused", 402: "refused", 403: "refused", 404: "no_provider", 408: "timeout", 503: "no_provider", 504: "timeout"}  # fmt: skip


def ask(
    key: str, model: str, rules: str, facts: str, commands: list[str], transport: httpx.BaseTransport | None = None
) -> Reply:
    """The assessment, or ``Failed``. The key and the texts are in no message of an error."""
    got, cost = post(key, body(model, rules, facts, commands), transport)
    try:
        answer = Answer.model_validate_json(got["choices"][0]["message"]["content"])
        return Reply(answer, *used(got, model), highest_cost(rules + facts) if cost is None else cost)
    except ValidationError as e:
        wrong = sorted(
            {
                f"{x['loc'][0] if x['loc'] and x['loc'][0] in Answer.model_fields else 'answer'}: {x['type']}"
                for x in e.errors()
            }
        )
        raise Failed("bad_answer", cost, "; ".join(wrong)[:200]) from None
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Failed("bad_answer", None) from None


def used(got: dict[str, Any], model: str) -> tuple[str, int, int]:
    """(the model that answered, tokens in, tokens out)"""
    usage = got.get("usage") or {}
    tokens = (int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
    return (str(got.get("model") or model)[:100], *tokens)


def post(
    key: str, payload: dict[str, Any], transport: httpx.BaseTransport | None, seconds: float = TIMEOUT_S
) -> tuple[dict[str, Any], float | None]:
    """One request: the answer with its first choice complete, and what it cost (None: not told). Else ``Failed``."""
    if not re.fullmatch(r"[\x21-\x7e]{8,300}", key):
        raise Failed("no_key")
    until = time.monotonic() + seconds
    try:
        with (
            httpx.Client(timeout=seconds, follow_redirects=False, trust_env=False, transport=transport) as client,
            client.stream("POST", URL, json=payload, headers={"Authorization": f"Bearer {key}"}) as r,
        ):
            raw = b""
            for part in r.iter_bytes():
                raw += part
                if len(raw) > ANSWER_MAX:
                    raise Failed("bad_answer", None, "too long")
                if time.monotonic() > until:
                    raise Failed("timeout", None, "not complete in time")
            status = r.status_code
    except httpx.ConnectError as e:
        raise Failed("provider", reason=type(e).__name__) from None
    except httpx.TimeoutException as e:
        raise Failed("timeout", None, type(e).__name__) from None
    except httpx.HTTPError as e:
        raise Failed("provider", None, type(e).__name__) from None
    if status != 200:
        code = _STATUS.get(status, "refused" if 300 <= status < 500 and status != 429 else "provider")
        raise Failed(code, reason=f"HTTP {status}")
    try:
        got = json.loads(raw)
        usage = got.get("usage") or {}
        cost = _cost(usage.get("cost"))
        choices = got.get("choices") or []
        if got.get("error") or not choices or "error" in choices[0]:  # an error can come with status 200
            raise Failed("provider", cost, _inside(got.get("error") or (choices[0].get("error") if choices else None)))
        if choices[0].get("finish_reason") not in ("stop", "tool_calls", None):
            cut = choices[0]["finish_reason"] == "length"  # what it thought counts too
            raise Failed("bad_answer", cost, "cut off at the most tokens" if cut else "ended early")
        if not isinstance(choices[0]["message"], dict):
            raise TypeError
        return got, cost
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Failed("bad_answer", None) from None


def _inside(error: Any) -> str:
    """The kind of a fault that came with status 200: its number at most, never its words."""
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(code, int) and not isinstance(code, bool) and 0 <= code < 1000:
        return f"HTTP 200 with error {code}"
    return "HTTP 200 with an error" if error is not None else "HTTP 200 without an answer"


def call(limits: Setup, facts: str, transport: httpx.BaseTransport | None) -> Reply:
    """``ask`` with the settings: the only place that takes the key."""
    return ask(value("SOCA_FM_OPENROUTER_KEY"), limits.model, bundle.RULES, facts, list(bundle.COMMANDS), transport)


def key_state(key: str, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """The key's limit and use, as OpenRouter tells them. Sends nothing of ours; the key's label, which shows a part of
    it, is not passed on."""
    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False, transport=transport) as client:
        r = client.get(KEY_URL, headers={"Authorization": f"Bearer {key}"})
    data = r.json().get("data") if r.status_code == 200 else None
    told = ("limit", "limit_remaining", "limit_reset", "usage", "usage_daily", "usage_monthly", "expires_at")
    return {"status": r.status_code, **{k: data[k] for k in told if k in (data or {})}}


def _cost(x: Any) -> float | None:
    ok = isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x) and x >= 0
    return float(x) if ok else None


def plain(text: str | None) -> str | None:
    """Words of the model as we keep them: one line, no addresses, no signs that a page or a mail could take for markup."""
    if text is None:
        return None
    text = re.sub(r"\S*://\S*|\bwww\.\S+", "", text)
    text = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069<>`*#]", " ", text).split())
    return text if len(text) <= WORDS else text[: WORDS - 1] + "…"
