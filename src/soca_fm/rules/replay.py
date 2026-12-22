"""Replay: the engine over a stretch of the past, with a clock that is moved, into tables that vanish.

    python -m soca_fm.rules replay --start 2023-08-03 --end 2023-08-07 --out report.md

The rules of ``rules.csv`` (as the file is now, not as the table has them) are judged pass by pass,
``step`` apart, on the values that had been measured by then. The alerts go into temporary copies of
``rule`` and ``alert`` that only this connection sees and that end with it: the real tables are
never written, and nobody is told anything (this module does not know how to send).

Use it before a rule is switched on or changed: a rule that opens more than a handful of alerts per
station and year, or a thousand at once, is not ready. The report also sets the replayed alerts
beside the ones the real table holds for the same time.

``--daily-means`` is for the years of which only daily values are kept (the rivers before November
2026): a daily mean is then judged as if it were a reading. A mean above a level says that the level
was passed that day, for sure; a short peak that the mean hides is missed, and beginning and end
are whole days.

A step may be long: every value is judged in its turn whatever the step, as long as the step is
shorter than the time a rule looks back (6 hours for readings). Only what the clock alone decides,
the end of an alert for want of values, is seen a step late.

What a replay cannot know: when a value arrived. It takes the time of the value (for a mean, the
end of its period) as the time it became known. ``range`` and ``stale`` are not replayed: they are
judged from the newest value there is today.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pandas as pd
import psycopg
from psycopg import sql

from . import engine, evaluate, table
from .evaluate import Series
from .table import Rule

Conn = psycopg.Connection[Any]

HANDFUL = 5.0  # alerts per station and year above which a rule is not ready
AT_ONCE = 1000  # open alerts of one rule at one time above which it is not ready
KINDS = ("threshold", "flatline", "spike", "jump", "gap", "neighbour")
LISTED = 300  # alerts printed per rule
STEP = pd.Timedelta(minutes=30)


def scratch(conn: Conn) -> str:
    """Temporary ``rule``, ``alert`` and ``event`` in front of the real ones; returns the schema of the real ones."""
    home = conn.execute("SELECT current_schema()").fetchone()[0]  # type: ignore[index]
    for name in ("rule", "alert", "event"):
        conn.execute(
            sql.SQL("CREATE TEMP TABLE {} (LIKE {}.{} INCLUDING ALL)").format(
                sql.Identifier(name), sql.Identifier(home), sql.Identifier(name)
            )
        )
    return str(home)


@dataclasses.dataclass
class Result:
    start: pd.Timestamp
    end: pd.Timestamp
    step: pd.Timedelta
    rules: list[Rule]
    cat: dict[int, Series]
    alerts: pd.DataFrame  # rule, title, subject, level, state, opened_at, closed_at, peak, threshold, reason
    with_values: set[int]  # series that had a value in the stretch
    real: dict[str, int]  # alerts of the real table that opened in the stretch, per rule
    passes: int = 0


_SHIFTED = "SELECT DISTINCT series_id FROM obs WHERE series_id = ANY(%s) AND ts > %s AND ts <= %s"
_ALERTS = """
SELECT r.code AS rule, a.title, a.subject, a.level, a.state, a.opened_at, a.closed_at, a.peak_value AS peak,
       a.evidence->>'threshold' AS threshold, a.evidence->>'closed_reason' AS reason
  FROM alert a JOIN rule r USING (rule_id) ORDER BY r.rule_id, a.opened_at, a.subject
