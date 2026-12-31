"""The target groups of ``targets.yaml`` and the series they select in the registry."""

from __future__ import annotations

import dataclasses
import functools
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm.models.base import SeriesInfo

log = logging.getLogger(__name__)

FILE = Path(__file__).with_name("targets.yaml")
_SELECTOR_KEYS = {"source", "keys", "quantity", "statistic", "period", "kind", "variable"}


LEAD_BUCKETS = (1, 7, 25, 49, 73, 169, 721)  # the first hour of each bucket of lead times (score.py)


def lead_bucket(lead_h: Any) -> Any:
    return np.asarray(LEAD_BUCKETS)[np.searchsorted(np.asarray(LEAD_BUCKETS[1:]), lead_h, side="right")]


HOWS = ("level", "mean", "rate", "speed")
RUNOFF_SOURCE = "ecmwf_opendata"  # whose rain and temperature drive the catchments (runoff.py)


@dataclasses.dataclass(frozen=True)
class Field:
    """One weather input made of a provider's variables (weather.py).

    ``level``: values at instants, read between them along a straight line; ``mean``: the mean
    of that line over the step, for steps of a day. ``rate``: a sum counted
    from the start of the run (precipitation), turned into the amount per step. ``speed``: the
    length of a vector given by two variables (wind)."""

    name: str
    variables: tuple[str, ...]
    how: str


@dataclasses.dataclass(frozen=True)
class Covariates:
    """Forecasts of a provider that the models of a group may read as known future."""

    source: str
    fields: tuple[Field, ...]


@dataclasses.dataclass(frozen=True)
class Group:
    name: str
    title: str
    enabled: bool
    step: pd.Timedelta
    horizon: int
    context: int
    min_context: int
    max_stale: int
    season: int
    every: pd.Timedelta
    offset: pd.Timedelta
    models: tuple[str, ...]
    select: tuple[dict[str, Any], ...]
    history: tuple[str, ...]
    trial: tuple[str, ...] = ()  # models that run beside the others and that no page names (trial.py)
    shown: str = ""  # the model whose forecast the API and the pages show for the group's series
    # model -> lead bucket -> the factor its band is widened by (calibrate.py); none: as the model gives it
    calibration: dict[str, dict[int, float]] = dataclasses.field(default_factory=dict)
    # the same for the series alone that start from the first readings of a step (``first_readings``), on top of it
    calibration_part: dict[str, dict[int, float]] = dataclasses.field(default_factory=dict)
    covariates: Covariates | None = None  # weather forecasts as inputs, as issued (weather.py)
    runoff: bool = False  # river gauges: simulated flow and the gauges upstream as inputs (runoff.py)
    wells: bool = False  # groundwater: the weather at the wells as input (wells.py)
    means: bool = False  # a step is the mean of the readings in it, also where a reading is an instant
    # how often a reading comes where the registry does not say: without it one reading would pass for a day
    readings_every: pd.Timedelta | None = None
    beside: dict[str, str] = dataclasses.field(
        default_factory=dict
    )  # sensor -> the gauge beside it, by key (beside.py)
    first_readings: int = (
        0  # so many readings of the newest step are enough to start from (dataset.py); 0: a whole step
    )

    def slot(self, now: pd.Timestamp) -> pd.Timestamp:
        """The newest scheduled issue time at or before ``now``."""
        return (now - self.offset).floor(self.every) + self.offset


@dataclasses.dataclass(frozen=True)
class Retention:
    """A run older than ``full`` keeps only these quantiles at these lead times."""

    full: pd.Timedelta
    quantiles: tuple[float, ...]
    leads: tuple[pd.Timedelta, ...]


@dataclasses.dataclass(frozen=True)
class Targets:
    quantiles: tuple[float, ...]
    reference: str
    lags: dict[str, pd.Timedelta]  # source -> publication lag; "default" for the rest
    groups: dict[str, Group]
    retention: Retention | None = None  # None: every run is kept whole
    unfinished: dict[str, int] = dataclasses.field(
        default_factory=dict
    )  # source -> newest values a live run leaves out

    def group(self, name: str) -> Group:
        if name not in self.groups:
            raise ValueError(f"no such target group: {name!r} (there are: {', '.join(sorted(self.groups))})")
        return self.groups[name]

    def lag(self, source: str) -> pd.Timedelta:
        return self.lags.get(source, self.lags["default"])


