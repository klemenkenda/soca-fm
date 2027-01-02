"""The rules engine: one pass over the series that have new values, and the service that repeats it.

A pass (``run_pass``) does, in this order:

1. data rules: ``range`` and ``stale`` from ``series_latest`` alone (one statement each, whatever
   the number of series), ``flatline``, ``spike`` and ``jump`` from the newest values of the series that
   changed; ``gap`` and ``neighbour`` from a day's counts and hourly means, every ``SLOW_EVERY``;
2. hazard rules, family by family: the values of the series that changed are read in one statement
   per family, judged (``evaluate``), and the alerts brought up to date (``alerts``).

A series with an open ``range`` or ``flatline`` alert takes no part in step 2: a broken sensor must
not announce a flood. Its hazard alerts that began inside the suspect values end at once; older ones
wait, marked, like any alert without fresh values.

3. forecasts, every ``SLOW_EVERY``: the newest forecast of each series against the same thresholds
   (``_forecast``). Such an alert is no measurement: it is no event, no CAP message, and nobody is
   notified of it.

When a share of a source's series falls silent together, that is one alert about the source
(subject ``source:<name>``), and no new alerts about its series.

Every time in a pass comes from ``now`` and from the data, so a replay (``replay.py``) is the same
code with another ``now``. The service reads the clock of the database, never of this machine.
"""

from __future__ import annotations

import collections
import dataclasses
import datetime as dt
import logging
import time
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from soca_fm import admins_only
from soca_fm.config import get_settings
from soca_fm.ingest import common as ingest
from soca_fm.jobs import common as scheduler
from soca_fm.store import flags

from . import alerts, evaluate, gusts, table
from .alerts import Subject
from .evaluate import Samples, Series
from .table import Rule

LOCAL = ZoneInfo("Europe/Ljubljana")

log = logging.getLogger("soca_fm.rules")

CHANNEL = "obs_loaded"
POLL_S = 60.0  # a pass at least this often, also when nothing was loaded
SETTLE_S = 2.0  # after a notice: files come in bursts
# The loader stamps ``updated_at`` when its transaction begins and shows it when it ends: a pass
# looks this far behind the previous one, so that nothing falls between two passes.
OVERLAP = dt.timedelta(minutes=5)
SUSPECT_KINDS = ("range", "flatline", "spike")
# values a source sends in place of a value it does not have, by source: they are no value, so not out of
# range either (D-111). The fuel stations of goriva.si send a price of 0.001 for a fuel they do not sell
PLACEHOLDERS: dict[str, tuple[float, ...]] = {"goriva": (0.001,)}
_NOT_PLACEHOLDER = (
    " AND ".join(
        f"NOT (so.name = '{name}' AND l.value = ANY(ARRAY[{', '.join(map(repr, values))}]::float8[]))"
        for name, values in PLACEHOLDERS.items()
    )
    or "true"
)
SOURCE_SHARE = 0.2  # of a source's live series silent together: the source is silent, not they
SOURCE_LEAST = 10
NEIGHBOUR_BACK = pd.Timedelta(days=2)  # the rule neighbour looks back its hours in a row and this, for late data
SLOW_EVERY = pd.Timedelta(minutes=15)  # gap and neighbour read a day of values: not at every pass

Conn = psycopg.Connection[Any]


@dataclasses.dataclass
class Stats:
    started: dt.datetime  # the database's clock when the pass began: ``since`` of the next one
    now: pd.Timestamp
    n: collections.Counter[str] = dataclasses.field(default_factory=collections.Counter)

    def add(self, rule: Rule, done: alerts.Done) -> None:
        for what, k in (("opened", len(done.opened)), ("closed", len(done.closed)), ("past", done.past)):
            if k:
                self.n[what] += k
                self.n[f"{what}:{rule.code}"] += k
        self.n["updated"] += done.updated


# ------------------------------------------------------------------ what the registry knows
_CATALOGUE = """
SELECT s.series_id, s.key, so.name AS source, s.variable, q.code AS quantity, q.name_en AS quantity_name, s.unit,
       q.unit AS quantity_unit, s.official, s.statistic, s.period, s.time_label,
       s.meta->>'statistic_detail' AS detail,
       coalesce((s.meta->>'valid_min')::float8, q.valid_min) AS valid_min,
       coalesce((s.meta->>'valid_max')::float8, q.valid_max) AS valid_max,
       s.entity_id, e.name AS place, s.meta->>'name' AS label,
       CASE WHEN q.code = ANY(%(meta)s) THEN s.meta->'raw' END AS meta,
       CASE WHEN q.code = ANY(%(attrs)s) THEN e.attrs END AS attrs
  FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id)
  LEFT JOIN entity e USING (entity_id)
 WHERE q.code = ANY(%(quantities)s) AND s.backend = 'db'
   AND (%(ids)s::int[] IS NULL OR s.entity_id IN (SELECT entity_id FROM series WHERE series_id = ANY(%(ids)s)))
"""


def catalogue(conn: Conn, rules: list[Rule], ids: list[int] | None = None) -> dict[int, Series]:
    """The series of the quantities that threshold and flatline rules name. ``ids``: only these
    (their stations' other series are read too, for what a station says once for all of them)."""
    # a rule that only draws a line opens nothing: its quantities are read where somebody asks for single series
    named = [r for r in rules if r.kind in ("threshold", "flatline", "spike", "jump") and (r.alerts or ids is not None)]
    quantities = sorted({q for r in named for q in r.quantities if q != "*"})
    want = {kind: sorted({q for r in named if r.value_from.startswith(kind) for q in r.quantities})
            for kind in ("series_meta", "entity_attr")}  # fmt: skip
    out = {}
    with conn.cursor(row_factory=dict_row) as cur:
        args = {"quantities": quantities, "meta": want["series_meta"], "attrs": want["entity_attr"], "ids": ids}
        for r in cur.execute(_CATALOGUE, args):
            r["meta"], r["attrs"] = r["meta"] or {}, r["attrs"] or {}
            out[r["series_id"]] = Series(**r)
    # What a station publishes with one series of a quantity holds for its other series of that
    # quantity: the high-water levels of the live feed for the same gauge in the archive.
    names = {r.value_from.split(":")[1].split(".")[0] for r in named if r.value_from.startswith("series_meta:")}
    for name in names:
        said: dict[tuple[int | None, str], Any] = {
            (s.entity_id, s.quantity): s.meta[name] for s in out.values() if s.entity_id and name in s.meta
        }
        for sid, s in out.items():
            if name not in s.meta and (s.entity_id, s.quantity) in said:
                out[sid] = dataclasses.replace(s, meta={**s.meta, name: said[s.entity_id, s.quantity]})
    return out if ids is None else {i: s for i, s in out.items() if i in ids}


