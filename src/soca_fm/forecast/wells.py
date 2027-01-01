"""Groundwater of the next seven days: what the wells are given, and the three models that answer (plan 13; D-121).

    f = wells.from_store(net, conn, issue_time)      # rain and temperature at every well, behind and ahead
    change = net.forecast(level, f)                  # [well, day ahead] in m, from the last known daily mean

**Three models, one mean** (``models/groundwater_mix.py``): an LSTM over 150 days, a small network over
numbers made of the past, and gradient-boosted trees fitted for each well. They were fitted on the daily
archive of 2005 to 2025 (``scripts/groundwater/``); here they are only evaluated, with numpy.

**Weather behind.** The rain of a day (UTC) is that of the six nearest of ARSO's stations: half-hourly sums
where they are in the store, else the differences of the live feed's running total. A day with fewer
than ``MIN_STATIONS`` stations, and the temperature of every day, come from ECMWF's own first day.
**Weather ahead**: ECMWF as issued, corrected as in the fit, for four days; from the fifth on the mean
rain and temperature of the season, because that is what the models were tested with.

**Water that goes down.** A snow and soil balance turns rain into recharge at three depths of soil, and both are
remembered for 1.5 days to a year (``MEMORY``). The balance is carried on from the end of the archive.

The weights are too large for the repository (some 20 MB). They lie in the data folder (``path``).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm.config import get_settings
from soca_fm.models.base import Array
from soca_fm.store import db

SOURCE = "ecmwf_opendata"
DAY = pd.Timedelta("1D")
AHEAD = 7
ISSUED = 4  # days ahead for which the provider's forecast is read
LENGTH, BACK = 150, 30  # days the LSTM looks at; of the levels only the newest BACK are used
LAGS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 14, 21, 30)
NEAR = (1, 2, 3, 5, 7, 14)  # days over which the change of the other wells of the aquifer is taken
TREES = (1, 2, 3, 5, 7)  # days ahead the trees were fitted for; those between are the mean of the two beside
MIN_STATIONS = 15
SOIL = np.array([40.0, 100.0, 200.0])  # mm of water three soils hold
MEMORY = np.exp(-1 / np.array([1.5, 4, 10, 25, 60, 150, 365]))
HELD = 10  # days a missing level is held
SPIKE = 3.0  # m off the median of its neighbours in time: not a level


class Leak(RuntimeError):
    """Weather from after the issue time."""


def path() -> Path:
    return get_settings().data_dir / "forecast" / "groundwater_mix.npz"


# ------------------------------------------------------------------ snow and soil
def pet(temp: Array, doy: Any) -> Array:
    """Potential evaporation, mm a day (Oudin), at 46.1 degrees north."""
    ph, d = np.radians(46.1), np.asarray(doy)
    de = 0.409 * np.sin(2 * np.pi * d / 365 - 1.39)
    ws = np.arccos(-np.tan(ph) * np.tan(de))
    sun = np.sin(ph) * np.sin(de) * ws + np.cos(ph) * np.cos(de) * np.sin(ws)
    return np.asarray(37.6 * (1 + 0.033 * np.cos(2 * np.pi * d / 365)) * sun / 2.45 * np.clip(temp + 5, 0, None) / 100)


@dataclasses.dataclass
class Ground:
    """At every well: snow [well], water in the soils [well, 3], what is remembered of rain and recharge [well, 4, 7]."""

    snow: Array
    soil: Array
    memory: Array

    def after(self, rain: Array, temp: Array, evap: Array) -> Ground:
        white = 1 / (1 + np.exp((temp - 0.8) / 0.6))
        snow = self.snow + rain * white
        melt = np.minimum(snow, np.clip(temp, 0, None) * 3.0)
        water = (rain * (1 - white) + melt)[:, None]
        through = water * np.clip(self.soil / SOIL, 0, 1) ** 2
        soil = self.soil + water - through
        over = np.clip(soil - SOIL, 0, None)
        soil = soil - over
        soil = np.clip(soil - evap[:, None] * np.clip(soil / (0.6 * SOIL), 0, 1), 0, None)
        new = np.concatenate([rain[:, None], through + over], axis=1)
        return Ground(snow - melt, soil, self.memory * MEMORY + new[:, :, None])


@dataclasses.dataclass
class Forcing:
    """Weather at every well. ``rain`` (mm) and ``temp`` (deg C): [well, day], the last day is the last whole one before
    the issue time; ``rain_ahead`` and ``temp_ahead``: [well, AHEAD]."""

    last: pd.Timestamp  # the start of the last day behind
    rain: Array
    temp: Array
    rain_ahead: Array
    temp_ahead: Array
    ground: list[Ground]  # after each of the last LENGTH days
    info: dict[str, Any]

    def coming(self) -> list[Ground]:
        out, g = [], self.ground[-1]
        for k in range(AHEAD):
            t = self.temp_ahead[:, k]
            g = g.after(self.rain_ahead[:, k], t, pet(t, (self.last.day_of_year + k) % 365 + 1))
            out.append(g)
        return out


# ------------------------------------------------------------------ the models
def _sigmoid(x: Array) -> Array:
    return np.asarray(1 / (1 + np.exp(-x)))


def _silu(x: Array) -> Array:
    return np.asarray(x * _sigmoid(x))


def _lstm(w: dict[str, Array], name: str, x: Array, h: Array, c: Array) -> tuple[Array, Array, Array]:
    """An LSTM layer as torch writes it: [case, step, feature] -> [case, step, unit], and its last state."""
    n = h.shape[1]
    from_x = x @ w[f"{name}.weight_ih_l0"].T + w[f"{name}.bias_ih_l0"]
    out = np.empty((*x.shape[:2], n))
    for t in range(x.shape[1]):
        z = from_x[:, t] + h @ w[f"{name}.weight_hh_l0"].T + w[f"{name}.bias_hh_l0"]
        i, f, o = _sigmoid(z[:, :n]), _sigmoid(z[:, n : 2 * n]), _sigmoid(z[:, 3 * n :])
        c = f * c + i * np.tanh(z[:, 2 * n : 3 * n])
        h = o * np.tanh(c)
        out[:, t] = h
    return out, h, c


def held(level: Array) -> Array:
    """Daily levels [well, day] without spikes, a missing one held for up to ``HELD`` days."""
    frame = pd.DataFrame(np.asarray(level, dtype="float64").T)
    middle = frame.rolling(5, center=True, min_periods=3).median()
    return np.asarray(frame.mask((frame - middle).abs() > SPIKE).ffill(limit=HELD).to_numpy().T)


def _own(a: Array) -> Array:
    return np.nan_to_num(a)


@dataclasses.dataclass(frozen=True)
class Net:
    w: dict[str, Array]
    codes: list[str]
    version: str

    @property
    def row(self) -> dict[str, int]:
        """The wells that can be forecast; one with too short a record in the archive only informs the others."""
        return {c: i for i, c in enumerate(self.codes) if self.w["old"][i]}

    def around(self, change: Array) -> Array:
        """For every well the mean of the other wells of its aquifer; nothing known: 0."""
        out = np.zeros(change.shape)
        aquifer = self.w["aq"]
        for a in np.unique(aquifer):
            i = np.flatnonzero(aquifer == a)
            if len(i) > 1:
                known = np.isfinite(change[i])
                one = np.where(known, change[i], 0)
                others = np.maximum(known.sum(0, keepdims=True) - known, 1)
                out[i] = (one.sum(0, keepdims=True) - one) / others
        return out

    def _inputs(self, level: Array, f: Forcing) -> dict[str, Array]:
        w = self.w
        y, unit = held(level), w["sd5"][:, None]
        if y.shape[1] <= max(LAGS):
            raise ValueError(f"levels of {max(LAGS) + 1} days are needed, there are {y.shape[1]}")
        now = y[:, -1:]
        coming = f.coming()
        turn = 2 * np.pi * f.last.day_of_year / 365.25
        n = len(y)
        rain, temp, first = f.rain, f.temp, f.ground[-1]
        lag = np.concatenate([y[:, -1 - k][:, None] for k in LAGS], axis=1)
        own = [(now - lag) / unit, (now + w["ground"][:, None] - w["clim"][:, None]) / w["sdl"][:, None]]
        near = [self.around((now - y[:, -1 - k][:, None]) / unit) for k in NEAR]
        season = [np.full((n, 1), np.sin(turn)), np.full((n, 1), np.cos(turn))]
        recent = [rain[:, -1 - k][:, None] / 10 for k in range(11)]
        recent += [rain[:, -k:].mean(1, keepdims=True) / 5 for k in range(2, 11)]
        recent += [temp[:, -1 - k][:, None] / 10 for k in range(4)]
        behind = first.memory.reshape(n, -1)
        ahead = np.stack([(g.memory - first.memory) for g in coming], axis=1)  # [well, day, 4, 7]
        return {
            "level": np.concatenate([*own, *near, *season], axis=1),
            "recent": np.concatenate(recent, axis=1),
            "behind": behind,
            "ahead": ahead,
            "soil": np.concatenate([first.soil / SOIL, first.snow[:, None] / 50], axis=1),
            "y": y,
            "memory_ahead": np.stack([g.memory[:, :, 0] for g in coming], axis=1),
        }

    def network(self, x: dict[str, Array], f: Forcing) -> Array:
        w, p, q = self.w, f.rain_ahead, f.temp_ahead
        n = len(p)
        day = [p[:, :1] / 10, p[:, :1] / 20, q[:, :1] / 10]
        parts = [x["level"], x["recent"], *day, x["behind"] / 20, x["soil"], x["ahead"].reshape(n, -1) / 10,
                 p / 10, q / 10, (w["sdl"] / w["sd5"])[:, None] / 3]  # fmt: skip
        z = np.clip(_own(np.concatenate(parts, axis=1)), -20, 20)
        z = np.clip((z - w["mu"]) / w["sd"], -8, 8)
        out = np.zeros((n, AHEAD))
        runs = _members(w, "mlp")
        for m in runs:
            e = m["e.weight"]
            v = z * (1 + e @ m["g.weight"].T + m["g.bias"])
            h = np.concatenate([v, e], axis=1)
            h = _silu(h @ m["f.0.weight"].T + m["f.0.bias"])
            h = _silu(h @ m["f.3.weight"].T + m["f.3.bias"])
            line = v @ m["lin.weight"].T + m["lin.bias"]
            line = line + np.einsum("ij,ijh->ih", v, m["own.weight"].reshape(n, -1, AHEAD)) / 4
            out += (line + h @ m["f.6.weight"].T + m["f.6.bias"] + m["o.weight"]) / len(runs)
        return out

    def sequence(self, x: dict[str, Array], f: Forcing) -> Array:
        w, y, n = self.w, x["y"], len(x["y"])
        unit = w["sd5"][:, None]
        days = pd.date_range(end=f.last, periods=LENGTH, freq="D")
        turn = 2 * np.pi * days.day_of_year.to_numpy() / 365.25
        level, step, near = np.zeros((n, LENGTH)), np.zeros((n, LENGTH)), np.zeros((n, LENGTH))
        change = (y[:, -BACK:] - y[:, -BACK - 1 : -1]) / unit
        level[:, -BACK:] = np.clip(_own((y[:, -BACK:] - y[:, -1:]) / unit / 5), -10, 10)
        level[:, :-BACK] = level[:, -BACK][:, None]
        step[:, -BACK + 1 :] = _own(change)[:, 1:]
        near[:, -BACK + 1 :] = self.around(change)[:, 1:]
        ground = f.ground[-LENGTH:]
        past = [level, step, f.rain[:, -LENGTH:] / 10, f.rain[:, -LENGTH - 1 : -1] / 10, f.temp[:, -LENGTH:] / 10, near,
                np.stack([g.snow for g in ground], axis=1) / 50]  # fmt: skip
        past += [np.stack([g.memory[:, i, 0] for g in ground], axis=1) / 10 for i in range(4)]
        past += [np.tile(np.sin(turn), (n, 1)), np.tile(np.cos(turn), (n, 1))]
        a = np.stack(past, axis=-1)
        b = np.concatenate([np.stack([f.rain_ahead, f.temp_ahead], -1) / 10, x["memory_ahead"] / 10], axis=-1)
        out = np.zeros((n, AHEAD))
        runs = _members(w, "lstm")
        for m in runs:
            e = m["e.weight"]
            size = m["o.weight"].shape[1]

            def wide(z: Array, e: Array = e) -> Array:
                return np.concatenate([z, np.repeat(e[:, None], z.shape[1], axis=1)], axis=-1)

            _, h, c = _lstm(m, "a", wide(a), np.zeros((n, size)), np.zeros((n, size)))
            q, _, _ = _lstm(m, "b", wide(b), h, c)
            line = np.clip(step[:, -10:], -10, 10) @ m["skip.weight"].T + m["skip.bias"]
            out += ((q @ m["o.weight"].T + m["o.bias"])[..., 0] + line) / len(runs)
        return out

    def trees(self, x: dict[str, Array], f: Forcing) -> Array:
        w, p, q, n = self.w, f.rain_ahead, f.temp_ahead, len(x["y"])
        out = np.zeros((n, AHEAD))
        well = np.arange(n)[:, None]
        for k, h in enumerate(TREES):
            v = [x["level"], x["ahead"][:, h - 1].reshape(n, -1) / 10, x["behind"] / 20, x["soil"], x["recent"],
                 p[:, :h] / 10, p[:, :h].sum(1, keepdims=True) / 20, q[:, :h] / 10]  # fmt: skip
            z = _own(np.concatenate(v, axis=1)).astype("float32")
            split, at_most, left, right, leaf = (w["tree." + s][k] for s in ("split", "thr", "left", "right", "leaf"))
            tree = np.arange(split.shape[1])[None, :]
            node = np.zeros((n, split.shape[1]), dtype="int64")
            while (node >= 0).any():
                here = np.maximum(node, 0)
                small = z[well, split[well, tree, here]] <= at_most[well, tree, here]
                node = np.where(node < 0, node, np.where(small, left[well, tree, here], right[well, tree, here]))
            out[:, h - 1] = leaf[well, tree, -node - 1].astype("float64").sum(axis=1)
        for h in (4, 6):
            out[:, h - 1] = (out[:, h - 2] + out[:, h]) / 2
        return out

    def parts(self, level: Array, f: Forcing) -> dict[str, Array]:
        """Each model's change from the last known daily mean, in m: [well, day ahead]."""
        x, unit = self._inputs(level, f), self.w["sd5"][:, None]
        return {k: getattr(self, k)(x, f) * unit for k in ("network", "sequence", "trees")}

    def forecast(self, level: Array, f: Forcing) -> Array:
        each = self.parts(level, f)
        return np.asarray(sum(each.values()) / len(each))

    def bands(self, change: Array, quantiles: list[float]) -> Array:
        """``change`` as quantiles: [well, day ahead, quantile]. What the mix missed by in the two years it was
        tested on: in units of the well's own mean miss at that lead, wider where it expects the water to move."""
        w = self.w
        size = np.abs(change) / w["miss"]
        which = np.stack([np.searchsorted(w["edges"][h], size[:, h]) for h in range(AHEAD)], axis=1)
        table = w["spread"][np.arange(AHEAD)[None, :], which]  # [well, day, stored quantile]
        have = w["quantiles"]
        out = np.stack([[np.interp(quantiles, have, d) for d in one] for one in table])
        return np.asarray(change[..., None] + out * w["miss"][..., None])