def _list(x: Any) -> list[Any]:
    return [] if x is None else list(x) if isinstance(x, (list, tuple)) else [x]


def _covariates(name: str, c: dict[str, Any] | None) -> Covariates | None:
    if not c:
        return None
    fields = []
    for field, f in (c.get("fields") or {}).items():
        variables = tuple(str(v) for v in _list(f.get("variables", f.get("variable"))))
        how = str(f.get("how", "level"))
        if how not in HOWS or len(variables) != (2 if how == "speed" else 1):
            raise ValueError(
                f"group {name}: covariate {field!r} needs `how` of {HOWS} and one variable (two for speed)"
            )
        fields.append(Field(str(field), variables, how))
    if not c.get("source") or not fields:
        raise ValueError(f"group {name}: covariates need a source and fields")
    return Covariates(str(c["source"]), tuple(fields))


def _factors(by_model: dict[str, dict[Any, Any]] | None) -> dict[str, dict[int, float]]:
    return {str(m): {int(b): float(k) for b, k in by.items()} for m, by in (by_model or {}).items()}


def parse(doc: dict[str, Any]) -> Targets:
    quantiles = tuple(float(q) for q in doc["quantiles"])
    if list(quantiles) != sorted(set(quantiles)) or not all(0 < q < 1 for q in quantiles):
        raise ValueError("quantiles must rise and lie strictly between 0 and 1")
    if not {0.1, 0.5, 0.9} <= set(quantiles):
        raise ValueError("quantiles must hold 0.1, 0.5 and 0.9: the scores need them")
    lags = {str(k): pd.Timedelta(v) for k, v in (doc.get("publication_lag") or {}).items()}
    lags.setdefault("default", pd.Timedelta("1h"))
    groups = {}
    for name, g in doc["groups"].items():
        select = tuple(dict(s) for s in g["select"])
        for s in select:
            if "source" not in s or set(s) - _SELECTOR_KEYS:
                raise ValueError(f"group {name}: a selector needs a source and may hold only {sorted(_SELECTOR_KEYS)}")
        group = Group(
            name=name,
            title=g.get("title", name),
            enabled=bool(g.get("enabled", False)),
            step=pd.Timedelta(g["step"]),
            horizon=int(g["horizon"]),
            context=int(g["context"]),
            min_context=int(g["min_context"]),
            max_stale=int(g["max_stale"]),
            season=int(g["season"]),
            every=pd.Timedelta(g["every"]),
            offset=pd.Timedelta(g.get("offset", "0min")),
            models=tuple(g["models"]),
            select=select,
            history=tuple(_list(g.get("history"))),
            trial=tuple(_list(g.get("trial"))),
            shown=str(g.get("shown") or doc["reference"]),
            calibration=_factors(g.get("calibration")),
            calibration_part=_factors(g.get("calibration_part")),
            covariates=_covariates(name, g.get("covariates")),
            runoff=bool(g.get("runoff", False)),
            wells=bool(g.get("wells", False)),
            means=bool(g.get("means", False)),
            readings_every=pd.Timedelta(g["readings_every"]) if g.get("readings_every") else None,
            first_readings=int(g.get("first_readings", 0)),
            beside={str(s): str(gauge) for s, gauge in (g.get("beside") or {}).items()},
        )
        if group.runoff and RUNOFF_SOURCE not in lags:
            raise ValueError(f"group {name}: publication_lag must name {RUNOFF_SOURCE!r}, which drives the runoff")
        if group.wells and RUNOFF_SOURCE not in lags:
            raise ValueError(f"group {name}: publication_lag must name {RUNOFF_SOURCE!r}, whose weather the wells read")
        if group.covariates and group.covariates.source not in lags:
            # a provider's run is published hours after the time it is named by: never left to a default
            raise ValueError(f"group {name}: publication_lag must name {group.covariates.source!r}")
        named = {k for s in select for k in _list(s.get("keys"))}
        if not {*group.beside, *group.beside.values()} <= named or set(group.beside) & set(group.beside.values()):
            raise ValueError(f"group {name}: `beside` pairs two of its own series, a sensor and a gauge")
        if group.shown not in group.models:
            raise ValueError(f"group {name}: the model shown, {group.shown!r}, must be among its models")
        if set(group.trial) & set(group.models):
            raise ValueError(f"group {name}: a model on trial is not among its models, which the pages list")
        if group.calibration_part and not group.first_readings:
            raise ValueError(f"group {name}: calibration_part is for forecasts from the first readings of a step")
        for m, by in [*group.calibration.items(), *group.calibration_part.items()]:
            if set(by) - set(LEAD_BUCKETS) or not all(0.2 <= k <= 5 for k in by.values()):
                raise ValueError(f"group {name}: calibration of {m!r} needs lead buckets and factors from 0.2 to 5")
        if not 0 < group.min_context <= group.context or group.horizon < 1 or group.season < 1:
            raise ValueError(f"group {name}: lengths do not fit together")
        if doc["reference"] not in group.models:
            raise ValueError(f"group {name}: the reference model {doc['reference']!r} must be among its models")
        groups[name] = group
    keep = None
    if doc.get("retention"):
        r = doc["retention"]
        keep = Retention(
            pd.Timedelta(r["full"]),
            tuple(float(q) for q in r["quantiles"]),
            tuple(pd.Timedelta(x) for x in r["leads"]),
        )
        if keep.full < pd.Timedelta("8D") or 0.5 not in keep.quantiles or not set(keep.quantiles) <= set(quantiles):
            raise ValueError("retention: `full` of at least 8 days (a run must be scored first), quantiles with 0.5")
        if not keep.leads or min(keep.leads) <= pd.Timedelta(0):
            raise ValueError("retention: name the lead times that are kept")
    unfinished = {str(k): int(v) for k, v in (doc.get("unfinished") or {}).items()}
    if any(n < 1 for n in unfinished.values()):
        raise ValueError("unfinished: at least one value of a source")
    return Targets(quantiles, str(doc["reference"]), lags, groups, keep, unfinished)


