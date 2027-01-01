"""The rules as data: ``rules.csv`` is the reviewable list, the table ``rule`` is its copy.

One row per rule:

  code            stable name; alerts point to it, so a code is never reused for another meaning
  class           system | data (nothing comes) | values (what comes looks wrong) | hazard
  kind            threshold | range | flatline | stale | spike | jump | gap | neighbour | scheduler (a problem
                  the scheduler found: the engine copies it from the scheduler's state file; max_age =
                  how old that file may be)
                  forecast_exceedance: the newest forecast is held against the threshold rules of the
                  same quantities (plan 13, step 17); see ``value``, ``period`` and ``least``
  level           info | warning | alarm. A threshold of level ``info`` is a line in a chart: it
                  opens no alert
  quantity        codes of ``quantities.csv`` ("|" separates alternatives), or * for every quantity
  variable        only series of this variable of their source; empty: all. Gusts and the mean wind are one quantity
  official_only   true: only series measured by the responsible authority raise an alert
  sources         restriction to these sources ("|"); empty: whoever measures the quantity
  statistic       threshold: what the value is compared as: ``mean`` over ``period``, or ``instant``
  period          threshold: averaging period the value is defined for (1h, 8h, 1d); empty: a reading.
                  flatline: the least time the equal values must span. spike: the trailing window whose
                  jumps are the measure (jump: the same). gap: the window whose missing values are counted (empty: 1d).
                  neighbour: the period of the means compared (1h). forecast_exceedance: how far ahead
                  the forecast counts
  value_from      threshold: constant (the column value), series_meta:<list>.<n>, entity_attr:<name>, or
                  gusts:<area|own>.<level>, the limits for gusts of ``gusts.csv`` (see ``gusts.py``)
  value           threshold: the number, in the unit of the quantity. stale: k (periods of silence).
                  flatline: only equal values above this count (empty: any). spike, neighbour: k, in
                  robust standard deviations. gap: the share of missing values (0.25 = a quarter).
                  jump: k, times the usual large step (99 of 100 steps of the window are smaller).
                  forecast_exceedance: the least probability that opens a warning
  value_from      threshold: ``constant``, ``series_meta:<name>.<i>`` (element i of a list in the
                  series' own metadata: a number, or ``{"name": ..., "value": ...}``) or ``entity_attr:<name>`` (an attribute of its entity)
  persist         threshold: consecutive periods that must all be above the value.
                  flatline: equal consecutive values. spike, jump: the least number of earlier jumps in the
                  window. neighbour: consecutive periods that must all stand apart; one without a value is
                  passed over
  hold            threshold on readings: the value must stay above for this long (a time span); empty:
                  one reading is enough. A short test of a probe or a spike of a second then opens nothing
  together        threshold: at least this many series of the rule must be above at the same time
                  (empty: 1). For a network that judges itself so: the radiation alarm needs three meters.
                  jump: this many series of one source must jump within an hour; the alert is then one,
                  about the source
  max_age         a value older than this says nothing about now. stale: the least time of silence
  min_coverage    threshold on a mean: share of the hours that must have a value
  against         threshold on readings, "variable:times": a value of more than so many times that variable of the same
                  station at the same time is a fault and is passed over, and so is one that has nothing beside it.
                  A gust of 120 km/h in a mean wind of 15 is no gust
  clear           threshold: how long the values must stay below before the alert ends; empty: its period, at least
                  half an hour
  hysteresis      an alert ends only below value - hysteresis: "5%" or a number in the unit; empty: 5%
  near            neighbour: how far the neighbours may be ("25km")
  least           spike, jump, neighbour: the smallest jump or difference that counts, in the quantity's unit
                  (below it a quiet series' tiny scale would make every step an outlier)
  later           jump: a value is judged when so many later ones of its series are there; empty: at once. For a source
                  whose newest value comes before it is complete
  label_en, label_sl, basis, basis_url, note

A series is compared only with thresholds of its own averaging period (see ``evaluate.how``).

    read()        the rows of the file, checked
    sync(conn)    file -> table: new and changed rules are written; a rule that left the file is
                  switched off, never deleted
    load(conn)    the rules that are switched on, with their ids
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import logging
import re
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

TABLE = Path(__file__).with_name("rules.csv")
log = logging.getLogger("soca_fm.rules")
COLUMNS = (
    "code", "class", "kind", "level", "quantity", "official_only", "sources", "statistic", "period", "value",
    "value_from", "persist", "hold", "together", "max_age", "min_coverage", "hysteresis", "near", "least", "later", "variable", "against", "clear",
    "label_en", "label_sl",
    "basis", "basis_url", "note",
)  # fmt: skip
CLASSES = ("system", "data", "values", "hazard")
ON_VALUES = ("range", "flatline", "spike", "jump", "neighbour")  # kinds of the class ``values``
KINDS = (
    "threshold",
    "range",
    "flatline",
    "stale",
    "spike",
    "jump",
    "gap",
    "neighbour",
    "scheduler",
    "forecast_exceedance",
)
LEVELS = {"info": 1, "warning": 2, "alarm": 3}
PERIODS = {"": None, "1h": dt.timedelta(hours=1), "8h": dt.timedelta(hours=8), "1d": dt.timedelta(days=1)}
DEFAULT_HYSTERESIS = "5%"
_SPAN = re.compile(r"^(\d+(?:\.\d+)?)(min|h|d)$")
_UNIT = {"min": dt.timedelta(minutes=1), "h": dt.timedelta(hours=1), "d": dt.timedelta(days=1)}
_FROM = re.compile(r"^(constant|series_meta:\w+\.\d+|entity_attr:\w+|gusts:(area|own)\.(warning|alarm))$")
_AMOUNT = re.compile(r"^\d+(\.\d+)?%?$")
_AGAINST = re.compile(r"^(\w+):(\d+(?:\.\d+)?)$")
_KM = re.compile(r"^(\d+(?:\.\d+)?)km$")


def span(text: str) -> dt.timedelta | None:
    """'30min', '6h', '1d' as a time; empty as None."""
    if not text:
        return None
    m = _SPAN.match(text)
    if not m:
        raise ValueError(f"not a time span: {text!r} (write 30min, 6h or 1d)")
    return float(m.group(1)) * _UNIT[m.group(2)]


@dataclasses.dataclass(frozen=True)
class Rule:
    code: str
    cls: str
    kind: str
    level: str
    quantities: tuple[str, ...]  # ("*",): every quantity
    official_only: bool
    sources: tuple[str, ...]  # (): every source
    statistic: str
    period: str  # as written: '', '1h', '8h', '1d', or a span for a flatline
    value: float | None
    value_from: str
    persist: int
    max_age: dt.timedelta | None
    min_coverage: float
    hysteresis: str
    label_en: str
    label_sl: str
    basis: str
    basis_url: str
    note: str = ""
    hold: dt.timedelta | None = None
    together: int = 1
    near_km: float | None = None
    least: float | None = None
    later: int = 0
    variable: str = ""
    against: tuple[str, float] | None = None  # the variable beside it, and how many times it a value may be
    clear: dt.timedelta | None = None
    rule_id: int | None = None

    @property
    def family(self) -> str:
        """Rules of one family are steps of one ladder: of their alerts on a subject the highest counts."""
        return f"{self.kind}:{'|'.join(self.quantities)}"

    @property
    def rank(self) -> tuple[int, int, float]:
        """Order inside a family: by level, then by the place in the series' own list, then by value."""
        m = re.search(r"\.(\d+)$", self.value_from)
        return (LEVELS[self.level], int(m.group(1)) if m else 0, self.value or 0.0)

    @property
    def alerts(self) -> bool:
        """Whether the rule opens alerts at all (a threshold of level info only draws a line)."""
        return not (self.kind == "threshold" and self.level == "info")

    def below(self, value: float) -> float:
        """Where an alert on a threshold of ``value`` may end."""
        h = self.hysteresis or DEFAULT_HYSTERESIS
        return value - (abs(value) * float(h[:-1]) / 100 if h.endswith("%") else float(h))

    def selector(self) -> dict[str, Any]:
        return {"quantity": list(self.quantities), "official_only": self.official_only, "sources": list(self.sources),
                **({"variable": self.variable} if self.variable else {})}  # fmt: skip

    def params(self) -> dict[str, Any]:
        return {
            "statistic": self.statistic,
            "period": self.period,
            "value": self.value,
            "value_from": self.value_from,
            "persist": self.persist,
            "hold": _written(self.hold),
            "together": self.together,
            "max_age": _written(self.max_age),
            "min_coverage": self.min_coverage,
            "hysteresis": self.hysteresis,
            "family": self.family,
            "note": self.note,
            **({"near_km": self.near_km} if self.near_km is not None else {}),
            **({"least": self.least} if self.least is not None else {}),
            **({"later": self.later} if self.later else {}),
            **({"against": f"{self.against[0]}:{self.against[1]:g}"} if self.against else {}),
            **({"clear": _written(self.clear)} if self.clear else {}),
        }