def _members(w: dict[str, Array], name: str) -> list[dict[str, Array]]:
    numbers = sorted({k.split(".")[1] for k in w if k.startswith(name + ".")})
    return [{k.split(".", 2)[2]: v for k, v in w.items() if k.startswith(f"{name}.{i}.")} for i in numbers]


def net(file: Path | None = None) -> Net:
    with np.load(file or path(), allow_pickle=False) as z:
        w = {k: z[k] for k in z.files}
    return Net(w, [str(c) for c in w["codes"]], str(w["version"]))


# ------------------------------------------------------------------ the store
_PLACES = """
SELECT r.series_id, r.key, ST_Y(ST_Centroid(e.geom)) AS lat, ST_X(ST_Centroid(e.geom)) AS lon
  FROM series r JOIN entity e USING (entity_id)
 WHERE r.key LIKE 'arso:meteo:halfhourly:%%:padavine' OR r.key LIKE 'arso:obs:%%:tp_12h_acc'
"""
_HALF_HOURS = """
SELECT series_id, ts AS day, mean * 48 AS mm FROM obs_1d
 WHERE series_id = ANY(%(ids)s) AND ts >= %(lo)s AND ts < %(hi)s AND n >= 44
"""
# The total runs on from 06 or 18 UTC. A reading less the one before it, where both are of the same run
_RUNNING = """
WITH x AS (
  SELECT series_id, ts, value, date_bin('12 hours', ts - interval '1 second', timestamptz '2000-01-01 06:00+00') AS run,
         lag(value) OVER o AS before, lag(ts) OVER o AS before_ts
    FROM obs WHERE series_id = ANY(%(ids)s) AND ts > %(lo)s AND ts <= %(hi)s AND flag <> 4
  WINDOW o AS (PARTITION BY series_id ORDER BY ts))
SELECT series_id, date_trunc('day', ts - interval '1 second', 'UTC') AS day,
       sum(CASE WHEN before_ts > run AND value >= before THEN value - before ELSE value END) AS mm
  FROM x WHERE before_ts IS NOT NULL GROUP BY 1, 2
 HAVING count(DISTINCT date_bin('30 minutes', ts - interval '1 second', timestamptz '2000-01-01 00:00+00')) >= 40
"""
_GRID = """
SELECT r.series_id, r.key, r.variable FROM series r JOIN source s USING (source_id)
 WHERE s.name = %(source)s AND r.variable IN ('tp', '2t')
"""
_RUNS = """
SELECT r.issue_time, v.valid_ts, v.series_id, v.value
  FROM forecast_run r JOIN forecast_value v USING (run_id)
 WHERE v.series_id = ANY(%(ids)s) AND v.q = -1 AND r.scenario_run_id IS NULL AND r.status = 'done'
   AND r.issue_time >= %(lo)s AND r.issue_time <= %(hi)s AND v.valid_ts >= %(lo)s
   AND v.valid_ts <= r.issue_time + CASE WHEN r.issue_time >= %(whole)s THEN interval '7 days' ELSE interval '2 days' END
"""