@functools.cache
def load(path: Path = FILE) -> Targets:
    import yaml

    return parse(yaml.safe_load(path.read_text(encoding="utf-8")))


# The lowest value a forecast may say is the series' own where that is higher: a unit that stands still draws power
# (generation down to -50 MW), but what ELES publishes for Krško is never below 0 (D-175).
_COLUMNS = """
  r.series_id, r.key, s.name AS source, q.code AS quantity, r.unit, r.statistic, r.period, r.time_label,
  r.entity_id, e.type AS entity_type, ST_Y(ST_Centroid(e.geom)) AS lat, ST_X(ST_Centroid(e.geom)) AS lon,
  e.elevation_m, greatest(q.valid_min, (r.meta->>'valid_min')::float8) AS valid_min, q.valid_max
  FROM series r JOIN source s USING (source_id)
  LEFT JOIN quantity q USING (quantity_id) LEFT JOIN entity e USING (entity_id)
"""
_SELECT = (
    "SELECT"
    + _COLUMNS
    + """
 WHERE r.backend = 'db' AND s.name = %(source)s AND r.kind = ANY(%(kind)s)
   AND (%(keys)s::text[] IS NULL OR r.key = ANY(%(keys)s))
   AND (%(quantity)s::text[] IS NULL OR q.code = ANY(%(quantity)s))
   AND (%(statistic)s::text[] IS NULL OR r.statistic = ANY(%(statistic)s))
   AND (%(variable)s::text[] IS NULL OR r.variable = ANY(%(variable)s))
   AND (%(period)s::interval IS NULL OR r.period = %(period)s::interval)
 ORDER BY r.series_id
"""
)
# the same quantity at the same entity, from a source that may fill the context
_HISTORY = (
    "SELECT t.series_id AS target_id, coalesce(r.last_ts >= t.first_ts, false) AS reaches,"
    + _COLUMNS
    + """
  JOIN series t ON t.entity_id = r.entity_id AND t.quantity_id = r.quantity_id AND t.series_id <> r.series_id
 WHERE t.series_id = ANY(%(ids)s) AND s.name = ANY(%(sources)s) AND r.backend = 'db' AND r.kind = 'measured'
   AND r.time_label <> 'local_day' AND (r.period IS NULL OR r.period <= %(step)s)
 ORDER BY t.series_id, r.series_id
"""
)