def _written(t: dt.timedelta | None) -> str:
    if t is None:
        return ""
    minutes = t.total_seconds() / 60
    return f"{minutes / 60:g}h" if minutes % 60 == 0 else f"{minutes:g}min"


def _rule(r: dict[str, str]) -> Rule:
    code = r["code"]

    def need(ok: bool, what: str) -> None:
        if not ok:
            raise ValueError(f"rules.csv, {code or '(no code)'}: {what}")

    need(bool(re.match(r"^[a-z][a-z0-9_]*$", code)), "the code is lower-case letters, digits and _")
    need(r["class"] in CLASSES, f"class {r['class']!r}")
    need(r["kind"] in KINDS, f"kind {r['kind']!r}")
    need(r["level"] in LEVELS, f"level {r['level']!r}")
    need(r["official_only"] in ("true", "false"), "official_only is true or false")
    need(bool(r["quantity"]), "no quantity (write * for all)")
    need(bool(r["label_en"] and r["label_sl"] and r["basis"]), "label_en, label_sl and basis are needed")
    need(not r["hysteresis"] or bool(_AMOUNT.match(r["hysteresis"])), f"hysteresis {r['hysteresis']!r}")
    kind = r["kind"]
    value = float(r["value"]) if r["value"] else None
    persist = int(r["persist"]) if r["persist"] else 1
    max_age = span(r["max_age"])
    hold = span(r["hold"])
    together = int(r["together"]) if r["together"] else 1
    need(kind == "threshold" or hold is None, "hold belongs to thresholds")
    need(kind in ("threshold", "jump") or together == 1, "together belongs to thresholds and jumps")
    need(hold is None or not r["period"], "hold is for readings: a mean has its period and persist")
    need(together >= 1, "together is at least 1")
    near = _KM.match(r["near"])
    need(not r["near"] or near is not None, f"near {r['near']!r} (write 25km)")
    need(bool(r["near"]) == (kind == "neighbour"), "near belongs to neighbour rules, and they need it")
    least = float(r["least"]) if r["least"] else None
    need(
        least is None or kind in ("spike", "jump", "neighbour", "forecast_exceedance"),
        "least belongs to spike, jump, neighbour and forecast_exceedance rules",
    )
    later = int(r["later"]) if r["later"] else 0
    need(later >= 0 and (kind == "jump" or not later), "later belongs to jumps, and is not negative")
    against, clear = _AGAINST.match(r["against"]), span(r["clear"])
    need(not r["against"] or against is not None, f"against {r['against']!r} (write variable:6)")
    need(against is None or (kind == "threshold" and not r["period"]), "against belongs to thresholds on readings")
    need(clear is None or kind == "threshold", "clear belongs to thresholds")
    if kind == "threshold":
        need(r["class"] == "hazard", "a threshold is a hazard rule")
        need(r["period"] in PERIODS, f"period {r['period']!r}")
        need(r["statistic"] == ("mean" if r["period"] else "instant"), "statistic: mean with a period, instant without")
        need(bool(_FROM.match(r["value_from"])), f"value_from {r['value_from']!r}")
        need((value is not None) == (r["value_from"] == "constant"), "a value, or where it comes from: one of the two")
        need(max_age is not None and persist >= 1, "max_age and persist are needed")
        need(
            bool(r["basis_url"]) or (r["level"] == "info" and r["value_from"].startswith("series_meta:")),
            "a hazard rule names where its number is published (basis_url)",
        )
        need("*" not in r["quantity"], "a threshold names its quantities")
    elif kind == "forecast_exceedance":
        need(r["class"] == "hazard" and r["level"] == "warning", "a forecast is a hazard rule of level warning")
        need(value is not None and 0 < value < 1, "value is a probability, between 0 and 1")
        need(
            max_age is not None and bool(r["period"]) and span(r["period"]) is not None, "max_age and period are needed"
        )
        need("*" not in r["quantity"], "a forecast rule names its quantities")
    elif kind == "scheduler":
        need(r["class"] == "system", "scheduler is a system rule")
        need(max_age is not None and r["level"] != "info", "max_age is needed, and a level that alerts")
    else:
        cls = "values" if kind in ON_VALUES else "data"
        need(r["class"] == cls, f"{kind} is a rule of class {cls}")
        need(max_age is not None, "max_age is needed")
        if kind == "flatline":
            need(persist >= 3 and span(r["period"]) is not None, "persist (at least 3) and period are needed")
        if kind == "stale":
            need(value is not None and value > 0, "value (k) is needed")
            need(bool(r["sources"]), "a stale rule names the sources that publish current data")
        if kind in ("spike", "jump", "neighbour"):
            need(value is not None and value > 0 and least is not None, "value (k) and least are needed")
            need("*" not in r["quantity"], f"a {kind} rule names its quantities")
        if kind in ("spike", "jump"):
            need(span(r["period"]) is not None and persist >= 6, "period (the window) and persist (at least 6)")
        if kind == "neighbour":
            need(r["period"] == "1h" and persist >= 1, "period 1h, and persist")
        if kind == "gap":
            need(value is not None and 0 < value < 1, "value is the share of missing values, between 0 and 1")
            need(not r["period"] or span(r["period"]) is not None, f"period {r['period']!r}")
    return Rule(
        code=code,
        cls=r["class"],
        kind=kind,
        level=r["level"],
        quantities=tuple(r["quantity"].split("|")),
        official_only=r["official_only"] == "true",
        sources=tuple(s for s in r["sources"].split("|") if s),
        statistic=r["statistic"],
        period=r["period"],
        value=value,
        value_from=r["value_from"],
        persist=persist,
        max_age=max_age,
        min_coverage=float(r["min_coverage"]) if r["min_coverage"] else 0.0,
        hysteresis=r["hysteresis"],
        label_en=r["label_en"],
        label_sl=r["label_sl"],
        basis=r["basis"],
        basis_url=r["basis_url"],
        note=r["note"],
        hold=hold,
        together=together,
        near_km=float(near.group(1)) if near else None,
        least=least,
        later=later,
        variable=r["variable"],
        against=(against[1], float(against[2])) if against else None,
        clear=clear,
    )


