"""The words of an answer (D-205): the numbers in them are ours.

The model writes ``{r2.max}`` where the highest value of the second result belongs, and ``fill`` puts it in, with its unit
and in the form of the language. A number that it writes itself must be one of these: in the question or in a name that a
tool showed; a value of a result with its unit, rounded; a day or a year that a tool gave; or a count or distance that a
tool gave, and then not with a unit behind it, as if it had been measured. Else the answer is not used.

A result that must not leave the server is told to the model without its values (D-209). It writes the whole answer all the
same, with place holders, also for the name of the place. Its own numbers are never compared with such a result, so that no
answer of ours tells whether a guess was right; and "above" or "rose" beside one is refused (``guesses``), as it would be a
guess that reads like a result. ``own`` writes what the model could not.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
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
        "mean": "mean", "min": "lowest", "max": "highest", "last": "newest",
        "highest": "highest in", "lowest": "lowest in", "per_year": "change per year",
        "r": "correlation", "lag": "delay", "gaps_count": "number of gaps", "missing_share": "missing",
        "longest": "longest gap", "first_minus_second": "the first is higher on average by",
        "top1": "first in the table", "n": "number",
        "q1": "a quarter are below", "q3": "a quarter are above", "places": "number of places",
        "this": "in this time", "usual": "mean of the same days in other years", "record": "highest of other years",
        "least": "lowest of other years", "no_values_since": "no values since", "total": "total", "at_least": "total",
        "nearest": "the nearest of those that this site may show you", "most_powerful": "the most powerful",
        "with_known_power": "with known power",
        "problems": "open problems", "in_trouble": "jobs in trouble", "running": "jobs running", "gravest": "the gravest",
    },
    "sl": {
        "mean": "povprečje", "min": "najnižja vrednost", "max": "najvišja vrednost",
        "last": "najnovejša vrednost", "highest": "najvišje v obdobju",
        "lowest": "najnižje v obdobju", "per_year": "sprememba na leto", "r": "korelacija", "lag": "zamik",
        "gaps_count": "število vrzeli", "missing_share": "manjka",
        "longest": "najdaljša vrzel", "first_minus_second": "prva je v povprečju višja za",
        "top1": "prva v tabeli", "n": "število",
        "q1": "četrtina jih je pod", "q3": "četrtina jih je nad", "places": "število krajev",
        "this": "v tem obdobju", "usual": "povprečje istih dni v drugih letih", "record": "najvišje v drugih letih",
        "least": "najnižje v drugih letih", "no_values_since": "brez vrednosti od", "total": "skupaj", "at_least": "skupaj",
        "nearest": "najbližja od tistih, ki vam jih ta stran sme pokazati", "most_powerful": "najmočnejša",
        "with_known_power": "z znano močjo",
        "problems": "odprte težave", "in_trouble": "opravila s težavami", "running": "opravila v teku", "gravest": "najhujša",
    },
}  # fmt: skip


# what is told together with a value, in brackets
_WITH = {"highest": "highest_value", "lowest": "lowest_value", "last": "last_at", "min": "min_at", "max": "max_at",
         "longest": "longest_from", "top1": "top1_at", "record": "record_year", "least": "least_year"}  # fmt: skip
_WHERE = {"min": "lowest_place", "max": "highest_place"}  # beside it when there is no time
# a number with one of these behind it reads as measured
_MEASURED = re.compile(
    r"\s*(?:°|º|%|µ|ug\b|mg\b|m³|m3|m²|m/s|[mc]m\b|m\b|[kMG]?Wh?\b|hPa\b|V\b|A\b|nSv|EUR|€|cubic|degree|percent|"
    r"met(?:er|re)|millim|stopinj|odstot|kubičn|metr|milimet)"
)
# January, Jan, januar, januarja ...; the number of the month is that of the group
_MONTH = "|".join(
    f"(?:{m})"
    for m in (
        "jan(?:uar\\w*)?", "feb(?:ruar\\w*)?", "mar(?:ch|ec|ca|cu|cem)?", "apr(?:il\\w*)?", "may|maj\\w*", "jun[ei]?j?\\w*",
        "jul[yi]?j?\\w*", "a[uv]g(?:ust\\w*)?", "sep(?:t\\w*)?", "okt\\w*|oct\\w*", "nov\\w*", "dec\\w*",
    )
)  # fmt: skip
_STARTS = ("jan", "feb", "mar", "apr", "ma", "jun", "jul", "a", "sep", "o", "nov", "dec")
_DAY = r"(?<![\d:])(\d{1,2})(?!:)(?:st|nd|rd|th)?\.?"
_TILL = r"(?:\s*(?:\N{EN DASH}|\N{EM DASH}|-|to|do|and|in|until|through)\s*" + _DAY + ")?"
_DATES = (
    re.compile(rf"\b{_DAY}{_TILL}\s*(?:of\s+)?(?P<m>{_MONTH})\b(?:,?\s+(?P<y>\d{{4}}))?", re.IGNORECASE),
    re.compile(rf"\b(?P<m>{_MONTH})\s+{_DAY}(?!\d){_TILL}(?!\d)(?:,?\s+(?P<y>\d{{4}}))?", re.IGNORECASE),
    re.compile(r"\b(?:(\d{1,2})\.?\s*(?:\N{EN DASH}|-|do)\s*)?(\d{1,2})\.\s?(?P<n>\d{1,2})\.(?:\s?(?P<y>\d{4}))?"),
    re.compile(r"\b(?P<y>\d{4})-(?P<n>\d\d)-(\d\d)\b"),
)


# a time of day: 02:00, and 2.00 only after a word that says so
_CLOCK = re.compile(
    r"\b(\d{1,2}):(\d\d)(?::00)?\b|(?:(?<=\b(?:at|to|do|od|ob|in) )|(?<=\b(?:med|and) )|(?<=\bfrom )|(?<=\bbetween ))(\d{1,2})\.(\d\d)\b(?!\.?\d)(?!\.\s?\d)",
    re.IGNORECASE,
)


class NotFromData(ValueError):
    """The words hold a number, or name a result, that no tool gave. ``what``: which, never for a hidden result."""

    def __init__(self, why: str, what: str = "") -> None:
        super().__init__(why)
        self.what = what


@dataclasses.dataclass(frozen=True)
class Value:
    """One number of a result. ``form``: number, share, time, hour, weekday, month, year, yearmonth or text (a name)."""

    x: Any
    unit: str = ""
    form: str = "number"


@dataclasses.dataclass(frozen=True)
class Result:
    """What a tool computed. ``title``: what it is about, as the person may know it, for our own page. ``about``: the same as
    anybody may know it, for the model; of a hidden one the source and what is measured. ``hidden``: its values stay here."""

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
    if v.form == "text":
        return str(v.x)
    if v.form == "at_least":
        return f"{'vsaj' if lang == 'sl' else 'at least'} {number(v.x, lang)} {v.unit}".rstrip()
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


# words that would say that closed data of what was asked for exist; looked for only when nothing of it was open
_CLOSED = re.compile(
    r"restrict|\bclosed\b|confidential|\bprivate\b|\bpermission|\bnon-?public|not (?:yet )?(?:publicly |generally )?"
    r"(?:public\b|(?:available|open|accessible|visible) (?:to|for) (?:everybody|everyone|all|the public|anyone|others))|"
    r"\bzaprt|\bomejen|\bzaupn|\bnejavn|\bdovoljenj|\bni(?:so)? (?:\w+ )?(?:javn|(?:odprt|dostopn|na voljo)\w* (?:za )?(?:vsem|vsakomur|vse\b))",
    re.IGNORECASE,
)


# that only what the person may see is counted: "of those that this site may show you"
OF_THOSE = re.compile(
    r"\b(?:site|page|we|it) (?:may|can|is allowed to) show you\b|"
    r"\bvam (?:jih |jo |ga |je )?(?:ta stran |stran )?(?:sme|smemo|smejo|lahko) pok[aá]\w*",
    re.IGNORECASE,
)


# of a licence: "no restrictions" says nothing of closed data
_FREE = re.compile(
    r"\b(?:no|without(?: any)?|brez)\s+(?:\w+\s+)?(?:restrict|omejit)\w*|\bunrestricted\b|\bneomejen\w*", re.IGNORECASE
)


def hints_at_closed(text: str) -> bool:
    return bool(_CLOSED.search(_FREE.sub(" ", text)))


# "only public data": the person's rights are applied by the server, so it is never true that only public data are used
_ONLY_PUBLIC = re.compile(
    r"\b(?:only|just|solely)\b[^.!?]{0,60}\bpublic(?:ly)?\b|\b(?:samo|le|zgolj|izključno)\b[^.!?]{0,60}\bjavn",
    re.IGNORECASE,
)


def only_public(text: str) -> bool:
    return bool(_ONLY_PUBLIC.search(text))


# what nobody can say of a value that they have not seen. "Highest" is no guess: the place holder is the highest
_GUESS = re.compile(
    r"\b(?:ris(?:es?|ing|en)|rose|fall(?:s|ing|en)?|fell|increas\w*|decreas\w*|dropp?\w*|climb\w*|higher|lower|warmer|colder|"
    r"wetter|drier|above|below|exceed\w*|normal\w*|usual\w*|unusual\w*|stable|steady|constant|strong\w*|weak\w*|"
    r"naraš\w*|narast\w*|pada(?:jo|l[aio]?)?|pade\w*|padl\w*|upad\w*|zviš\w*|zniž\w*|poveč\w*|zmanjš\w*|višj\w*|nižj\w*|"
    r"toplejš\w*|hladnejš\w*|večj\w*|manjš\w*|presega\w*|običajn\w*|neobičajn\w*|stabil\w*|močn\w*|šibk\w*)\b"
    r"|\b(?:nad|pod) (?:povpreč|običaj|ničl|mej)\w*",
    re.IGNORECASE,
)
_SAYS_WHICH = {"first_higher_share", "years_that_were_lower", "q1", "q3"}  # the value itself says how many are higher


def guesses(text: str, results: Mapping[str, Result]) -> str:
    """A word that judges a value which the model has not seen, or nothing. A sentence is free of it when all its place
    holders are of results that the model saw."""
    if not any(r.hidden for r in results.values()):
        return ""
    for sentence in re.split(r"(?<=[!?;])\s+|(?<=\.)\s+(?=[^\W\d_])", text):
        held = [(m[1], m[2]) for m in _HOLDER.finditer(sentence)]
        if held and all(k in results and not results[k].hidden for k, _ in held):
            continue
        if any(name in _SAYS_WHICH for _, name in held):
            continue
        for m in _GUESS.finditer(_HOLDER.sub(" ", sentence)):
            if not (re.match("usual|običajn", m[0], re.IGNORECASE) and any(name == "usual" for _, name in held)):
                return m[0]
    return ""


def used(text: str) -> set[str]:
    """The results that the model's words take a value from."""
    return {m[1] for m in _HOLDER.finditer(text)}