def hazard_marks(conn: Conn, ids: list[int]) -> dict[int, list[float]]:
    """{series: the numbers of its hazard thresholds that open alerts, the lowest first}, for many series at once."""
    if not ids:
        return {}
    rules = [r for r in table.load(conn) if r.kind == "threshold"]
    found = catalogue(conn, rules, ids)
    return {
        i: sorted(r["value"] for r in _limits(rules, s, "en") if r["class"] == "hazard" and r["level"] != "info")
        for i, s in found.items()
    }


def series_rules(conn: Conn, series_id: int, lang: str = "en") -> list[dict[str, Any]]:
    """The thresholds that hold for one series, each with its number and what it is compared with,
    in words of ``lang``: what a chart draws as its lines (plan 11, step 17). ``alerts`` is False for a
    line that opens no alert here: a limit of level ``info``, or a rule for official measurements on a
    series that is not one (a citizen's sensor is compared with the same limits, and alarms nobody)."""
    rules = [r for r in table.load(conn) if r.kind == "threshold"]
    series = catalogue(conn, rules, [series_id]).get(series_id)
    return [] if series is None else _limits(rules, series, lang)


def _limits(rules: list[Rule], series: Series, lang: str) -> list[dict[str, Any]]:
    out = []
    for rule in sorted(rules, key=lambda r: r.rank):
        value = evaluate.threshold_of(rule, series)
        if value is None or not evaluate.applies(rule, series) or evaluate.how(rule, series) is None:
            continue
        label, own = rule.label_sl if lang == "sl" else rule.label_en, evaluate.name_of(rule, series)
        out.append(
            {
                "rule": rule.code,
                "class": rule.cls,
                "level": rule.level,
                "alerts": rule.alerts and evaluate.may_alert(rule, series),
                "value": value,
                "unit": series.quantity_unit or series.unit,
                "label": f"{own} ({label})" if own else label,
                "compared": evaluate.describe(rule, lang),
                "basis": rule.basis,
                "basis_url": rule.basis_url or None,
            }
        )
    return out


_UPDATED = "SELECT series_id FROM series_latest WHERE updated_at > %s"
_OBS = """
SELECT series_id, ts, value FROM obs
 WHERE series_id = ANY(%s) AND ts > %s AND ts <= %s AND value IS NOT NULL AND NOT (flag = ANY(%s))
 ORDER BY series_id, ts
"""
_SUSPECT = """
SELECT a.series_id, a.alert_id, a.opened_at, a.evidence->>'run_start' AS run_start
  FROM alert a JOIN rule r USING (rule_id)
 WHERE a.state <> 'closed' AND a.class = 'values' AND r.kind = ANY(%s) AND a.series_id IS NOT NULL
"""


def values(
    conn: Conn, ids: list[int], back: pd.Timedelta, now: pd.Timestamp, ahead: pd.Timedelta = evaluate.HOUR
) -> dict[int, pd.DataFrame]:
    """{series id: ts, value} of the unmasked values of the last ``back``, in one statement."""
    if not ids:
        return {}
    lo, hi = (now - back).to_pydatetime(), (now + ahead).to_pydatetime()
    rows = conn.execute(_OBS, [ids, lo, hi, list(flags.MASKING)]).fetchall()
    df = pd.DataFrame(rows, columns=["series_id", "ts", "value"])
    if df.empty:
        return {}
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return {int(k): g[["ts", "value"]] for k, g in df.groupby("series_id", sort=False)}


def _empty() -> pd.DataFrame:
    return pd.DataFrame({"ts": pd.Series([], dtype="datetime64[us, UTC]"), "value": pd.Series([], dtype=float)})


def _subject(series: Series, title: str, text: str = "") -> Subject:
    return Subject(f"series:{series.series_id}", title, text, series.series_id, series.entity_id)


# ------------------------------------------------------------------ the pass
@dataclasses.dataclass
class History:
    """A pass over the past (a replay): the registry and the rules are read once for all passes, the
    series that changed are those with values since the pass before, and no value is seen early.
    ``range`` and ``stale`` are left out: they are judged from the newest value there is today."""

    rules: list[Rule]
    cat: dict[int, Series]
    changed: set[int] | None = None  # None: everything
    slow: dict[int, pd.Timestamp] = dataclasses.field(default_factory=dict)  # rule id: its last slow pass


def run_pass(
    conn: Conn,
    now: pd.Timestamp | None = None,
    since: dt.datetime | None = None,
    notify: bool = True,
    history: History | None = None,
    slow: dict[int, pd.Timestamp] | None = None,
) -> Stats:
    """Judge what changed after ``since`` (None: everything) as of ``now`` (None: the database's clock).
    ``slow``: when each slow rule (gap, neighbour) last ran, kept by the caller between passes; None:
    they run at this pass."""
    started = conn.execute("SELECT now()").fetchone()[0]  # type: ignore[index]
    now = pd.Timestamp(started if now is None else now).tz_convert("UTC")
    stats = Stats(started=started, now=now)
    if history is not None:
        rules, cat, changed, notify = history.rules, history.cat, history.changed, False
        ahead = pd.Timedelta(0)
    else:
        rules = [r for r in table.load(conn) if r.alerts]
        cat = catalogue(conn, rules)
        changed = None if since is None else {r[0] for r in conn.execute(_UPDATED, [since])}
        ahead = evaluate.HOUR
    stats.n["series_changed"] = len(cat) if changed is None else len(changed)
    open_ = alerts.open_alerts(conn, rules)  # read once: ``alerts.apply`` reads again under its lock

    if history is None:
        _scheduler(conn, [r for r in rules if r.kind == "scheduler"], open_, now, stats)
    for rule in rules:
        if rule.kind == "range" and history is None:
            _range(conn, rule, now, stats, notify)
        elif rule.kind == "stale" and history is None:
            _stale(conn, rule, now, stats, notify)
        elif rule.kind == "flatline":
            _flatline(conn, rule, cat, changed, open_, now, ahead, stats, notify)
        elif rule.kind == "spike":
            _spike(conn, rule, cat, changed, open_, now, ahead, stats, notify)
        elif rule.kind in ("gap", "neighbour") and _due(rule, now, history.slow if history else slow):
            (_gap if rule.kind == "gap" else _neighbour)(conn, rule, now, stats, notify)

    _jumps(conn, [r for r in rules if r.kind == "jump"], cat, changed, open_, now, ahead, stats, notify)
    suspect = {r[0]: r[1:] for r in conn.execute(_SUSPECT, [list(SUSPECT_KINDS)])}
    families: dict[str, list[Rule]] = {}
    for rule in rules:
        if rule.kind == "threshold":
            families.setdefault(rule.family, []).append(rule)
    for family in families.values():
        _thresholds(conn, family, cat, changed, suspect, open_, now, ahead, stats, notify)
    if history is None:
        measured = [r for r in rules if r.kind == "threshold"]
        for rule in rules:
            if rule.kind == "forecast_exceedance" and _due(rule, now, slow):
                _forecast(conn, rule, measured, cat, set(suspect), now, stats)
    return stats