@dataclasses.dataclass
class Store:
    """What was read: the rain of the stations by day, and the provider's runs."""

    places: pd.DataFrame  # series_id, lat, lon, live
    rain: pd.DataFrame  # series_id, day, mm
    grid: pd.DataFrame  # series_id, variable, lat, lon
    runs: dict[pd.Timestamp, pd.DataFrame]  # by the name of the run: valid_ts x series_id


def loaded(net: Net, conn: psycopg.Connection[Any] | None, first: pd.Timestamp, last: pd.Timestamp) -> Store:
    """Everything that issue times from ``first`` to ``last`` need."""
    begin = pd.Timestamp(str(net.w["end"]), tz="UTC") + DAY
    places = db.fetch_df(_PLACES, conn=conn).dropna(subset=["lat", "lon"])
    places["live"] = places["key"].str.startswith("arso:obs:")
    span = {"lo": begin.to_pydatetime(), "hi": last.floor("D").to_pydatetime()}
    rain = [
        db.fetch_df(sql, {"ids": places.loc[places["live"] == live, "series_id"].tolist(), **span}, conn=conn)
        for sql, live in ((_HALF_HOURS, False), (_RUNNING, True))
    ]
    grid = db.fetch_df(_GRID, {"source": SOURCE}, conn=conn)
    at = grid["key"].str.extract(r":(-?[\d.]+)_(-?[\d.]+):").astype("float64")
    grid = grid.assign(lat=at[0], lon=at[1]).dropna(subset=["lat", "lon"])
    rows = db.fetch_df(_RUNS, {"ids": grid["series_id"].tolist(), "lo": (begin - DAY).to_pydatetime(),
                               "hi": last.to_pydatetime(), "whole": (first - 3 * DAY).to_pydatetime()}, conn=conn)  # fmt: skip
    for c in ("issue_time", "valid_ts"):
        rows[c] = pd.to_datetime(rows[c], utc=True)
    fallen = pd.concat(rain, ignore_index=True)
    fallen["day"] = pd.to_datetime(fallen["day"], utc=True)
    runs = {
        pd.Timestamp(k): part.pivot(index="valid_ts", columns="series_id", values="value")
        for k, part in rows.groupby("issue_time", sort=True)
    }
    return Store(places, fallen, grid, runs)


