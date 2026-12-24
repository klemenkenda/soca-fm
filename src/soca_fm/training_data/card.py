"""The data card: what is in the set, how it was chosen, whose it is and what is known to be wrong with it."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from .sets import SATELLITE, SHORT, TRAIN, WHOLE, config, data_set

if TYPE_CHECKING:
    from .view import Choice, Row

EN = {
    "title": "Data card: Slovenian series for training a forecasting model, version {v}",
    "written": "Which series are in it was judged on {day}; the values are those of the database on {today}.",
    "made": "Judged {day}. {n} series, {values} values. Hourly series of at least {h} years, daily ones of at least {d}.",
    "set": "What is in it", "field": "Field", "step": "Step", "series": "Series", "whole": "All three parts",
    "short": "Shorter", "train": "Training only", "values": "Values", "years": "Years",
    "split": "Split by time",
    "split_text": "Training to {a}, validation to {b}, test after that; the same dates for every series, as neighbours and context "
    "would else tell the test to the training. No window may reach over a border: leave out {n} days before it.",
    "rules": "How it was chosen",
    "rules_text": "Measured series only. Hourly means of what is measured at least hourly, else daily values; an hour needs three "
    "quarters of its readings, and a sum all of them. Values outside the possible range are left out, and so are readings of a sensor that "
    "stood still for {sh} hours or {sd} days. A gap of more than {hh} days (hourly) or {hd} days (daily) ends a stretch; "
    "smaller gaps stay as gaps, nothing is filled in. A series that says the same as another one is left out, "
    "and so are the electricity meters of single homes and of single companies in the project data.",
    "space": "Measured from space",
    "space_text": "{n} of the series come from satellites; `origin` in series.parquet tells them from the others. They are used by the week, "
    "Monday to Sunday: the mean of the passes with a clear view, at least one week in three over {f} years or more; a gap of more than {hw} weeks ends "
    "a stretch. A value that sums up several days counts in the week in which they end. Left out: what a model computed (evaporation, growth of "
    "plants), counts of pixels, spreads and percentiles beside a mean, radar of mixed orbits, and most of what is much alike.",
    "space_limits": [
        "That evaporation and growth of plants are computed by a model rests on general knowledge of these products; NASA's text could not be read yet.",
        "Series of Landsat join the satellites 5, 7, 8 and 9, which do not see quite alike.",
        "The temperature of the sea is an analysis: its producer has filled cloudy days.",
        "A week holds what was seen in it. When the producer published it, days or weeks later, is not in the data.",
    ],
    "context": "What stands beside a series",
    "context_text": "Known up to the forecast only: gauges upstream, other quantities at the same place, weather nearby. Known in "
    "advance: calendar, day-ahead price, and ECMWF's weather forecasts as they were issued, held since {w}. Until February 2024 these have a "
    "grid of 0.4 degrees, then 0.25. Never measured weather in place of a forecast.",
    "sources": "Sources and licences", "source": "Source", "licence": "Licence", "terms": "Use", "name": "To be named as",
    "open": "may be passed on",
    "inside": "**stays here**: the data and any weights that saw them",
    "limits": "Known limits",
    "limits_text": [
        "ARSO's archive of rivers comes a year late or more, so most rivers have no values in the newest years.",
        "Many old rivers and stations ended long ago; they are for training only.",
        "Weather forecasts as issued cover few years: training with them has much less data than without.",
        "The source corrects values later; the set holds the newest version, not what was known on the day.",
        "Which licence allows what is our reading, not legal advice.",
    ],
}  # fmt: skip
SL = {
    "title": "Opis podatkov: slovenske vrste za učenje modela za napovedovanje, različica {v}",
    "written": "Katere vrste so v zbirki, je bilo presojeno {day}; vrednosti so take, kot so bile v bazi {today}.",
    "made": "Presojeno {day}. Vrst: {n}, vrednosti: {values}. Urne vrste z vsaj {h} leta, dnevne z vsaj {d}.",
    "set": "Kaj je v zbirki", "field": "Področje", "step": "Korak", "series": "Vrste", "whole": "Vsi trije deli",
    "short": "Krajše", "train": "Samo za učenje", "values": "Vrednosti", "years": "Leta",
    "split": "Razdelitev po času",
    "split_text": "Učenje do {a}, preverjanje do {b}, potem preizkus; datumi so enaki za vse vrste, ker bi sicer sosednje vrste in "
    "spremljevalne vrste učenju izdale preizkus. Nobeno okno ne sme čez mejo: izpustite {n} dni pred njo.",
    "rules": "Kako je izbrano",
    "rules_text": "Samo merjene vrste. Urna povprečja tistega, kar se meri vsaj vsako uro, sicer dnevne vrednosti; ura potrebuje tri "
    "četrtine meritev, vsota pa vse. Vrednosti zunaj možnega obsega so izpuščene, prav tako meritve senzorja, ki je stal {sh} ur ali "
    "{sd} dni. Vrzel, daljša od {hh} dni (urne vrste) ali {hd} dni (dnevne), konča odsek; krajše vrzeli ostanejo vrzeli, nič ni "
    "dopolnjeno. Vrsta, ki pove isto kot druga, je izpuščena, prav tako števci električne energije "
    "posameznih gospodinjstev in posameznih podjetij iz projektnih podatkov.",
    "space": "Merjeno iz vesolja",
    "space_text": "Vrst s satelitov: {n}; od drugih jih loči stolpec `origin` v series.parquet. Uporabljene so po tednih, od ponedeljka do "
    "nedelje: povprečje preletov z jasnim pogledom, vsaj en teden od treh v {f} letih ali več; vrzel, daljša od {hw} tednov, konča odsek. "
    "Vrednost, ki povzema več dni, šteje v teden, v katerem se ti dnevi končajo. Izpuščeno je, kar je izračunal model (izhlapevanje, rast "
    "rastlin), števila pik, razpršenost in percentili ob povprečju, radar mešanih tirnic in večina vrst, ki so si zelo podobne.",
    "space_limits": [
        "Da izhlapevanje in rast rastlin izračuna model, je splošno znanje o teh izdelkih; besedila NASA še ni bilo mogoče prebrati.",
        "Vrste Landsat združujejo satelite 5, 7, 8 in 9, ki ne vidijo povsem enako.",
        "Temperatura morja je analiza: oblačne dni je dopolnil izdelovalec.",
        "Teden ima to, kar je bilo v njem videno. Kdaj je izdelovalec to objavil, dneve ali tedne pozneje, v podatkih ni.",
    ],
    "context": "Kaj stoji ob vrsti",
    "context_text": "Znano samo do trenutka napovedi: postaje više ob toku, druge količine na istem mestu, vreme v bližini. Znano "
    "vnaprej: koledar, cena za dan vnaprej in vremenske napovedi ECMWF, kot so bile izdane; imamo jih od {w}. Do februarja 2024 imajo "
    "mrežo 0,4 stopinje, potem 0,25. Izmerjeno vreme nikoli ne nadomešča napovedi.",
    "sources": "Viri in licence", "source": "Vir", "licence": "Licenca", "terms": "Uporaba", "name": "Navedba",
    "open": "sme naprej",
    "inside": "**ostane pri nas**: podatki in vsake uteži, ki so jih videle",
    "limits": "Znane omejitve",
    "limits_text": [
        "Arhiv rek ARSO zamuja leto ali več, zato večina rek v najnovejših letih nima vrednosti.",
        "Veliko starih rek in postaj se je končalo že zdavnaj; te so samo za učenje.",
        "Vremenske napovedi, kot so bile izdane, pokrivajo malo let: učenje z njimi ima precej manj podatkov kot brez njih.",
        "Vir vrednosti pozneje popravlja; zbirka ima najnovejšo različico, ne tega, kar je bilo znano tisti dan.",
        "Kaj katera licenca dovoli, je naše branje in ne pravni nasvet.",
    ],
}  # fmt: skip
FIELDS_SL = {
    "water": "vode", "weather": "vreme", "air": "zrak", "radiation": "sevanje", "energy": "energija", "mobility": "promet",
    "earth": "zemlja", "society": "družba", "other": "drugo",
}  # fmt: skip
Credit = tuple[str | None, str | None, str | None, str | None]


def _cell(text: object) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def write(
    taken: Sequence[tuple[Row, str]],
    choice: Choice,
    credit: Mapping[str, Credit],
    at: dt.datetime,
    lang: str,
    written: dt.date | None = None,
) -> str:
    from .context import WEATHER_FROM

    cfg, t = config(), SL if lang == "sl" else EN

    def say(key: str, **with_: object) -> str:
        return str(t[key]).format(**with_)

    def date(d: dt.date) -> str:
        return f"{d.day}. {d.month}. {d.year}" if lang == "sl" else d.isoformat()

    hour, day, split = cfg["steps"]["1h"], cfg["steps"]["1d"], cfg["splits"][choice.split_id]
    least = {
        k: max(choice.least(k), round(cfg["steps"][k]["floor"] / cfg["steps"][k]["per_year"], 2)) for k in ("1h", "1d")
    }
    out = [f"# {say('title', v=cfg['version'])}", ""]
    out += [
        say(
            "made",
            day=date(at.date()),
            n=len(taken),
            values=sum(r.s.values for r, _ in taken),
            h=least["1h"],
            d=least["1d"],
        ),
        "",
    ]
    if written:
        out += [say("written", day=date(at.date()), today=date(written)), ""]
    out += [
        f"## {t['set']}",
        "",
        "| "
        + " | ".join(str(t[k]) for k in ("field", "step", "series", WHOLE, SHORT, TRAIN, "values", "years"))
        + " |",
    ]
    out += ["|---|---|---:|---:|---:|---:|---:|---|"]
    rows: dict[tuple[str, str], list[tuple[Row, str]]] = defaultdict(list)
    for r, state in taken:
        rows[r.domain, r.s.step].append((r, state))
    for (domain, step), some in sorted(rows.items()):
        n = [sum(state == k for _, state in some) for k in (WHOLE, SHORT, TRAIN)]
        first, last = min(r.s.stretches[0][0] for r, _ in some), max(r.s.stretches[-1][1] for r, _ in some)
        field = FIELDS_SL[domain] if lang == "sl" else domain
        out.append(
            f"| {field} | {step} | {len(some)} | {n[0]} | {n[1]} | {n[2]} | {sum(r.s.values for r, _ in some)} | {first.year}-{last.year} |"
        )
    out += [
        "",
        f"## {t['split']}",
        "",
        say("split_text", a=date(split["train_to"]), b=date(split["validation_to"]), n=cfg["apart"]),
        "",
    ]
    out += [
        f"## {t['rules']}",
        "",
        say("rules_text", sh=hour["still"], sd=day["still"], hh=hour["hole"] // 24, hd=day["hole"]),
        "",
    ]
    space = sum(r.s.origin == SATELLITE for r, _ in taken)
    if space:
        week = cfg["steps"]["1w"]
        years = max(choice.least("1w"), round(week["floor"] / week["per_year"], 2))
        out += [f"## {t['space']}", "", say("space_text", n=space, f=years, hw=week["hole"]), ""]
    out += [f"## {t['context']}", "", say("context_text", w=date(WEATHER_FROM)), ""]
    out += [
        f"## {t['sources']}",
        "",
        f"| {t['source']} | {t['series']} | {t['licence']} | {t['terms']} | {t['name']} |",
        "|---|---:|---|---|---|",
    ]
    by: dict[str, list[Row]] = defaultdict(list)
    for r, _ in taken:
        by[data_set(r.s.source, r.key)].append(r)
    for name, some_ in sorted(by.items()):
        title, attribution, terms, url = credit.get(name, (name, None, None, None))
        shown = f"[{_cell(terms) or '?'}]({url})" if url else _cell(terms) or "?"
        out.append(
            f"| {_cell(title or name)} (`{name}`) | {len(some_)} | {shown} | {t[some_[0].s.licence]} | {_cell(attribution)} |"
        )
    out += ["", f"## {t['limits']}", "", *(f"- {x}" for x in t["limits_text"])]
    if space:
        out += [f"- {x}" for x in t["space_limits"]]
    out.append("")
    return "\n".join(out)
