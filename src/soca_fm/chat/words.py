"""The words of an answer (D-205): the numbers in them are ours.

The model writes ``{r2.max}`` where the highest value of the second result belongs, and ``fill`` puts it in, with its unit
and in the form of the language. Any other number must stand in the question or in a name that a tool showed; else the
answer is not used. A result that must not leave the server is told to the model without its values, and then no word of
the model is used at all: "above" or "rose" would be a guess that reads like a result. ``own`` writes that answer.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Ljubljana")
LANGS = ("en", "sl")
MINUS = "\N{MINUS SIGN}"
_HOLDER = re.compile(r"\{(r\d{1,2})\.([a-z][a-z0-9_]{0,40})\}")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
# numbers in words that a reader would take for a result
_IN_WORDS = re.compile(
    r"\b(hundreds?|thousands?|millions?|twice|thrice|doubled?|tripled?|half|halved|"
    r"tisoč\w*|milijon\w*|dvakrat|trikrat|dvojn\w*|podvoj\w*|potroj\w*|polovic\w*|prepolov\w*)\b",
    re.IGNORECASE,
)
_MONTHS = {
    "en": [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ],
    "sl": [
        "januar",
        "februar",
        "marec",
        "april",
        "maj",
        "junij",
        "julij",
        "avgust",
        "september",
        "oktober",
        "november",
        "december",
    ],
}
_DAYS = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "sl": ["ponedeljek", "torek", "sreda", "četrtek", "petek", "sobota", "nedelja"],
}
# how the names of numbers are called when we write the answer ourselves; what is not here is left to the table
_CALLED = {
    "en": {
        "mean": "mean", "median": "median", "min": "lowest", "max": "highest", "last": "newest",
        "n": "number of values", "highest": "highest in", "lowest": "lowest in", "per_year": "change per year",
        "r": "correlation", "lag": "delay", "count": "number of gaps", "missing_share": "missing",
    },
    "sl": {
        "mean": "povprečje", "median": "mediana", "min": "najnižja vrednost", "max": "najvišja vrednost",
        "last": "najnovejša vrednost", "n": "število vrednosti", "highest": "najvišje v obdobju",
        "lowest": "najnižje v obdobju", "per_year": "sprememba na leto", "r": "korelacija", "lag": "zamik",
        "count": "število vrzeli", "missing_share": "manjka",
    },
}  # fmt: skip


class NotFromData(ValueError):
    """The words hold a number, or name a result, that no tool gave."""


@dataclasses.dataclass(frozen=True)
class Value:
    """One number of a result. ``form``: number, share, time, hour, weekday, month, year or yearmonth."""

    x: Any
    unit: str = ""
    form: str = "number"


@dataclasses.dataclass(frozen=True)
class Result:
    """What a tool computed. ``title``: what it is about, as the person may know it, for our own page. ``about``: the same as
    anybody may know it, for the model. ``hidden``: its values stay here."""

    title: str
    about: str
    values: Mapping[str, Value]
    hidden: bool = False


def number(x: float, lang: str) -> str:
    """Three figures that count, more only for whole parts: 1.234 -> 1.23, 1234.5 -> 1,234 (sl 1.234)."""
    if not math.isfinite(x):
        raise NotFromData("a result is not a number")
    places = 0 if isinstance(x, int) else 2 if x == 0 else min(6, max(0, 2 - math.floor(math.log10(abs(x)))))
    text = f"{x:,.{places}f}"
    if places:
        text = text.rstrip("0").rstrip(".")
    text = text.replace("-", MINUS) if text.strip("-0.,") else "0"
    return text.translate(str.maketrans(",.", ".,")) if lang == "sl" else text


def shown(v: Value, lang: str) -> str:
    """A value as people read it."""
    if v.form == "time":
        at = v.x.astimezone(ZONE)
        if lang == "sl":
            return f"{at.day}. {at.month}. {at.year} ob {at:%H:%M}"
        return f"{at.day} {_MONTHS['en'][at.month - 1]} {at.year} at {at:%H:%M}"
    if v.form == "month":
        return _MONTHS[lang][int(v.x) - 1]
    if v.form == "weekday":
        return _DAYS[lang][int(v.x) - 1]
    if v.form == "hour":
        return f"{int(v.x):02d}:00"
    if v.form == "year":
        return str(int(v.x))
    if v.form == "yearmonth":
        year, month = str(v.x).split("-")
        return f"{_MONTHS[lang][int(month) - 1]} {year}"
    if v.form == "share":
        return f"{number(100 * float(v.x), lang)}{' ' if lang == 'sl' else ''}%"
    return f"{number(v.x, lang)} {v.unit}".rstrip()


def _figures(texts: Iterable[str]) -> set[str]:
    return {m.replace(",", ".") for t in texts for m in _NUMBER.findall(t)}


def fill(text: str, results: Mapping[str, Result], question: str, names: Sequence[str], lang: str) -> str:
    """The model's words with our numbers. ``names``: of places, series and pages that the tools showed.

    Raises NotFromData for a number that is from nowhere, for a place holder without a result, and whenever a hidden
    result is among ``results``, also when the words do not mention it."""
    if any(r.hidden for r in results.values()):
        raise NotFromData("a result that the model did not see")
    known = _figures([question, *names])
    bare = _HOLDER.sub(" ", text)
    if "{" in bare or "}" in bare:
        raise NotFromData("a place holder that is none")
    for figure in _figures([bare]):
        if figure not in known:
            raise NotFromData("a number that no tool gave")
    said = " ".join([question, *names]).casefold()
    for word in _IN_WORDS.findall(bare):
        if word.casefold() not in said:
            raise NotFromData("a number in words")

    def one(m: re.Match[str]) -> str:
        result = results.get(m[1])
        if result is None or m[2] not in result.values:
            raise NotFromData("a result that is not there")
        return shown(result.values[m[2]], lang)

    return _HOLDER.sub(one, text)


def own(results: Mapping[str, Result], lang: str) -> str:
    """The answer without the model: one line for each result, only what was computed and no judgement."""
    lines = []
    for r in results.values():
        told = [f"{_CALLED[lang][k]}: {shown(v, lang)}" for k, v in r.values.items() if k in _CALLED[lang]]
        nothing = "ni vrednosti" if lang == "sl" else "no values"
        lines.append(f"{r.title}: {'; '.join(told) or nothing}.")
    return "\n".join(lines)


def ended(name: str, day: dt.date, lang: str) -> str:
    """That a place has ended, for an answer of ours. The day is not always that of the end: see ``store.existing``."""
    if lang == "sl":
        return f"{name}: od {day.day}. {day.month}. {day.year} ne velja več za obstoječe."
    return f"{name}: no longer counts as existing since {day.day} {_MONTHS['en'][day.month - 1]} {day.year}."


def told(result_id: str, r: Result) -> dict[str, Any]:
    """A result as the model gets it: with values, or only which there are."""
    if r.hidden:
        return {"id": result_id, "values_not_shown_to_you": sorted(r.values)}
    out: dict[str, Any] = {}
    for k, v in r.values.items():
        x = v.x.isoformat() if isinstance(v.x, dt.datetime) else float(f"{v.x:.6g}") if isinstance(v.x, float) else v.x
        out[k] = f"{x} {v.unit}" if v.unit else x
    return {"id": result_id, "about": r.about, "values": out}