def _distance(net: Net, lat: Any, lon: Any) -> Array:
    km: Array = np.hypot(
        (net.w["lat"][:, None] - np.asarray(lat, dtype="float64")) * 111,
        (net.w["lon"][:, None] - np.asarray(lon, dtype="float64")) * 77,
    )
    return km


def station_rain(net: Net, s: Store, days: pd.DatetimeIndex) -> tuple[Array, Array]:
    """Rain at every well from the six stations nearest to it that measured that day, and how many measured."""
    table = s.rain.pivot(index="day", columns="series_id", values="mm").reindex(days)
    p = s.places.set_index("series_id").loc[table.columns]
    d = _distance(net, p["lat"], p["lon"])
    live = p["live"].to_numpy()
    lat, lon = p["lat"].to_numpy(dtype="float64"), p["lon"].to_numpy(dtype="float64")
    twin = np.hypot((lat[:, None] - lat) * 111, (lon[:, None] - lon) * 77) < 1.0  # the same place in both records
    out, count = np.full((len(d), len(days)), np.nan), np.zeros(len(days), dtype="int64")
    for t, mm in enumerate(table.to_numpy(dtype="float64")):
        g = np.isfinite(mm)
        g &= ~(live & (twin & (g & ~live)[None, :]).any(axis=1))
        count[t] = g.sum()
        if count[t] < MIN_STATIONS:
            continue
        near = d[:, g]
        weight = np.where(near <= np.sort(near, axis=1)[:, 5][:, None], 1 / (near + 2) ** 2, 0)
        out[:, t] = weight @ mm[g] / weight.sum(axis=1) * net.w["k"]
    return out, count