def read(path: Path | None = None) -> list[Rule]:
    """The rules of the file. Raises ValueError, naming the row, for anything that cannot be meant."""
    with (path or TABLE).open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"rules.csv: the columns are {', '.join(COLUMNS)}")
        rules = [_rule({k: (v or "").strip() for k, v in r.items()}) for r in reader]
    codes = [r.code for r in rules]
    twice = sorted({c for c in codes if codes.count(c) > 1})
    if twice:
        raise ValueError(f"rules.csv: a code is used twice: {', '.join(twice)}")
    return rules


_UPSERT = """
INSERT INTO rule (code, class, kind, level, selector, params, label_en, label_sl, basis, basis_url, enabled)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)
ON CONFLICT (code) DO UPDATE SET
  class = EXCLUDED.class, kind = EXCLUDED.kind, level = EXCLUDED.level, selector = EXCLUDED.selector,
  params = EXCLUDED.params, label_en = EXCLUDED.label_en, label_sl = EXCLUDED.label_sl, basis = EXCLUDED.basis,
  basis_url = EXCLUDED.basis_url, enabled = true
WHERE (rule.class, rule.kind, rule.level, rule.selector, rule.params, rule.label_en, rule.label_sl, rule.basis,
       rule.basis_url, rule.enabled)
  IS DISTINCT FROM (EXCLUDED.class, EXCLUDED.kind, EXCLUDED.level, EXCLUDED.selector, EXCLUDED.params,
       EXCLUDED.label_en, EXCLUDED.label_sl, EXCLUDED.basis, EXCLUDED.basis_url, true)
"""
# Only what this file once wrote: rules of other kinds (the scheduler's own) are not its to switch off.
_DISABLE = "UPDATE rule SET enabled = false WHERE enabled AND kind = ANY(%s) AND NOT (code = ANY(%s))"