def _info(row: dict[str, Any], history: tuple[SeriesInfo, ...] = ()) -> SeriesInfo:
    fields = {f.name for f in dataclasses.fields(SeriesInfo)} - {"history", "beside"}
    return SeriesInfo(**{k: v for k, v in row.items() if k in fields}, history=history)


def _as_means(info: SeriesInfo, group: Group) -> SeriesInfo:
    every = group.readings_every.to_pytimedelta() if group.readings_every is not None else None
    return dataclasses.replace(info, statistic="mean", period=info.period or every)


def check(info: SeriesInfo, step: pd.Timedelta) -> str | None:
    """Why a series cannot be put on a grid of this step; None when it can."""
    day = pd.Timedelta("1D")
    if info.time_label == "local_day" and not (
        step == day and info.period is not None and pd.Timedelta(info.period) == day
    ):
        return "it is labelled by local day"  # a pitfall of plan 13: never mixed with hourly targets
    if info.period is not None and pd.Timedelta(info.period) > step:
        return f"its period {info.period} is longer than the step"
    return None


def resolve(group: Group, conn: psycopg.Connection[Any]) -> list[SeriesInfo]:
    """The series of a group as they are in the registry now, each with its history series."""
    found: dict[int, dict[str, Any]] = {}
    with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
        for sel in group.select:
            params = {
                "source": sel["source"],
                "keys": _list(sel.get("keys")) or None,
                "quantity": _list(sel.get("quantity")) or None,
                "statistic": _list(sel.get("statistic")) or None,
                "variable": _list(sel.get("variable")) or None,
                "period": pd.Timedelta(sel["period"]).to_pytimedelta() if sel.get("period") else None,
                "kind": _list(sel.get("kind")) or ["measured"],
            }
            for row in cur.execute(_SELECT, params):
                found[row["series_id"]] = row
        history: dict[int, dict[str, list[SeriesInfo]]] = {}
        reaching: set[tuple[int, int]] = set()  # (target, history series that was still measured when it began)
        if group.history and found:
            params = {"ids": list(found), "sources": list(group.history), "step": group.step.to_pytimedelta()}
            for row in cur.execute(_HISTORY, params):
                history.setdefault(row["target_id"], {}).setdefault(row["source"], []).append(_info(row))
                if row["reaches"]:
                    reaching.add((row["target_id"], row["series_id"]))
    out = []
    remarks: dict[str, list[str]] = {}
    for series_id, row in sorted(found.items()):
        info = _info(row)
        why = check(info, group.step)
        if why:
            remarks.setdefault(f"left out, {why}", []).append(info.key)
            continue
        older: list[SeriesInfo] = []
        for source in group.history:
            candidates = history.get(series_id, {}).get(source, [])
            regular = [c for c in candidates if c.period is not None]
            if len(candidates) > 1 and len(regular) == 1:
                candidates = regular
            if len(candidates) > 1:  # an instrument that stopped years ago has nothing for the context
                current = [c for c in candidates if (series_id, c.series_id) in reaching]
                candidates = current if len(current) == 1 else candidates
            if len(candidates) > 1:  # which of them is the same thing? better none than a wrong one
                remarks.setdefault(f"several history series in {source}, none is used", []).append(info.key)
            elif candidates:
                older.append(candidates[0])
        if group.means:
            info = _as_means(info, group)
            older = [_as_means(h, group) for h in older]
        out.append(dataclasses.replace(info, history=tuple(older)))
    by_key = {s.key: s for s in out}
    out = [dataclasses.replace(s, beside=by_key.get(group.beside.get(s.key, ""))) for s in out]
    for remark, keys in remarks.items():
        log.warning("group %s: %d series %s (%s%s)", group.name, len(keys), remark, ", ".join(keys[:3]),
                    ", ..." if len(keys) > 3 else "")  # fmt: skip
    return out