class _Provider:
    """The provider's days at the wells, each from the newest run that had begun and may be read."""

    def __init__(self, net: Net, s: Store, cutoff: pd.Timestamp):
        self.names = [k for k in sorted(s.runs, reverse=True) if k <= cutoff]
        self.runs = s.runs
        self.weights: dict[str, tuple[list[int], Array]] = {}
        for v, part in s.grid.groupby("variable"):
            d = _distance(net, part["lat"], part["lon"])
            order = np.sort(d, axis=1)[:, min(9, d.shape[1] - 1)][:, None]
            self.weights[str(v)] = (part["series_id"].tolist(), np.where(d <= order, 1 / (d + 3) ** 2, 0))
        self.newest: pd.Timestamp | None = None

    def _wells(self, variable: str, values: pd.Series) -> Array:
        ids, w = self.weights[variable]
        z = values.reindex(ids).to_numpy(dtype="float64")
        g = np.isfinite(z)
        total = w[:, g].sum(axis=1)
        full = w.sum(axis=1)
        mean: Array = np.where(total > 0.05 * full, w[:, g] @ z[g] / np.maximum(total, 1e-12), np.nan)
        return mean

    def day(self, start: pd.Timestamp) -> tuple[Array, Array] | None:
        """Rain (mm) and temperature (deg C) of the day that starts at ``start``; None: no run has it."""
        rain_ids, warm_ids = self.weights["tp"][0], self.weights["2t"][0]
        for name in self.names:
            if name > start:
                continue
            if start - name > 5 * DAY:
                break
            run, end = self.runs[name], start + DAY
            if end not in run.index or (name < start and start not in run.index):
                continue
            total = run.loc[end].reindex(rain_ids)
            if name < start:
                total = total - run.loc[start].reindex(rain_ids)
            inside = run[(run.index > start) & (run.index <= end)].reindex(columns=warm_ids)
            rain = self._wells("tp", total) * 1000
            temp = self._wells("2t", inside.mean())
            if np.isfinite(rain).all() and np.isfinite(temp).all():
                self.newest = name if self.newest is None else max(self.newest, name)
                return np.clip(rain, 0, None), temp - 273.15
        return None