_RUN = """
SELECT r.run_id, r.issue_time FROM forecast_run r JOIN model m USING (model_id)
 WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND m.name = %s AND r.inputs->'groups' ? %s
   AND r.issue_time > %s AND r.issue_time <= %s AND NOT r.inputs ? 'thinned'
 ORDER BY r.issue_time DESC LIMIT 1
"""
_AHEAD = """
SELECT series_id, valid_ts, q, value FROM forecast_value
 WHERE run_id = %s AND series_id = ANY(%s) AND q > 0 AND value IS NOT NULL AND valid_ts >= %s AND valid_ts <= %s
"""
_SKILL = """
SELECT s.series_id, 1 - sum(s.mae * s.n) / nullif(sum(s.mae_ref * s.n), 0)
  FROM forecast_score s JOIN model m USING (model_id)
 WHERE m.name = %s AND s.series_id = ANY(%s) AND s.origin = 'backtest' AND s.n > 0 GROUP BY 1
"""


def _forecast(
    conn: Conn,
    rule: Rule,
    measured: list[Rule],
    cat: dict[int, Series],
    suspect: set[int],
    now: pd.Timestamp,
    stats: Stats,
) -> None:
    """Warnings from forecasts: per series one alert, about the highest threshold that the newest run of
    the model shown for it passes with at least the rule's probability. A threshold whose measured alert is
    open, and those below it, are no news. The alert's times are those of the runs; when it is expected
    stands in ``evidence.expected``. A group whose live forecasts did worse than the reference is switched off:
    its open warnings end and none opens (``serve.worse_than_reference``)."""
    try:
        from soca_fm.forecast import serve, targets
    except ImportError:  # the extra "forecast" is not installed on this machine
        stats.n["forecast_unavailable"] += 1
        return
    assert rule.value is not None and rule.max_age is not None
    t = targets.load()
    of_group: dict[str, list[int]] = {}
    for sid, group in serve.membership(conn).items():
        if sid in cat and sid not in suspect and evaluate.applies(rule, cat[sid]):
            of_group.setdefault(group, []).append(sid)
    open_ = alerts.open_alerts(conn, [rule])
    passed: dict[int, tuple[int, int, float]] = {}  # series: rank of the highest threshold it is above now
    taken: dict[int, int] = {}  # ... and that alert
    ranks = {r.rule_id: r.rank for r in measured}
    for (rule_id, _), there in alerts.open_alerts(conn, measured).items():
        sid = there["series_id"]
        if sid is not None and (sid not in passed or ranks[rule_id] > passed[sid]):
            passed[sid], taken[sid] = ranks[rule_id], there["alert_id"]
    seen = set()
    worse = serve.worse_than_reference(conn, t, now.to_pydatetime())
    for name, ids in of_group.items():
        if name in worse:  # it did worse than the naive forecast lately: it warns of nothing until that is over
            stats.n["forecast_switched_off"] += 1
            for sid in ids:
                row = open_.get((rule.rule_id or 0, f"series:{sid}"))
                seen.add(f"series:{sid}")
                if row is not None and alerts.close(conn, row["alert_id"], now, "forecast worse than naive", False):
                    alerts.note(conn, row["alert_id"], {"live_skill": round(worse[name], 3)})
                    stats.n["closed"] += 1
            continue
        g = t.groups[name]
        model = serve.shown_model(g, t)
        run = conn.execute(_RUN, [model, name, (now - rule.max_age).to_pydatetime(), now.to_pydatetime()]).fetchone()
        if run is None:
            continue
        issued = pd.Timestamp(run[1]).tz_convert("UTC")
        ladder = {
            sid: sorted(
                (r for r in measured if r.alerts and evaluate.applies(r, cat[sid]) and evaluate.may_alert(r, cat[sid])
                 and evaluate.threshold_of(r, cat[sid]) is not None),
                key=lambda r: r.rank, reverse=True,
            )
            for sid in ids
        }  # fmt: skip
        ids = [sid for sid in ids if ladder[sid]]
        end = issued + evaluate._span(rule.period)
        rows = conn.execute(_AHEAD, [run[0], ids, issued.to_pydatetime(), end.to_pydatetime()]).fetchall()
        if not rows:
            continue
        df = pd.DataFrame(rows, columns=["series_id", "ts", "q", "value"])
        df["ts"], df["q"] = pd.to_datetime(df["ts"], utc=True), df["q"] / 1000
        skill = {sid: float(v) for sid, v in conn.execute(_SKILL, [model, ids]) if v is not None}
        # the hours before the forecast count in a mean of a day or of three days on end
        means = [r for sid in ids for r in ladder[sid] if table.PERIODS[r.period] is not None]
        back = max((pd.Timedelta(table.PERIODS[r.period]) * (r.persist + 1) for r in means), default=None)
        past = {} if back is None else values(conn, ids, now - issued + back, now)
        for sid, part in df.groupby("series_id"):
            sid = int(sid)
            series, subject = cat[sid], f"series:{sid}"
            row = open_.get((rule.rule_id or 0, subject))
            seen.add(subject)
            stats.n["forecast_judged"] += 1
            left = [r for r in ladder[sid] if sid not in passed or r.rank > passed[sid]]
            if not left:  # what was expected is measured
                if row is not None and alerts.close(conn, row["alert_id"], now, "measured", False):
                    alerts.note(conn, row["alert_id"], {"measured_alert": taken[sid]})
                    stats.n["closed"] += 1
                continue
            ahead = part.pivot(index="ts", columns="q", values="value")
            found = [(r, x) for r in left
                     if (x := evaluate.expected(past.get(sid, _empty()), ahead, r, series, now, rule.value)) is not None]  # fmt: skip
            if not found:
                continue
            good = sid not in skill or rule.least is None or skill[sid] >= rule.least
            top = next(((r, x) for r, x in found if x.p >= rule.value), None)
            about, x = top or max(found, key=lambda f: f[1].p)
            s = Samples(last_t=issued, fresh_for=pd.Timedelta(rule.max_age), clear_reason="no longer expected")
            told = {
                "threshold": x.threshold,
                "expected": {
                    "rule": about.code, "label_en": about.label_en, "label_sl": about.label_sl, "level": about.level,
                    "from": x.first.isoformat(), "peak": x.peak, "peak_ts": x.peak_ts.isoformat(),
                    "probability": round(x.p, 3), "issued": issued.isoformat(), "model": model, "group": name,
                    "skill": round(skill[sid], 3) if sid in skill else None,
                },
            }  # fmt: skip
            s.evidence = told
            s.add(
                issued,
                x.peak,
                good and top is not None,
                not good or all(f.p < rule.below(rule.value) for _, f in found),
            )
            unit = series.quantity_unit or series.unit or ""
            who = _subject(
                series,
                f"{series.name}: {series.quantity_name} expected above the {about.label_en}",
                f"A forecast, not a measurement: above {x.threshold:g} {unit} with a probability of {100 * x.p:.0f} % "
                f"from {x.first:%Y-%m-%d %H:%M} UTC (model {model}).",
            )
            if alerts.worth_a_look(row, s, now):
                stats.add(rule, alerts.apply(conn, rule, who, s, now, None, False))
            if row is not None and (top is not None or not s.below[-1]):
                alerts.renew(conn, row["alert_id"], who, told)  # a newer run says another time, or another level
    _ended_for_want(conn, rule, open_, seen, now, stats, False)


