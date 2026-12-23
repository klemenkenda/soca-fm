"""What every scenario type shares: its interface, the rows it writes, the indicators, common limits.

docs/SCENARIOS.md says what a result may claim. The rules that are kept here, for every type:

- a type writes only indicators of ``indicators.csv`` that are listed for it;
- totals come from the rows, and only of indicators whose rows may be added up;
- residents of a drawn shape below ``FEW`` are stored as "fewer than ten", never as the number; a type
  that gives ``people_to`` does so always, and tells the others to the nearest of these.

``worker.compute`` refuses a result without limits.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
from collections.abc import Iterable
from importlib import resources
from typing import Any, Protocol

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

Conn = psycopg.Connection[Any]

FEW = 10  # residents of a drawn shape below this are not told apart
OLD_DAYS = 30  # a base time further back than this gets the limit L-REG-NOW


class BadSpec(ValueError):
    """The assumptions cannot be computed. The message is shown to whoever asked."""


@dataclasses.dataclass(frozen=True)
class Indicator:
    code: str
    unit: str
    claim: str  # count | computed | could | statistical (docs/SCENARIOS.md §1)
    additive: bool  # its rows may be added up
    types: tuple[str, ...]
    name_en: str
    name_sl: str


def _indicators() -> dict[str, Indicator]:
    text = resources.files(__package__).joinpath("indicators.csv").read_text(encoding="utf-8")
    return {
        r["code"]: Indicator(
            code=r["code"],
            unit=r["unit"],
            claim=r["claim"],
            additive=r["additive"] == "true",
            types=tuple(r["types"].split("|")),
            name_en=r["name_en"],
            name_sl=r["name_sl"],
        )
        for r in csv.DictReader(text.splitlines())
    }


INDICATORS = _indicators()


@dataclasses.dataclass
class Row:
    """One row of ``scenario_result``. ``wkb`` is a geometry in WGS 84."""

    indicator: str
    value: float | None
    entity_id: int | None = None
    attrs: dict[str, Any] = dataclasses.field(default_factory=dict)
    wkb: bytes | None = None


@dataclasses.dataclass
class Outcome:
    """What a type gives back. The worker stores it, all of it or nothing."""

    rows: list[Row]
    limits: list[dict[str, str]]
    inputs: dict[str, Any]
    excluded: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    headline: tuple[str, ...] = ()  # indicators for the row of tiles, in order
    people_to: int | None = None  # residents are told to the nearest of these, and fewer than FEW never as a number


class ScenarioType(Protocol):
    code: str
    version: str
    claim: str
    experimental: bool  # until its validation file is merged (docs/SCENARIOS.md §5)
    name_en: str
    name_sl: str
    spec_model: type[BaseModel]

    def check(self, conn: Conn, spec: Any) -> None:
        """Raise ``BadSpec`` for what only the database can tell. Leaves nothing behind."""

    def run(self, conn: Conn, spec: Any, base_time: dt.datetime) -> Outcome: ...


def limit(code: str, en: str, sl: str) -> dict[str, str]:
    return {"code": code, "en": en, "sl": sl}


def common_limits(base_time: dt.datetime, now: dt.datetime, excluded: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    """The limits of docs/SCENARIOS.md §4 that do not depend on the type."""
    out = [
        limit(
            "L-NOT-FORECAST",
            "This is a what-if computation on stated assumptions. It does not say that the event will happen or "
            "how it would unfold.",
            "To je izračun »kaj če« ob navedenih predpostavkah. Ne pove, ali se bo dogodek zgodil in kako bi potekal.",
        )
    ]
    if now - base_time > dt.timedelta(days=OLD_DAYS):
        out.append(
            limit(
                "L-REG-NOW",
                "Registers of buildings, roads and facilities are those of today, not of the chosen date.",
                "Registri stavb, cest in objektov so današnji, ne z izbranega datuma.",
            )
        )
    n = sum(int(x["n"]) for x in excluded)
    if n:
        out.append(
            limit(
                "L-EXCLUDED",
                f"Items that could not be placed and are left out: {n}. They are listed.",
                f"Elementi, ki jih ni bilo mogoče umestiti in so izpuščeni: {n}. Navedeni so v seznamu.",
            )
        )
    return out


def pop_estimate(year: int | None) -> dict[str, str]:
    """What the number of residents is, for every type that counts them."""
    return limit(
        "L-POP-ESTIMATE",
        f"Residents are an estimate: those of the {year} census, counted per square kilometre, spread over the "
        "residential area of the buildings there. They are people registered as living there, not those present: "
        "workplaces, schools, tourists and the time of day are not taken into account.",
        f"Število prebivalcev je ocena: prebivalci po popisu {year}, šteti na kvadratni kilometer, so "
        "porazdeljeni po stanovanjski površini tamkajšnjih stavb. Šteti so po prijavljenem prebivališču, ne po "
        "dejanski prisotnosti: delovna mesta, šole, turisti in ura dneva niso upoštevani.",
    )


def _shown(value: float | None, unit: str, drawn: bool, to: int | None = None) -> tuple[float | None, dict[str, Any]]:
    """The value as it may be stored, and what is said in its place when it may not."""
    if (drawn or to) and unit == "persons" and value is not None and 0 < value < FEW:
        return None, {"below": FEW}
    if to and unit == "persons" and value is not None:
        return float(to * round(value / to)), {}
    return value, {}


def headline(outcome: Outcome, drawn: bool) -> list[dict[str, Any]]:
    """The totals for the tiles, from the rows."""
    out = []
    for code in outcome.headline:
        ind = INDICATORS[code]
        if not ind.additive:
            raise ValueError(f"the rows of {code} may not be added up")
        total = round(sum(r.value or 0.0 for r in outcome.rows if r.indicator == code), 3)
        value, instead = _shown(total, ind.unit, drawn, outcome.people_to)
        out.append({"indicator": code, "unit": ind.unit, "claim": ind.claim, "value": value, **instead})
    return out


def store(conn: Conn, run_id: int, kind: ScenarioType, outcome: Outcome, drawn: bool) -> None:
    """Write the rows of a run, each with its claim."""
    rows = []
    for r in outcome.rows:
        ind = INDICATORS.get(r.indicator)
        if ind is None or kind.code not in ind.types:
            raise ValueError(f"{kind.code} may not write the indicator {r.indicator}")
        value, instead = _shown(r.value, ind.unit, drawn, outcome.people_to)
        rows.append((run_id, r.indicator, r.entity_id, value, Jsonb({**r.attrs, "claim": ind.claim, **instead}), r.wkb))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO scenario_result (scenario_run_id, indicator, entity_id, value, attrs, geom) "
            "VALUES (%s, %s, %s, %s, %s, ST_GeomFromWKB(%s::bytea, 4326))",
            rows,
        )