def forcing(net: Net, s: Store, issue: pd.Timestamp, cutoff: pd.Timestamp | None = None) -> Forcing:
    """The weather at the wells as known at ``issue``; ``cutoff``: the newest run that may be read."""
    w = net.w
    today, limit = issue.floor("D"), min(issue, cutoff if cutoff is not None else issue)
    begin = pd.Timestamp(str(w["end"]), tz="UTC") + DAY
    days = pd.date_range(begin, today - DAY, freq="D")
    if len(days) <= LENGTH:
        raise ValueError(f"the balance starts on {begin:%Y-%m-%d}: too late for {issue}")
    provider = _Provider(net, s, limit)
    rain, stations = station_rain(net, s, days)
    temp = np.full(rain.shape, np.nan)

    def corrected(p: Array, k: int) -> Array:
        slope, more = w["mos"][k]
        return np.asarray(np.clip(p * slope + more * (p > 0.3), 0, None))

    from_provider = 0
    for t, d in enumerate(days):
        got = provider.day(d)
        season = (d.day_of_year - 1) % 366
        if got is None:
            temp[:, t] = w["ct"][season]
        else:
            temp[:, t] = got[1] + w["bt"][:, 0]
        if not np.isfinite(rain[:, t]).all():
            from_provider += 1
            rain[:, t] = corrected(got[0], 0) if got is not None else w["cr"][season]
    ahead, warm = np.empty((len(rain), AHEAD)), np.empty((len(rain), AHEAD))
    issued = 0
    for k in range(AHEAD):
        d = today + k * DAY
        got = provider.day(d) if k < ISSUED else None
        if got is not None:
            ahead[:, k], warm[:, k] = corrected(got[0], k), got[1] + w["bt"][:, k]
            issued += 1
        else:
            season = (d.day_of_year - 1) % 366
            ahead[:, k], warm[:, k] = w["cr"][season], w["ct"][season]
    if not issued:
        raise ValueError(f"no ECMWF run covers the days after {issue}")
    if provider.newest is not None and provider.newest > limit:
        raise Leak(f"the weather of {issue} is of a run of {provider.newest}, after {limit}")
    g = Ground(w["sn"], w["so"], w["F"])
    ground = []
    for t, d in enumerate(days):
        g = g.after(rain[:, t], temp[:, t], pet(temp[:, t], d.day_of_year))
        ground.append(g)
    info = {
        "source": SOURCE,
        "label": "as_issued",
        "cutoff": limit.isoformat(),
        "newest_run": provider.newest.isoformat() if provider.newest is not None else None,
        "days_ahead_issued": issued,
        "rain_stations": int(stations[-1]),
        "days_without_stations": from_provider,
    }
    return Forcing(days[-1], rain, temp, ahead, warm, ground[-LENGTH:], info)


@dataclasses.dataclass
class Wells:
    """The models and the weather, read once for one issue time or for a whole back-test."""

    net: Net
    store: Store

    def at(self, issue: pd.Timestamp, cutoff: pd.Timestamp | None = None) -> tuple[Net, Forcing]:
        return self.net, forcing(self.net, self.store, issue, cutoff)


def from_store(conn: psycopg.Connection[Any] | None, first: pd.Timestamp, last: pd.Timestamp | None = None) -> Wells:
    n = net()
    return Wells(n, loaded(n, conn, first, last if last is not None else first))