def _label_lag(cat: dict[int, Series], ids: set[int]) -> pd.Timedelta:
    """The longest time by which a time stamp of these series runs ahead of the end of its period."""
    return max((evaluate.known_after(cat[i]) for i in ids if i in cat), default=pd.Timedelta(0))


def _todo(
    rule_ids: set[int], open_: dict[tuple[int, str], dict[str, Any]], named: set[int], changed: set[int] | None
) -> set[int]:
    """The series to judge: those that changed, and those with an open alert (time alone can end it)."""
    waiting = {row["series_id"] for (rule_id, _), row in open_.items() if rule_id in rule_ids and row["series_id"]}
    return (named if changed is None else named & changed) | waiting


def _beside(
    conn: Conn,
    family: list[Rule],
    cat: dict[int, Series],
    todo: set[int],
    back: pd.Timedelta,
    now: pd.Timestamp,
    ahead: pd.Timedelta,
) -> dict[tuple[int, str], pd.DataFrame]:
    """{(series, variable): values of that variable at the same station}, for the rules that check a value ``against``
    another one of its station and source."""
    want = {
        (sid, r.against[0])
        for sid in todo & cat.keys()
        for r in family
        if r.against is not None and evaluate.applies(r, cat[sid]) and evaluate.may_alert(r, cat[sid])
    }
    if not want:
        return {}
    at = {(s.entity_id, s.source, s.variable): i for i, s in cat.items()}
    found = {(sid, v): at.get((cat[sid].entity_id, cat[sid].source, v)) for sid, v in want}
    frames = values(conn, sorted({i for i in found.values() if i is not None}), back, now, ahead)
    return {k: frames[i] for k, i in found.items() if i is not None and i in frames}


def _thresholds(
    conn: Conn,
    family: list[Rule],
    cat: dict[int, Series],
    changed: set[int] | None,
    suspect: dict[int, tuple[Any, ...]],
    open_: dict[tuple[int, str], dict[str, Any]],
    now: pd.Timestamp,
    ahead: pd.Timedelta,
    stats: Stats,
    notify: bool,
) -> None:
    family = sorted(family, key=lambda r: r.rank, reverse=True)  # the top step first: the lower ones open silently
    by_id = {r.rule_id: r for r in family if r.rule_id is not None}
    named = {i for i, s in cat.items() if any(evaluate.applies(r, s) and evaluate.may_alert(r, s) for r in family)}
    todo = _todo(set(by_id), open_, named, changed) | (named & set(suspect))
    # a rule that needs several series above together judges all of them when one changed
    crowd = {r.code: {i for i in named if evaluate.applies(r, cat[i]) and evaluate.may_alert(r, cat[i])}
             for r in family if r.together > 1}  # fmt: skip
    for ids in crowd.values():
        if todo & ids:
            todo |= ids
    if not todo:
        return
    back = max(evaluate.window(r) for r in family) + _label_lag(cat, todo)
    frames = values(conn, sorted(todo), back, now, ahead)
    stats.n["series_judged"] += len(todo)
    beside = _beside(conn, family, cat, todo, back, now, ahead)
    judged: dict[tuple[str, int], Samples | None] = {}
    for rule in family:
        meters = crowd.get(rule.code)
        if not meters or not todo & meters:
            continue
        each = {
            sid: s
            for sid in sorted(meters - set(suspect))
            if (s := evaluate.threshold(frames.get(sid, _empty()), rule, cat[sid], now, ahead)) is not None
        }
        near = max(pd.Timedelta(rule.hold or 0), evaluate.HOUR)
        for sid, s in evaluate.together(each, rule.together, near).items():
            judged[(rule.code, sid)] = s
    for sid in sorted(todo):
        series = cat.get(sid)
        if series is None:  # an open alert on a series that left the registry: nothing to judge it by
            continue
        rules_here = [r for r in family if evaluate.applies(r, series) and evaluate.may_alert(r, series)]
        doubt = suspect.get(sid)
        if doubt is not None and rules_here:
            alerts.note(conn, doubt[0], {"suppresses": sorted(r.code for r in rules_here)})
        for rule in family:
            row = open_.get((rule.rule_id, f"series:{sid}"))  # type: ignore[arg-type]
            if rule not in rules_here and row is None:
                continue
            s = None
            if doubt is None and rule in rules_here:
                if (rule.code, sid) in judged:
                    s = judged[(rule.code, sid)]
                else:
                    df = frames.get(sid, _empty())
                    if rule.against is not None:
                        df = evaluate.supported(df, beside.get((sid, rule.against[0]), _empty()), rule.against[1])
                    if rule.value_from.startswith("gusts:"):
                        df = df[~df["value"].isin(gusts.false_values(series.key))]
                    s = evaluate.threshold(df, rule, series, now, ahead)
            if s is None:  # suspect values, or the rule holds no more: nothing fresh to judge by
                s = Samples(fresh_for=pd.Timedelta(rule.max_age or 0))
                if doubt is not None and row is not None:
                    since = pd.Timestamp(doubt[2] or doubt[1]).tz_convert("UTC")
                    if pd.Timestamp(row["opened_at"]).tz_convert("UTC") >= since:
                        at = pd.Timestamp(doubt[1]).tz_convert("UTC")
                        if alerts.close(conn, row["alert_id"], at, "suspect data", notify):
                            stats.n["closed"] += 1
                            stats.n[f"closed:{rule.code}"] += 1
                        continue
            if not alerts.worth_a_look(row, s, now):
                continue
            value = s.evidence.get("threshold")
            unit, called = series.quantity_unit or series.unit or "", series.quantity_name
            if rule.value_from.startswith("gusts:"):
                unit, called = "km/h", gusts.NAMES["quantity_en"]
                value = round(value * gusts.KMH) if value is not None else None
            who = _subject(
                series,
                f"{series.name}: {called} above the {rule.label_en}",
                f"Above {value:g} {unit}. {rule.note}".strip() if value is not None else rule.note,
            )
            stats.add(rule, alerts.apply(conn, rule, who, s, now, by_id, notify))