def sync(conn: psycopg.Connection[Any], path: Path | None = None) -> dict[str, int]:
    """Write the file into ``rule``. Returns how many rows were written (new or changed) and switched off."""
    rules = read(path)
    written = 0
    for r in rules:
        written += conn.execute(
            _UPSERT,
            [r.code, r.cls, r.kind, r.level, Jsonb(r.selector()), Jsonb(r.params()), r.label_en, r.label_sl, r.basis, r.basis_url or None],
        ).rowcount  # fmt: skip
    disabled = conn.execute(_DISABLE, [list(KINDS), [r.code for r in rules]]).rowcount
    from soca_fm.registry import sources  # the engine's own source: its events (threshold exceedances) need one

    from .alerts import EVENT_SOURCE

    sources.ensure(conn, EVENT_SOURCE)
    return {"rules": len(rules), "written": written, "disabled": disabled}


_LOAD = """
SELECT rule_id, code, class, kind, level, selector, params, label_en, label_sl, basis, basis_url
  FROM rule WHERE enabled AND kind = ANY(%s) ORDER BY rule_id
"""


def load(conn: psycopg.Connection[Any]) -> list[Rule]:
    """The rules that are switched on, as the table has them. A row this module cannot read (one that
    something else wrote) is left out with a warning: one odd row must not stop every rule."""
    out = []
    for rule_id, code, cls, kind, level, sel, par, label_en, label_sl, basis, basis_url in conn.execute(
        _LOAD, [list(KINDS)]
    ):
        try:
            out.append(_loaded(rule_id, code, cls, kind, level, sel, par, label_en, label_sl, basis, basis_url))
        except (KeyError, TypeError, ValueError) as e:
            log.warning("rule %s (%s) cannot be read from the table, left out: %s", code, rule_id, e)
    return out