"""
_REAL = "SELECT r.code, count(*) FROM {}.alert a JOIN {}.rule r USING (rule_id) WHERE a.opened_at >= %s AND a.opened_at <= %s GROUP BY 1"


def _changed(conn: Conn, groups: dict[pd.Timedelta, list[int]], prev: pd.Timestamp, now: pd.Timestamp) -> set[int]:
    """The series of which a value became known in (prev, now]."""
    out: set[int] = set()
    for shift, ids in groups.items():
        lo, hi = (prev - shift).to_pydatetime(), (now - shift).to_pydatetime()
        out |= {r[0] for r in conn.execute(_SHIFTED, [ids, lo, hi])}
    return out


def replay(
    conn: Conn,
    start: pd.Timestamp,
    end: pd.Timestamp,
    step: pd.Timedelta = STEP,
    codes: list[str] | None = None,
    progress: Any = None,
    daily_means: bool = False,
) -> Result:
    """Run the rules from ``start`` to ``end``. ``conn``: autocommit, used for nothing else: it gets the temporary tables."""
    if end < start or step <= pd.Timedelta(0):
        raise ValueError("the end is before the start, or the step is not a time")
    home = scratch(conn)
    table.sync(conn)
    rules = [r for r in table.load(conn) if r.alerts and r.kind in KINDS and (not codes or r.code in codes)]
    unknown = sorted(set(codes or ()) - {r.code for r in rules})
    if unknown:
        raise ValueError(f"no such rule to replay: {', '.join(unknown)} (only {' and '.join(KINDS)} rules are)")
    cat = engine.catalogue(conn, rules)
    if daily_means:
        day = pd.Timedelta(days=1)
        cat = {
            i: dataclasses.replace(s, statistic="instant") if s.statistic == "mean" and s.period == day else s
            for i, s in cat.items()
        }
    groups: dict[pd.Timedelta, list[int]] = {}
    for sid, s in cat.items():
        if any(evaluate.applies(r, s) and evaluate.may_alert(r, s) for r in rules):
            groups.setdefault(evaluate.known_after(s), []).append(sid)
    history = engine.History(rules, {i: cat[i] for ids in groups.values() for i in ids})
    res = Result(start, end, step, rules, history.cat, pd.DataFrame(), set(), {})
    now, prev = start, None
    while now <= end:
        history.changed = None if prev is None else _changed(conn, groups, prev, now)
        engine.run_pass(conn, now=now, history=history)
        res.passes += 1
        if progress is not None:
            progress(now)
        prev, now = now, now + step
    with conn.cursor() as cur:
        cur.execute(_ALERTS)
        res.alerts = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description or ()])
    for col in ("opened_at", "closed_at"):
        res.alerts[col] = pd.to_datetime(res.alerts[col], utc=True)
    res.alerts = res.alerts[res.alerts["opened_at"] >= start].reset_index(drop=True)  # before it: only the run-up
    ids = sorted(history.cat)
    res.with_values = {r[0] for r in conn.execute(_SHIFTED, [ids, start.to_pydatetime(), end.to_pydatetime()])}
    real = sql.SQL(_REAL).format(sql.Identifier(home), sql.Identifier(home))
    res.real = dict(conn.execute(real, [start.to_pydatetime(), end.to_pydatetime()]).fetchall())
    return res


def _most_at_once(a: pd.DataFrame, end: pd.Timestamp) -> int:
    """The largest number of these alerts open at one time."""
    if a.empty:
        return 0
    ups = pd.Series(1, index=pd.DatetimeIndex(a["opened_at"]))
    downs = pd.Series(-1, index=pd.DatetimeIndex(a["closed_at"].fillna(end + pd.Timedelta(seconds=1))))
    both = pd.concat([ups, downs]).rename("d").to_frame()
    both["order"] = (both["d"] < 0).astype(int)  # at the same moment: the one that opens first
    both = both.rename_axis("t").reset_index().sort_values(["t", "order"])
    return int(both["d"].cumsum().max())


def _said(v: Any) -> str:
    return "" if v is None or pd.isna(v) else str(v)


def _hours(t: Any) -> str:
    if pd.isna(t):
        return ""
    h = t / pd.Timedelta(hours=1)
    return f"{h:.1f} h" if h < 48 else f"{h / 24:.1f} d"


def summary(res: Result) -> list[dict[str, Any]]:
    """One row per rule: how many alerts, how long, how many per station and year, whether it is ready."""
    years = max((res.end - res.start) / pd.Timedelta(days=365.25), 1e-9)
    rows = []
    for rule in res.rules:
        judged = [
            i
            for i, s in res.cat.items()
            if i in res.with_values and evaluate.applies(rule, s) and evaluate.may_alert(rule, s)
            and (rule.kind != "threshold" or (evaluate.how(rule, s) and evaluate.threshold_of(rule, s) is not None))
        ]  # fmt: skip
        a = res.alerts[res.alerts["rule"] == rule.code]
        closed = a.dropna(subset=["closed_at"])
        rate = len(a) / (len(judged) * years) if judged else 0.0
        at_once = _most_at_once(a, res.end)
        rows.append({
            "rule": rule.code, "level": rule.level, "series": len(judged), "alerts": len(a),
            "series_with_alerts": int(a["subject"].nunique()), "open_at_end": len(a) - len(closed),
            "median": (closed["closed_at"] - closed["opened_at"]).median() if len(closed) else pd.NaT,
            "per_station_year": rate, "most_at_once": at_once, "real": res.real.get(rule.code, 0),
            "ready": rate <= HANDFUL and at_once <= AT_ONCE,
        })  # fmt: skip
    return rows


def report(res: Result) -> str:
    """The replay as Markdown."""
    fmt = "%Y-%m-%d %H:%M"
    out = [
        f"# Replay of the rules, {res.start:{fmt}} to {res.end:{fmt}} UTC",
        "",
        f"{res.passes} passes, {_hours(res.step)} apart, over {len(res.cat)} series "
        f"({len(res.with_values)} with values in this time). Nothing was written to the real tables; nobody was told.",
        f"A rule is marked **not ready** above {HANDFUL:g} alerts per station and year, or {AT_ONCE} open at once. "
        "Over a stretch chosen for its bad weather the first number says little: look at the list.",
        "",
        "| Rule | Level | Series judged | Alerts | Series with alerts | Median duration | Open at the end "
        "| Per station and year | Most at once | In the real table | |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in summary(res):
        out.append(
            f"| `{r['rule']}` | {r['level']} | {r['series']} | {r['alerts']} | {r['series_with_alerts']} | {_hours(r['median'])} "
            f"| {r['open_at_end']} | {r['per_station_year']:.1f} | {r['most_at_once']} | {r['real']} "
            f"| {'' if r['ready'] else '**not ready**'} |"
        )
    for rule in res.rules:
        a = res.alerts[res.alerts["rule"] == rule.code]
        if a.empty:
            continue
        out += ["", f"## `{rule.code}`: {len(a)} alerts", "", "| What | From | To | Lasted | Peak | Threshold | Ended by |", "|---|---|---|---:|---:|---:|---|"]  # fmt: skip
        for r in a.head(LISTED).itertuples():
            to = "" if pd.isna(r.closed_at) else f"{r.closed_at:{fmt}}"
            lasted = "" if pd.isna(r.closed_at) else _hours(r.closed_at - r.opened_at)
            peak = "" if r.peak is None or pd.isna(r.peak) else f"{r.peak:g}"
            out.append(f"| {r.title} | {r.opened_at:{fmt}} | {to} | {lasted} | {peak} | {_said(r.threshold)} | {_said(r.reason) or 'open'} |")  # fmt: skip
        if len(a) > LISTED:
            out.append(f"| … and {len(a) - LISTED} more | | | | | | |")
    return "\n".join(out) + "\n"