def _flatline(
    conn: Conn,
    rule: Rule,
    cat: dict[int, Series],
    changed: set[int] | None,
    open_: dict[tuple[int, str], dict[str, Any]],
    now: pd.Timestamp,
    ahead: pd.Timedelta,
    stats: Stats,
    notify: bool,
) -> None:
    named = {i for i, s in cat.items() if evaluate.applies(rule, s) and evaluate.may_alert(rule, s)}
    todo = _todo({rule.rule_id or 0}, open_, named, changed)
    if not todo:
        return
    frames = values(conn, sorted(todo), evaluate.window(rule) + _label_lag(cat, todo), now, ahead)
    for sid in sorted(todo):
        series = cat.get(sid)
        if series is None:
            continue
        s = evaluate.flatline(frames.get(sid, _empty()), rule, series, now, ahead)
        row = open_.get((rule.rule_id or 0, f"series:{sid}"))
        if alerts.worth_a_look(row, s, now):
            who = _subject(series, f"{series.name}: {series.quantity_name}: {rule.label_en}")
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))


_SELECT = """
  FROM series_latest l JOIN series s USING (series_id) JOIN source so USING (source_id)
  LEFT JOIN quantity q USING (quantity_id) LEFT JOIN entity e USING (entity_id)
  LEFT JOIN alert a ON a.series_id = l.series_id AND a.rule_id = %(rule)s AND a.state <> 'closed'
 WHERE s.backend = 'db'
   AND (%(any_quantity)s OR q.code = ANY(%(quantities)s))
   AND (%(any_source)s OR so.name = ANY(%(sources)s))
   AND (NOT %(official)s OR s.official)
"""
# The quantity's range holds for a series stored in the quantity's unit; one in another unit (gas in
# GWh against a range in TWh) has only its own range, from its metadata, or none.
_SAME_UNIT = "(s.unit IS NULL OR s.unit = q.unit)"
_LO = f"coalesce((s.meta->>'valid_min')::float8, CASE WHEN {_SAME_UNIT} THEN q.valid_min END)"
_HI = f"coalesce((s.meta->>'valid_max')::float8, CASE WHEN {_SAME_UNIT} THEN q.valid_max END)"
_RANGE = (
    f"""
SELECT l.series_id, l.ts, l.value, s.key, s.entity_id, e.name AS place, q.name_en AS quantity_name,
       {_LO} AS lo, {_HI} AS hi, NOT ({_NOT_PLACEHOLDER}) OR l.flag = ANY(%(masking)s) AS no_value,
       l.flag = ANY(%(masking)s) AS invalid
"""
    + _SELECT
    + f"""
   AND l.ts <= %(now)s + interval '1 hour'
   AND (a.alert_id IS NOT NULL OR (l.ts > %(now)s - %(max_age)s AND NOT (l.flag = ANY(%(masking)s)) AND {_NOT_PLACEHOLDER} AND (l.value < {_LO} OR l.value > {_HI})))
"""
)
_OWN_H = "(s.meta->>'silent_after_h')::float8"
_SILENT = (
    "l.ts <= %(now)s - greatest(%(least)s, %(k)s * coalesce(s.period, interval '0'), "
    f"coalesce({_OWN_H}, 0) * interval '1 hour')"
)
_STALE = (
    f"""
SELECT l.series_id, l.ts, s.period, {_OWN_H} AS own_h, s.key, s.entity_id, e.name AS place, q.name_en AS quantity_name,
       so.name AS source, a.alert_id
"""
    + _SELECT
    + f" AND (a.alert_id IS NOT NULL OR ({_SILENT} AND l.ts > %(now)s - %(forget)s))"
)
_STALE_SHARE = (
    f"SELECT so.name, count(*) FILTER (WHERE l.ts > %(now)s - %(forget)s), "
    f"count(*) FILTER (WHERE {_SILENT} AND l.ts > %(now)s - %(forget)s)" + _SELECT + " GROUP BY 1"
)


def _args(rule: Rule, now: pd.Timestamp) -> dict[str, Any]:
    return {
        "rule": rule.rule_id,
        "now": now.to_pydatetime(),
        "any_quantity": "*" in rule.quantities,
        "quantities": list(rule.quantities),
        "any_source": not rule.sources,
        "sources": list(rule.sources),
        "official": rule.official_only,
        "max_age": rule.max_age,
        "masking": list(flags.MASKING),
    }


def _due(rule: Rule, now: pd.Timestamp, slow: dict[int, pd.Timestamp] | None) -> bool:
    """Whether a slow rule's turn has come (in a replay by the replay's clock)."""
    if slow is None:
        return True
    last = slow.get(rule.rule_id or 0)
    if last is not None and last <= now < last + SLOW_EVERY:
        return False
    slow[rule.rule_id or 0] = now
    return True


def _spike(
    conn: Conn,
    rule: Rule,
    cat: dict[int, Series],
    changed: set[int] | None,
    open_: dict[tuple[int, str], dict[str, Any]],
    now: pd.Timestamp,
    ahead: pd.Timedelta,
    stats: Stats,
    notify: bool,
) -> None:
    named = {i for i, s in cat.items() if evaluate.applies(rule, s) and evaluate.may_alert(rule, s)}
    todo = _todo({rule.rule_id or 0}, open_, named, changed)
    if not todo:
        return
    frames = values(conn, sorted(todo), evaluate.window(rule), now, ahead)
    for sid in sorted(todo):
        series = cat.get(sid)
        if series is None:
            continue
        s = evaluate.spike(frames.get(sid, _empty()), rule, now, ahead)
        row = open_.get((rule.rule_id or 0, f"series:{sid}"))
        if alerts.worth_a_look(row, s, now):
            text = ""
            if any(s.fire):
                last = s.notes[max(s.notes)]
                text = f"From {last['from']:g} by {last['jump']:+g} {series.unit or ''} at once.".replace("  ", " ")
            who = _subject(series, f"{series.name}: {series.quantity_name}: {rule.label_en}", text)
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))