def _loaded(
    rule_id: int, code: str, cls: str, kind: str, level: str, sel: Any, par: Any,
    label_en: str | None, label_sl: str | None, basis: str | None, basis_url: str | None,
) -> Rule:  # fmt: skip
    return Rule(
        code=code,
        cls=cls,
        kind=kind,
        level=level,
        quantities=tuple(sel["quantity"]),
        official_only=bool(sel["official_only"]),
        sources=tuple(sel["sources"]),
        statistic=par["statistic"],
        period=par["period"],
        value=par["value"],
        value_from=par["value_from"],
        persist=int(par["persist"]),
        max_age=span(par["max_age"]),
        min_coverage=float(par["min_coverage"]),
        hysteresis=par["hysteresis"],
        label_en=label_en or "",
        label_sl=label_sl or "",
        basis=basis or "",
        basis_url=basis_url or "",
        note=par.get("note", ""),
        hold=span(par.get("hold") or ""),
        together=int(par.get("together") or 1),
        near_km=par.get("near_km"),
        least=par.get("least"),
        later=int(par.get("later") or 0),
        variable=sel.get("variable") or "",
        against=(beside[1], float(beside[2])) if (beside := _AGAINST.match(par.get("against") or "")) else None,
        clear=span(par.get("clear") or ""),
        rule_id=rule_id,
    )