def _figures(texts: Iterable[str]) -> set[str]:
    return {m.replace(",", ".") for t in texts for m in _NUMBER.findall(t)}


def days_near(today: dt.date) -> set[dt.date]:
    """The days that "yesterday", "last week" or "last month" mean: whoever knows today may write them."""
    back = {today - dt.timedelta(days=n) for n in (0, 1, 2, 6, 7, 8, 14, 30, 31, 365)}
    monday = today - dt.timedelta(days=today.weekday())
    weeks = {monday - dt.timedelta(days=n) for n in (0, 1, 7)}
    month = today.replace(day=1)
    ended_ = month - dt.timedelta(days=1)
    next_ = (month + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    years = {dt.date(y, m, d) for y in (today.year, today.year - 1) for m, d in ((1, 1), (12, 31))}
    return back | weeks | {month, next_, ended_, ended_.replace(day=1)} | years


def _without_times(text: str, clock: Collection[tuple[int, int]]) -> str:
    """``text`` without the times of day in it that a result has; midnight is the end of any day."""

    def one(m: re.Match[str]) -> str:
        at = (int(m[1] or m[3]), int(m[2] or m[4]))
        known = at in clock or at in ((0, 0), (24, 0))
        return " " if known and not _MEASURED.match(m.string[m.end() :]) else m[0]

    return _CLOCK.sub(one, text)


def _without_dates(text: str, days: Collection[dt.date]) -> str:
    """``text`` without the dates in it that are among ``days``; any other date stays, and with it its numbers."""

    def one(m: re.Match[str]) -> str:
        word = (m.groupdict().get("m") or "").casefold()
        month = int(m["n"]) if not word else 5 if word.startswith(("may", "maj")) else next(
            i for i, s in enumerate(_STARTS, 1) if word.startswith(s)
        )  # fmt: skip
        said = [g for i, g in enumerate(m.groups(), 1) if g and i not in {m.re.groupindex[k] for k in m.re.groupindex}]
        year = int(m["y"]) if m["y"] else None
        found = [any(d.month == month and d.day == int(g) and year in (None, d.year) for d in days) for g in said]
        return " " if found and all(found) else m[0]

    for form in _DATES:
        text = form.sub(one, text)
    return text


def _is_value(figure: str, before: str, after: str, v: Value) -> bool:
    """Is this the value ``v`` with its unit, rounded as somebody would write it?"""
    if v.form not in ("number", "share") or isinstance(v.x, bool) or not math.isfinite(float(v.x)):
        return False
    x, unit = (100 * float(v.x), "%") if v.form == "share" else (float(v.x), v.unit)
    if (x < 0) != bool(re.search(rf"[-{MINUS}]\s?$", before)) and x < 0:
        return False
    if (unit and not after.lstrip().startswith(unit)) or (not unit and _MEASURED.match(after)):
        return False
    ways = []
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", figure):
        ways.append((float(re.sub(r"[.,]", "", figure)), 0))
    if re.fullmatch(r"\d+(?:[.,]\d+)?", figure):
        ways.append(
            (float(figure.replace(",", ".")), len(re.split(r"[.,]", figure)[1]) if re.search(r"[.,]", figure) else 0)
        )
    return any(
        abs(abs(x) - y) <= 0.5 * 10**-places + 1e-9 and (places > 0 or abs(x) >= 10 or x == int(x))
        for y, places in ways
    )


def fill(
    text: str,
    results: Mapping[str, Result],
    question: str,
    names: Sequence[str],
    lang: str,
    days: Collection[dt.date] = (),
    counts: Collection[str] = (),
) -> str:
    """The model's words with our numbers. ``names``: of places, series and pages that the tools showed; ``days`` and
    ``counts``: those that they gave beside the results.

    Raises NotFromData for a number that is from nowhere, for a place holder without a result, and for a judgement of a
    hidden result. Nothing that it raises depends on the value of one."""
    if word := guesses(text, results):
        raise NotFromData("a judgement of values that you were not shown", word)
    known = _figures([question, *names])
    bare = _HOLDER.sub(" ", text)
    if "{" in bare or "}" in bare:
        raise NotFromData("a place holder that is none", bare[bare.find("{" if "{" in bare else "}") :][:40])
    values = [v for r in results.values() if not r.hidden for v in r.values.values()]
    times = [v.x.astimezone(ZONE) for v in values if v.form == "time"]
    days = {*days, *(t.date() for t in times)}
    years = {str(d.year) for d in days} | {str(v.x)[:4] for v in values if v.form in ("year", "yearmonth")}
    bare = _without_dates(_without_times(bare, {(t.hour, t.minute) for t in times}), days)
    if wrong := re.search(r"\b\d{4}-\d\d-\d\d\b", bare):
        if wrong[0] not in known and not all(p in known for p in wrong[0].split("-")):
            raise NotFromData("a day that no tool gave", wrong[0])
        bare = bare.replace(wrong[0], " ")
    for m in _NUMBER.finditer(bare):
        before, after = bare[: m.start()], bare[m.end() :]
        if m[0].replace(",", ".") in known or m[0] in years:
            continue
        if any(_is_value(m[0], before, after, v) for v in values):
            continue
        if m[0] in counts and not _MEASURED.match(after):
            continue
        raise NotFromData("a number that no tool gave", (m[0] + after[:12]).strip())
    said = " ".join([question, *names]).casefold()
    quarters = any(m[2] in ("q1", "median", "q3") for m in _HOLDER.finditer(text))  # half lie between the quarters
    for word in _IN_WORDS.findall(bare):
        if quarters and re.fullmatch(r"half|polovic\w*", word, re.IGNORECASE):
            continue
        if word.casefold() not in said:
            raise NotFromData("a number in words", word)

    def one(m: re.Match[str]) -> str:
        result = results.get(m[1])
        if result is None or m[2] not in result.values:
            raise NotFromData("a result that is not there", m[0])
        return shown(result.values[m[2]], lang)

    # a value may bring its own "at least"
    return re.sub(r"\b(?:vsaj|najmanj|at least) (vsaj|at least)\b", r"\1", _HOLDER.sub(one, text), flags=re.IGNORECASE)


def own(results: Mapping[str, Result], lang: str) -> str:
    """The answer without the model: one line for each result, only what was computed and no judgement."""
    lines = []
    # a type of event of which there is none here is named to the model only so that it learns nothing from it
    said = [r for r in results.values() if not (r.hidden and set(r.values) == {"n", "what"} and not r.values["n"].x)]
    for r in said or results.values():
        over_a_time = "mean" in r.values  # then the newest value says nothing of it, and the number of values little
        told = []
        for k, name in _CALLED[lang].items():
            if k not in r.values or (over_a_time and k in ("last", "n")):
                continue
            beside = r.values.get(_WITH.get(k, "")) or r.values.get(_WHERE.get(k, ""))
            told.append(f"{name}: {shown(r.values[k], lang)}{f' ({shown(beside, lang)})' if beside else ''}")
        if told:
            lines.append(f"{r.title}: {'; '.join(told)}.")
        elif set(r.values) <= {"n", "what", "place", "from", "to", "n_expected"}:
            lines.append(f"{r.title}: {'ni vrednosti' if lang == 'sl' else 'no values'}.")
        else:
            lines.append(f"{r.title}: {'glejte spodaj' if lang == 'sl' else 'see below'}.")
    return "\n".join(lines)


def day(d: dt.date, lang: str) -> str:
    return f"{d.day}. {d.month}. {d.year}" if lang == "sl" else f"{d.day} {_MONTHS['en'][d.month - 1]} {d.year}"


def period(first: dt.date, last: dt.date, lang: str) -> str:
    """The time that an answer of ours is about."""
    return f"{'Obdobje' if lang == 'sl' else 'Period'}: {day(first, lang)} \N{EN DASH} {day(last, lang)}."


def hours(lo: dt.datetime, hi: dt.datetime, lang: str) -> str:
    """The part of a day that an answer of ours is about."""
    first, last = (shown(Value(x, form="time"), lang) for x in (lo, hi))
    return f"Ure: od {first} do {last}." if lang == "sl" else f"Hours: from {first} to {last}."


def of_rain(
    place: str, gaps: Sequence[tuple[dt.datetime, dt.datetime]], wet: bool, known: bool, usable: bool, lang: str
) -> str:
    """For which part of the time the rain is not known. ``known``: for some of it it is."""
    sl = lang == "sl"
    if not usable:
        return f"{place}: {'vsota postaje v tem času ni pravilna, zato količine ni.' if sl else 'the total of the station is not regular in this time, so there is no amount.'}"
    if not known:
        return f"{place}: {'za ta čas ni podatka o dežju.' if sl else 'there are no values of the rain for this time.'}"
    times = _spans(gaps[:3], lang)
    if len(gaps) > 3:
        times += f"; {'in še za' if sl else 'and for'} {len(gaps) - 3} {'krajših ali daljših obdobij' if sl else 'more stretches of time'}"
    if sl:
        rest = "" if wet else " V preostalem času ni bilo izmerjenega dežja."
        return f"{place}: ni znano, koliko dežja je padlo {times}.{rest}"
    rest = "" if wet else " In the rest of the time no rain was measured."
    return f"{place}: it is not known how much rain fell {times}.{rest}"


def _spans(spans: Sequence[tuple[dt.datetime, dt.datetime]], lang: str) -> str:
    """ "from 22 December 2026, 06:50 to 07:00": the day once where both ends are on it."""
    sl, out = lang == "sl", []
    for lo, hi in spans:
        a, b = lo.astimezone(ZONE), hi.astimezone(ZONE)
        first, last = shown(Value(lo, form="time"), lang), shown(Value(hi, form="time"), lang)
        if b == a.replace(hour=0, minute=0) + dt.timedelta(days=1):
            last = "24:00"  # the end of the same day
        elif a.date() == b.date():
            last = f"{b:%H:%M}"
        out.append(f"od {first} do {last}" if sl else f"from {first} to {last}")
    return "; ".join(out)


def says_hours(text: str, key: str, lo: dt.datetime, hi: dt.datetime) -> bool:
    """Do the words name both ends of the hours of the result ``key``, by place holders or as people write them?"""

    def said(name: str, at: dt.datetime) -> bool:
        local = at.astimezone(ZONE)
        clock = rf"(?<![\d.:])0?{local.hour}(?:[.:]{local:%M}|\.?(?=\s+(?:in|do|and|to|uro|ure|h|am|pm)\b))(?!\d)"
        return f"{{{key}.{name}}}" in text or bool(re.search(clock, text))

    return said("from", lo) and said("to", hi)


def of_expected(title: str, n: int, most: int, lang: str) -> str:
    """That some values of a part of a day are missing."""
    if lang == "sl":
        return f"{title}: za te ure je {n} od {most} pričakovanih vrednosti."
    return f"{title}: for these hours there are {n} of {most} expected values."


# a part of a day; not a greeting, and not "jutri", which is tomorrow
_PART_OF_DAY = re.compile(
    r"(?<!\bgood )(?<!\blahko )(?<!\bdober )(?<!\bdobro )(?:"
    r"\b(?:nights?|night-?time|overnight|tonight|mornings?|evenings?|afternoons?|"
    r"noč(?:i|jo|eh|mi)?|nočn\w+|ponoči|sinoči|nocoj|zjutraj|jutr(?:o|a|u|om|anj\w*)|davi|drevi|dopoldn\w+|popoldn\w+|zvečer|večer\w*)\b"
    r"|\b(?:med|od)\s+\d{1,2}(?:[.:]\d\d)?\.?\s+(?:in|do)\s+\d{1,2}(?:[.:]\d\d)?\.?\s*(?:uro|ure|h)\b"
    r"|\b\d{1,2}(?::\d\d)?\s*(?:am|pm|o'clock)\b"
    r"|\b(?:between|from)\s+\d{1,2}:\d\d\s+(?:and|to)\s+\d{1,2}:\d\d\b)",
    re.IGNORECASE,
)


def part_of_day(question: str) -> bool:
    return bool(_PART_OF_DAY.search(question))


def only_from(title: str, first: dt.date, last: dt.date, lang: str) -> str:
    """That the values do not fill the time that was asked about."""
    if lang == "sl":
        return f"{title}: vrednosti so le od {day(first, lang)} do {day(last, lang)}, ne za ves čas."
    return f"{title}: there are values only from {day(first, lang)} to {day(last, lang)}, not for the whole time."


def ended(name: str, since: dt.date, lang: str) -> str:
    """That a place has ended, for an answer of ours. The day is not always that of the end: see ``store.existing``."""
    if lang == "sl":
        return f"{name}: od {day(since, lang)} ne velja več za obstoječe."
    return f"{name}: no longer counts as existing since {day(since, lang)}."


def told(result_id: str, r: Result) -> dict[str, Any]:
    """A result as the model gets it: with values, or only which there are."""
    if r.hidden:
        return {"id": result_id, "about": r.about, "values_not_shown_to_you": sorted(r.values)}
    out: dict[str, Any] = {}
    for k, v in r.values.items():
        x = (
            v.x.astimezone(ZONE).isoformat()
            if isinstance(v.x, dt.datetime)
            else float(f"{v.x:.6g}")
            if isinstance(v.x, float)
            else v.x
        )
        out[k] = f"{x} {v.unit}" if v.unit else x
    return {"id": result_id, "about": r.about, "values": out}