def _when(t: pd.Timestamp, period: dt.timedelta | None) -> str:
    """The time of a value for people: an alert may open well after it."""
    local = t.tz_convert(LOCAL)
    day = f"{local.day} {local:%b %Y}"
    if period is None:
        return f"At {local:%H:%M} on {day}"
    return f"In the {period / dt.timedelta(minutes=1):g} minutes from {local:%H:%M} on {day}"


def _jumps(
    conn: Conn,
    rules: list[Rule],
    cat: dict[int, Series],
    changed: set[int] | None,
    open_: dict[tuple[int, str], dict[str, Any]],
    now: pd.Timestamp,
    ahead: pd.Timedelta,
    stats: Stats,
    notify: bool,
) -> None:
    """Levels that change at once and stay. Rules with ``together`` come first: when many series of a source
    jump at once, that is one alert about the source. The series that took part still get their own, so that
    their pages show it, but nobody is told of each. No such alert holds back a hazard alert (plan 21, step 12)."""
    told: set[int] = set()  # series whose jump the alert about their source speaks of
    for rule in sorted(rules, key=lambda r: -r.together):
        named = {i for i, s in cat.items() if evaluate.applies(rule, s) and evaluate.may_alert(rule, s)}
        if rule.together == 1:
            todo = _todo({rule.rule_id or 0}, open_, named, changed)
        else:  # the series of a source are judged together: all of them when one changed or its alert is open
            waiting = {subject.split(":", 1)[1] for (rid, subject) in open_ if rid == rule.rule_id}
            due = {cat[i].source for i in (named if changed is None else named & changed)} | waiting
            todo = {i for i in named if cat[i].source in due}
        if not todo:
            continue
        frames = values(conn, sorted(todo), evaluate.window(rule), now, ahead)
        judged = {i: evaluate.jump(frames.get(i, _empty()), rule, now, ahead) for i in sorted(todo) if i in cat}
        if rule.together == 1:
            for sid, s in judged.items():
                if not alerts.worth_a_look(open_.get((rule.rule_id or 0, f"series:{sid}")), s, now):
                    continue
                series, text = cat[sid], ""
                if s.notes:
                    at = max(s.notes)
                    last = s.notes[at]
                    text = (
                        f"{_when(at, series.period if series.time_label == 'period_start' else None)} (Slovenian time) "
                        f"from {last['from']:g} to {last['to']:g} {series.unit or ''} at once; "
                        f"99 of 100 steps are below {last['usual']:g}."
                    ).replace(" ;", ";")
                name = series.label or f"{series.name}: {series.quantity_name}"
                who = _subject(series, f"{name}: {rule.label_en}", text)
                stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify and sid not in told))
            continue
        for source in sorted({cat[i].source for i in judged}):
            each = {i: s for i, s in judged.items() if cat[i].source == source}
            s, members = evaluate.jumps_together(each, rule)
            told |= members
            subject = f"source:{source}"
            who, crowd = Subject(subject, f"{source}: {rule.label_en}"), s.notes[max(s.notes)] if s.notes else None
            if crowd is not None:
                who = Subject(
                    subject,
                    f"{source}: {crowd['together']} of {crowd['of']} series jumped at once",
                    f"{_when(max(s.notes), None)} (Slovenian time). "
                    "So many at once: the source or its collection, or an event as large as the source.",
                )
            row = open_.get((rule.rule_id or 0, subject))
            if row is not None:  # values corrected since show no jump any more: the alert knows who took part
                told |= set((row["evidence"] or {}).get("series_ids", []))
            if alerts.worth_a_look(row, s, now):
                stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))
            if row is not None and crowd is not None and s.fire[-1]:
                alerts.renew(conn, row["alert_id"], who, crowd)  # the files of a source come one after another


_SCOPE = """
SELECT s.series_id, s.period, s.entity_id, coalesce(e.name, s.key) AS place, q.code AS quantity, q.name_en AS quantity_name,
       s.official,
       (s.unit IS NULL OR s.unit = q.unit) AS same_unit,
       ST_X(ST_PointOnSurface(e.geom)) AS lon, ST_Y(ST_PointOnSurface(e.geom)) AS lat
  FROM series s JOIN source so USING (source_id) JOIN quantity q USING (quantity_id)
  LEFT JOIN entity e USING (entity_id)
 WHERE s.backend = 'db'
   AND (%(any_quantity)s OR q.code = ANY(%(quantities)s))
   AND (%(any_source)s OR so.name = ANY(%(sources)s))
   AND (NOT %(official)s OR s.official)
"""
_COUNTS = """
SELECT series_id, count(*) FILTER (WHERE ts > %(lo)s AND ts <= %(hi)s), count(*) FILTER (WHERE ts <= %(lo)s), max(ts)
  FROM obs WHERE series_id = ANY(%(ids)s) AND ts > %(before)s AND ts <= %(now)s
   AND value IS NOT NULL AND NOT (flag = ANY(%(masking)s))
 GROUP BY 1
"""
GAP_LAG = pd.Timedelta(hours=1)  # the window counted ends this long ago: values come late
GAP_USUAL = pd.Timedelta(days=7)  # what a series usually delivers is counted over this time before the window
GAP_LEAST_PER_DAY = 24  # a series that usually delivers less often is not counted


def _gap(conn: Conn, rule: Rule, now: pd.Timestamp, stats: Stats, notify: bool) -> None:
    """Series that still deliver, and miss more than ``value`` of what they usually deliver: the
    values of the window against those of the week before it (a live reading has no declared period)."""
    window = pd.Timedelta(table.span(rule.period) or dt.timedelta(days=1))
    hi, lo = now - GAP_LAG, now - GAP_LAG - window
    open_ = alerts.open_alerts(conn, [rule])
    with conn.cursor(row_factory=dict_row) as cur:
        scope = {r["series_id"]: r for r in cur.execute(_SCOPE, _args(rule, now))}
    if not scope:
        return
    args = {"ids": list(scope), "lo": lo.to_pydatetime(), "hi": hi.to_pydatetime(), "now": now.to_pydatetime(),
            "before": (lo - GAP_USUAL).to_pydatetime(), "masking": list(flags.MASKING)}  # fmt: skip
    seen = set()
    for sid, n, usual, last in conn.execute(_COUNTS, args):
        last = pd.Timestamp(last).tz_convert("UTC")
        subject = f"series:{sid}"
        per_day = usual / (GAP_USUAL / pd.Timedelta(days=1))
        if (rule.rule_id or 0, subject) not in open_ and (
            now - last > pd.Timedelta(rule.max_age or 0) or per_day < GAP_LEAST_PER_DAY
        ):
            continue  # silent (the stale rule speaks of it), or too sparse to count
        seen.add(subject)
        r = scope[sid]
        expected = per_day * (window / pd.Timedelta(days=1))
        s = evaluate.gap(int(n), expected, last, rule)
        row = open_.get((rule.rule_id or 0, subject))
        if alerts.worth_a_look(row, s, now):
            text = f"{n} values in the last {table._written(window.to_pytimedelta())}, where {expected:.0f} are usual."
            who = Subject(subject, f"{r['place']}: {r['quantity_name']}: {rule.label_en}", text, sid, r["entity_id"])
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))
    _ended_for_want(conn, rule, open_, seen, now, stats, notify)


_MEANS = """
SELECT series_id, date_trunc('hour', ts - interval '1 microsecond') + interval '1 hour' AS hour, avg(value)
  FROM obs WHERE series_id = ANY(%(ids)s) AND ts > %(lo)s AND ts <= %(hi)s
   AND value IS NOT NULL AND NOT (flag = ANY(%(masking)s))
 GROUP BY 1, 2
"""


def _neighbour(conn: Conn, rule: Rule, now: pd.Timestamp, stats: Stats, notify: bool) -> None:
    """Hourly means of the citizens' series of the rule's quantities, each against its neighbours' (official ones too)."""
    open_ = alerts.open_alerts(conn, [rule])
    with conn.cursor(row_factory=dict_row) as cur:
        scope = {
            r["series_id"]: r for r in cur.execute(_SCOPE, _args(rule, now)) if r["lon"] is not None and r["same_unit"]
        }
    if not scope:
        return
    hi = now.floor("h")  # whole hours only
    # back far enough for what comes late: Sensor.Community's archive brings a day at once, the day after.
    # Hours judged before are not judged again: an alert opens only after the last one of the series ended
    lo = hi - pd.Timedelta(hours=rule.persist) - NEIGHBOUR_BACK
    args = {"ids": list(scope), "lo": lo.to_pydatetime(), "hi": hi.to_pydatetime(), "masking": list(flags.MASKING)}
    means = pd.DataFrame(conn.execute(_MEANS, args).fetchall(), columns=["series_id", "hour", "value"])
    if not means.empty:
        means["hour"] = pd.to_datetime(means["hour"], utc=True)
        means["value"] = means["value"].astype(float)
    places = pd.DataFrame([(i, r["entity_id"], r["quantity"], r["lon"], r["lat"]) for i, r in scope.items()],
                          columns=["series_id", "entity_id", "quantity", "lon", "lat"])  # fmt: skip
    # The citizens' sensors are judged; the official stations are the measure. An official station that
    # stands apart from its neighbours for hours is a street or a chimney near it (2026-12-21 replay:
    # 57 alerts in ten days at Kranj, Celje, Ptuj, Maribor), not a fault.
    citizens = {i for i, r in scope.items() if not r["official"]}
    judged = evaluate.neighbour(means, places, rule, citizens)
    stats.n["neighbour_judged"] += len(judged)
    seen = set()
    for sid, s in judged.items():
        subject = f"series:{sid}"
        seen.add(subject)
        row = open_.get((rule.rule_id or 0, subject))
        if alerts.worth_a_look(row, s, now):
            r, text = scope[sid], ""
            if any(s.fire):
                last = s.notes[max(s.notes)]
                text = (
                    f"{last['value']:g} where {last['neighbours']} stations near it have {last['median']:g} (median)."
                )
            who = Subject(subject, f"{r['place']}: {r['quantity_name']}: {rule.label_en}", text, sid, r["entity_id"])
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))
    _ended_for_want(conn, rule, open_, seen, now, stats, notify)


def _ended_for_want(
    conn: Conn,
    rule: Rule,
    open_: dict[tuple[int, str], dict[str, Any]],
    seen: set[str],
    now: pd.Timestamp,
    stats: Stats,
    notify: bool,
) -> None:
    """Open alerts of the rule whose series said nothing this time: they wait, and end for want of values."""
    for (_, subject), row in open_.items():
        if subject not in seen:
            s = Samples(fresh_for=pd.Timedelta(rule.max_age or 0))
            if alerts.worth_a_look(row, s, now):
                stats.add(rule, alerts.apply(conn, rule, Subject(subject, ""), s, now, None, notify))


def _range(conn: Conn, rule: Rule, now: pd.Timestamp, stats: Stats, notify: bool) -> None:
    open_ = alerts.open_alerts(conn, [rule])
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_RANGE, _args(rule, now)).fetchall()
    seen = set()
    for r in rows:
        subject = f"series:{r['series_id']}"
        seen.add(subject)
        ts = pd.Timestamp(r["ts"]).tz_convert("UTC")
        # a placeholder is no value (D-111), nor is one marked invalid, which readers do not see: it opens
        # nothing, and ends an open alert at once, as a value in range does, not only after days without values
        lo, hi = (None, None) if r["no_value"] else (r["lo"], r["hi"])
        row = open_.get((rule.rule_id or 0, subject))
        if row is not None and row["last_ts"]:
            # the newest value lies before the one the alert saw last: that one was taken back, or moved to its
            # right time, and is no more. This one counts from there on, or it would be skipped as judged long ago
            ts = max(ts, pd.Timestamp(row["last_ts"]).tz_convert("UTC"))
        s = evaluate.out_of_range(ts, r["value"], lo, hi, rule)
        if r["invalid"]:
            s.clear_reason = "value marked invalid"
        if alerts.worth_a_look(row, s, now):
            title = f"{r['place'] or r['key']}: {r['quantity_name']}: {rule.label_en}"
            text = f"{r['value']:g} is outside {r['lo']:g} to {r['hi']:g}." if None not in (r["lo"], r["hi"]) else ""
            who = Subject(subject, title, text, r["series_id"], r["entity_id"])
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))
    for (_, subject), row in open_.items():  # the newest value is gone: it ends for want of values
        if subject not in seen:
            s = Samples(fresh_for=pd.Timedelta(rule.max_age or 0))
            if alerts.worth_a_look(row, s, now):
                stats.add(rule, alerts.apply(conn, rule, Subject(subject, ""), s, now, None, notify))


def _stale(conn: Conn, rule: Rule, now: pd.Timestamp, stats: Stats, notify: bool) -> None:
    assert rule.max_age is not None and rule.value is not None
    args = {**_args(rule, now), "least": rule.max_age, "k": rule.value, "forget": evaluate.FORGET.to_pytimedelta()}
    open_ = alerts.open_alerts(conn, [rule])
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_STALE, args).fetchall()
    share = {name: (live, silent) for name, live, silent in conn.execute(_STALE_SHARE, args)}
    whole = {name for name, (live, silent) in share.items() if silent >= max(SOURCE_LEAST, SOURCE_SHARE * live)}
    for name in sorted(set(share) | {s.split(":", 1)[1] for (_, s) in open_ if s.startswith("source:")}):
        subject = f"source:{name}"
        live, silent = share.get(name, (0, 0))
        s = Samples()
        if name in whole:
            # it became "the source" when the silent series became this many: the time of that one
            need = int(max(SOURCE_LEAST, -(-SOURCE_SHARE * live // 1)))
            limits = sorted(
                pd.Timestamp(r["ts"]).tz_convert("UTC") + evaluate.stale_limit(rule, r["period"], r["own_h"])
                for r in rows
                if r["source"] == name and now - pd.Timestamp(r["ts"]).tz_convert("UTC") <= evaluate.FORGET
            )
            at = limits[min(need, len(limits)) - 1] if limits else now
            s.add(min(at, now), float(silent), True, False)
            s.add(now, float(silent), True, False)
        else:
            s.add(now, float(silent), False, True)
        row = open_.get((rule.rule_id or 0, subject))
        if alerts.worth_a_look(row, s, now):
            who = Subject(subject, f"{name}: {silent} of {live} series without new values",
                          "So many at once: the source or its collection, not the sensors.")  # fmt: skip
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))
    for r in rows:
        if r["source"] in whole and r["alert_id"] is None:
            stats.n["stale_under_source"] += 1
            continue
        subject = f"series:{r['series_id']}"
        ts = pd.Timestamp(r["ts"]).tz_convert("UTC")
        s = evaluate.stale(ts, evaluate.stale_limit(rule, r["period"], r["own_h"]), now)
        row = open_.get((rule.rule_id or 0, subject))
        if alerts.worth_a_look(row, s, now):
            title = f"{r['place'] or r['key']}: {r['quantity_name'] or 'series'}: {rule.label_en}"
            who = Subject(subject, title, f"Newest value: {ts:%Y-%m-%d %H:%M} UTC.", r["series_id"], r["entity_id"])
            stats.add(rule, alerts.apply(conn, rule, who, s, now, None, notify))


def _scheduler(
    conn: Conn,
    rules: list[Rule],
    open_: dict[tuple[int, str], dict[str, Any]],
    now: pd.Timestamp,
    stats: Stats,
) -> None:
    """The problems the scheduler lists in its state file, as system alerts (step 4 of plan 11).

    The scheduler finds them without the database and mails them itself; here they are only copied,
    so that they stand beside the other alerts, and nobody is told of them a second time. A state file that is missing or old says nothing:
    what is open stays open (the scheduler is down, and that is not for this table to say).
    """
    if not rules:
        return
    state = scheduler.read_json(scheduler.STATE, None)
    wall = pd.Timestamp.now(tz="UTC")
    limit = min(pd.Timedelta(r.max_age) for r in rules if r.max_age is not None)
    if not isinstance(state, dict) or wall - pd.Timestamp(state.get("at", 0), unit="s", tz="UTC") > limit:
        stats.n["scheduler_silent"] += 1
        return
    by_level = {r.level: r for r in rules}
    found: dict[tuple[int, str], tuple[Rule, dict[str, Any]]] = {}
    for key, p in ((state.get("alerts") or {}).get("open") or {}).items():
        rule = by_level.get("alarm" if p.get("level") == "critical" else "warning")
        if admins_only.named(key) or admins_only.named(p.get("job")):
            continue  # operators read these alerts too; an admin finds it on the page of the jobs
        if rule is not None:
            found[(rule.rule_id or 0, f"scheduler:{key}")] = (rule, p)
    for (rule_id, subject), (rule, p) in found.items():
        if (rule_id, subject) in open_:
            continue
        since = min(pd.Timestamp(p.get("since") or wall.timestamp(), unit="s", tz="UTC"), now)
        s = Samples()
        s.add(since, 1.0, True, False, {"job": p.get("job"), "host": state.get("host")})
        s.add(now, 1.0, True, False)
        who = Subject(subject, str(p.get("title") or subject)[:300], str(p.get("text") or "")[:2000])
        stats.add(rule, alerts.apply(conn, rule, who, s, now, None, False))
    mine = {r.rule_id for r in rules}
    for (rule_id, subject), row in open_.items():
        if (
            rule_id in mine
            and (rule_id, subject) not in found
            and alerts.close(conn, row["alert_id"], now, "solved", False)
        ):
            stats.n["closed"] += 1


# ------------------------------------------------------------------ the service
def _beat(changed: int) -> None:
    """Tell the scheduler we are alive and the database answers (feed "heartbeat" of the job record)."""
    for hook in ingest.ON_WRITE:
        hook("rules", "heartbeat", "pass", changed)


def run(poll_s: float = POLL_S, passes: int | None = None, notify: bool = True) -> None:
    """Pass after pass: after every notice of the loader, and at least every ``poll_s`` seconds.
    ``notify=False``: alerts are written, nobody is told (until somebody reads the queue ``notify``).

    Two connections of its own, outside the pool: one waits for the notices. When the database is
    away it tries again; the first pass after that judges everything.
    """
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    done = 0
    while passes is None or done < passes:
        try:
            with (
                psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.rules") as conn,
                psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.rules") as ear,
            ):
                ear.execute(f"LISTEN {CHANNEL}")
                since = None
                slow: dict[int, pd.Timestamp] = {}
                while passes is None or done < passes:
                    t0 = time.monotonic()
                    stats = run_pass(conn, since=since, notify=notify, slow=slow)
                    since = stats.started - OVERLAP
                    done += 1
                    _beat(stats.n["opened"] + stats.n["closed"])
                    shown = {k: v for k, v in stats.n.items() if ":" not in k}
                    log.log(logging.INFO if stats.n["opened"] or stats.n["closed"] else logging.DEBUG,
                            "pass in %.1f s: %s", time.monotonic() - t0, shown)  # fmt: skip
                    if passes is not None and done >= passes:
                        break
                    if any(True for _ in ear.notifies(timeout=poll_s, stop_after=1)):
                        time.sleep(SETTLE_S)
                        for _ in ear.notifies(timeout=0.1):
                            pass
        except psycopg.OperationalError as exc:
            log.warning("the database does not answer (%s); trying again in 10 s", type(exc).__name__)
            time.sleep(10)
