"""Find the catchment of every river gauge and fit its snow-and-runoff model: writes ``runoff.json``.

    python -m soca_fm.forecast.runoff_fit --out runoff.json          # needs the database, the lake and a GPU

Reads only. Run it again when ARSO's gauges or the register of waters change, or to fit on newer years;
the file is then replaced in the repository like any other code.

1. **Catchment.** From the place of the gauge on ``river_edge`` (``infra/rivers.py``) up every stream that
   flows to it. Its streams, by their length, share the weather of the four points nearest to each.
2. **Fit.** Daily discharge of ARSO's archive against the model driven by ERA5-Land (Copernicus, CC BY),
   16 years taken from 1995 to 2018, each pair after a year to warm up. The score is half Kling-Gupta
   efficiency of the flow and half Nash-Sutcliffe efficiency of its square root, so that floods and low
   flow both count. Search: 256 sets of parameters per gauge and round, drawn around the best 24 of
   the round before. All gauges at once.
3. **ECMWF against ERA5-Land.** One factor for rain and one difference for temperature per gauge, from
   the first days of its runs since March 2024, because the fit knows only ERA5-Land.
4. **Check** on 2019 to 2024, years the fit has not seen: ``kge`` of every gauge.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import logging
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from soca_fm.auth import Access
from soca_fm.infra import rivers
from soca_fm.models.base import Array
from soca_fm.store import db, read

from . import _hbv, runoff
from .targets import RUNOFF_SOURCE
from .weather import _IN_KEY

log = logging.getLogger(__name__)
WINDOWS = (1995, 1998, 2001, 2004, 2007, 2010, 2013, 2015)  # three years from 1 October of each
CHECK = ("2019-01-01", "2024-12-31")
MIN_DAYS = 1000  # of discharge in the windows; a gauge with fewer is not fitted
POPULATION, BEST = 256, 24

_GAUGES = """
SELECT DISTINCT e.entity_id, e.name, substring(r.key from '^arso:hydro:surface:(\\d+):') AS code
  FROM series r JOIN source s USING (source_id) JOIN quantity q USING (quantity_id) JOIN entity e USING (entity_id)
 WHERE s.name = 'arso_live' AND q.code IN ('discharge', 'water_level')
"""
_DAILY = """
SELECT r.series_id, r.entity_id FROM series r JOIN source s USING (source_id) JOIN quantity q USING (quantity_id)
 WHERE s.name = 'arso_hydro' AND q.code = 'discharge' AND r.period = '1 day'
"""
_EDGES = """
SELECT edge_id, src_node, dst_node, length_m, ST_Y(ST_LineInterpolatePoint(geom, 0.5)) AS lat,
       ST_X(ST_LineInterpolatePoint(geom, 0.5)) AS lon FROM river_edge
"""
_ERA = """
SELECT r.series_id, r.variable, ST_Y(ST_Centroid(e.geom)) AS lat, ST_X(ST_Centroid(e.geom)) AS lon
  FROM series r JOIN source s USING (source_id) JOIN entity e USING (entity_id)
 WHERE s.name = 'copernicus_cds' AND r.key LIKE 'cds:era5land_ts:%%' AND r.variable IN ('tp', 't2m')
"""


def catchments(
    edges: pd.DataFrame, placed: dict[int, tuple[int, float]]
) -> tuple[dict[int, Array], dict[int, list[int]]]:
    """({gauge: its streams as rows of lat, lon, metres}, {gauge: the gauges next above it}).

    ``edges``: edge_id, src_node, dst_node, length_m, lat, lon; ``placed``: {gauge: (edge, fraction along it)}."""
    into: dict[int, list[int]] = collections.defaultdict(list)
    for e, node in zip(edges["edge_id"], edges["dst_node"], strict=True):
        into[int(node)].append(int(e))
    source = dict(zip(edges["edge_id"], edges["src_node"], strict=True))
    on: dict[int, list[tuple[float, int]]] = collections.defaultdict(list)
    for g, (e, frac) in placed.items():
        on[e].append((frac, g))
    by_edge = edges.set_index("edge_id")[["lat", "lon", "length_m"]]
    streams: dict[int, Array] = {}
    every: dict[int, list[int]] = {}
    for g, (start, frac) in placed.items():
        seen, todo, above = {start}, [start], []
        while todo:
            e = todo.pop()
            above += [h for f, h in on.get(e, []) if h != g and (e != start or f < frac)]
            for n in into[int(source[e])]:
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        streams[g], every[g] = by_edge.loc[sorted(seen)].to_numpy(dtype="float64"), above
    # next above: not above another gauge that is itself above
    return streams, {g: [a for a in v if not any(a in every[b] for b in v if b != a)] for g, v in every.items()}


def shares(streams: Array, lat: Array, lon: Array) -> Array:
    """How much each weather point counts for a catchment: every stream takes its four nearest points."""
    km = np.hypot((streams[:, :1] - lat[None]) * 111.2, (streams[:, 1:2] - lon[None]) * 77.2)
    near = np.argsort(km, axis=1)[:, :4]
    w = 1 / (np.take_along_axis(km, near, axis=1) + 3) ** 2
    w = w / w.sum(axis=1, keepdims=True) * streams[:, 2:]
    out = np.zeros(len(lat))
    np.add.at(out, near.ravel(), w.ravel())
    return np.asarray(out / out.sum())


def _wide(ids: list[int], start: str, end: str) -> pd.DataFrame:
    frames = []
    for i in ids:
        got = read.read_series([i], pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC"), access=Access.system())
        frames.append(got.set_index("ts")["value"].rename(i))
    return pd.concat(frames, axis=1)


def era(streams: list[Array]) -> tuple[pd.DatetimeIndex, Array, Array]:
    """Six-hourly rain (mm) and temperature (°C) of the catchments since 1990, from ERA5-Land."""
    points = db.fetch_df(_ERA, {}).sort_values(["lat", "lon"])
    rain, temp = points[points["variable"] == "tp"], points[points["variable"] == "t2m"]
    w = np.stack([shares(s, rain["lat"].to_numpy("float64"), rain["lon"].to_numpy("float64")) for s in streams])
    p = (
        _wide(rain["series_id"].tolist(), "1990-01-01", "2100-01-01")
        .resample("6h", closed="right", label="right")
        .sum()
    )
    t = (
        _wide(temp["series_id"].tolist(), "1990-01-01", "2100-01-01")
        .resample("6h", closed="right", label="right")
        .mean()
    )
    ends = p.index.intersection(t.index)
    warm = t.loc[ends].interpolate().bfill().to_numpy() - 273.15
    return pd.DatetimeIndex(ends), (p.loc[ends].clip(lower=0).to_numpy() * 1000 @ w.T).T, (warm @ w.T).T


def kge(sim: Array, obs: Array) -> Array:
    """Kling-Gupta efficiency per row; 1 is perfect, the mean flow scores -0.41."""
    sim = np.where(np.isfinite(obs), sim, np.nan)
    ms, mo = np.nanmean(sim, axis=1), np.nanmean(obs, axis=1)
    ss, so = np.nanstd(sim, axis=1), np.nanstd(obs, axis=1)
    r = np.nanmean((sim - ms[:, None]) * (obs - mo[:, None]), axis=1) / (ss * so)
    return np.asarray(1 - np.sqrt((r - 1) ** 2 + (ss / so - 1) ** 2 + (ms / mo - 1) ** 2))


def fit(ends: pd.DatetimeIndex, rain: Array, temp: Array, days: pd.DatetimeIndex, obs: Array, rounds: int = 20) -> tuple[Array, Array, Array]:  # fmt: skip
    """(parameters in 0..1 [gauge, parameter], scale, score). ``obs``: daily discharge, [gauge, day]."""
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(0)
    n_days, warm = 3 * 365, 365
    starts = [pd.Timestamp(y, 10, 1, tz="UTC") for y in WINDOWS]
    evap = _hbv.pet(temp, (ends - runoff.STEP / 2).day_of_year.to_numpy())

    def cut(a: Array) -> Any:
        parts = [a[:, (i := ends.get_loc(s + runoff.STEP)) : i + n_days * 4] for s in starts]
        return torch.tensor(np.stack(parts, 1).astype("float32"), device=device)[:, None]

    force = [cut(a) for a in (rain, temp, evap)]
    o = np.stack([obs[:, days.get_loc(s) + warm : days.get_loc(s) + n_days] for s in starts], 1).reshape(len(obs), -1)
    seen = torch.tensor(np.isfinite(o).astype("float32"), device=device)[:, None]
    o_ = torch.tensor(np.nan_to_num(o).astype("float32"), device=device)[:, None]
    n = seen.sum(-1).clamp(min=1)

    def moments(x: Any) -> tuple[Any, Any]:
        mean = (x * seen).sum(-1) / n
        return mean, (x - mean[..., None]) * seen

    def score(q: Any) -> tuple[Any, Any]:
        scale = o_.sum(-1) / (q * seen).sum(-1).clamp(min=1e-6)  # the volumes agree by construction
        q = q * scale[..., None]
        (_, a), (_, b) = moments(q), moments(o_)
        va, vb = (a**2).sum(-1), (b**2).sum(-1).clamp(min=1e-9)
        r = (a * b).sum(-1) / (va * vb).sqrt().clamp(min=1e-9)
        good = 1 - ((r - 1) ** 2 + ((va / vb).sqrt() - 1) ** 2).sqrt()
        root = o_.clamp(min=0).sqrt()
        _, c = moments(root)
        nse = 1 - (((q.clamp(min=0).sqrt() - root) * seen) ** 2).sum(-1) / (c**2).sum(-1).clamp(min=1e-9)
        return torch.nan_to_num((good + nse) / 2, nan=-9.0), scale

    def model(u: Any) -> Any:
        p, state, out = _hbv.scaled(torch, u[:, :, None, :]), None, []
        for d in range(n_days):
            rain_, temp_, evap_ = (x[..., d * 4 : d * 4 + 4] for x in force)
            q, state, _ = _hbv.simulate(torch, p, rain_, temp_, evap_, state)
            if d >= warm:
                out.append(q.mean(-1))
        return torch.stack(out, -1).flatten(2)

    g, size = len(obs), len(_hbv.BOUNDS)
    at = torch.arange(g, device=device)
    mean, sd = torch.full((g, 1, size), 0.5, device=device), torch.full((g, 1, size), 0.3, device=device)
    best, scale = torch.full((g,), -9.0, device=device), torch.ones(g, device=device)
    found = torch.full((g, size), 0.5, device=device)
    with torch.inference_mode():
        for k in range(rounds):
            u = torch.rand(g, POPULATION, size, device=device)
            if k:
                u = (mean + sd * torch.randn_like(u)).clamp(0, 1)
                u[:, 0] = found
            s, sc = score(model(u))
            top = torch.gather(u, 1, s.topk(BEST, 1).indices[..., None].expand(-1, -1, size))
            mean = 0.8 * top.mean(1, keepdim=True) + 0.2 * mean
            sd = (0.8 * top.std(1, keepdim=True) + 0.2 * sd).clamp(min=0.004)
            value, i = s.max(1)
            up = value > best
            best, scale = torch.where(up, value, best), torch.where(up, sc[at, i], scale)
            found = torch.where(up[:, None], u[at, i], found)
            log.info("round %d of %d: median score %.3f", k + 1, rounds, float(best.median()))
    return found.cpu().numpy().astype("float64"), scale.cpu().numpy().astype("float64"), best.cpu().numpy()


def against_ecmwf(g: runoff.Gauges, ends: pd.DatetimeIndex, rain: Array, temp: Array) -> tuple[Array, Array]:
    """(factor of rain, difference of temperature) that bring ECMWF's first days to ERA5-Land's."""
    first, last = pd.Timestamp("2024-03-01", tz="UTC"), ends[-1] - pd.Timedelta("1D")
    with db.connect() as conn:
        got = runoff.loaded(pd.Timedelta("0h"), conn, last, last, spin=last - first, g=g)
    p = [np.zeros((len(g.codes), 0))] * 2
    q = [np.zeros((len(g.codes), 0))] * 2
    for _name, start, r, t in got.runs:
        i = ends.get_indexer(pd.DatetimeIndex([start]))[0]
        if i >= 0 and i + 4 <= len(ends):
            p = [np.hstack([p[0], rain[:, i : i + 4]]), np.hstack([p[1], r[:, :4]])]
            q = [np.hstack([q[0], temp[:, i : i + 4]]), np.hstack([q[1], t[:, :4]])]
    return p[0].sum(axis=1) / p[1].sum(axis=1), (q[0] - q[1]).mean(axis=1)


def build(rounds: int) -> dict[str, Any]:
    with db.connect() as conn:
        placed, _open = rivers.place(conn)
        gauges = db.fetch_df(_GAUGES, {}, conn=conn).dropna(subset=["code"]).set_index("entity_id")
        daily = db.fetch_df(_DAILY, {}, conn=conn).drop_duplicates("entity_id").set_index("entity_id")["series_id"]
        edges = db.fetch_df(_EDGES, {}, conn=conn)
        grid = db.fetch_df(runoff._SERIES, {"source": RUNOFF_SOURCE}, conn=conn)["key"].str.extract(_IN_KEY)
    here = {g: (p.edge, p.frac) for g, p in placed.items() if g in gauges.index}
    streams, above = catchments(edges, here)
    ids = [g for g in sorted(here) if g in daily.index]
    ends, rain, temp = era([streams[g] for g in ids])
    days = pd.date_range("1995-01-01", CHECK[1], freq="D", tz="UTC")
    table = _wide([int(daily[g]) for g in ids], "1995-01-01", "2025-01-01").reindex(days)
    obs = table.to_numpy(dtype="float64").T
    fitted = np.zeros(len(ids))
    for y in WINDOWS:
        a = days.get_loc(pd.Timestamp(y + 1, 10, 1, tz="UTC"))
        fitted += np.isfinite(obs[:, a : a + 2 * 365]).sum(axis=1)
    keep = np.flatnonzero(fitted >= MIN_DAYS)
    ids, rain, temp, obs = [ids[i] for i in keep], rain[keep], temp[keep], obs[keep]
    log.info("%d gauges with a catchment and discharge", len(ids))
    unit, scale, _score = fit(ends, rain, temp, days, obs, rounds)
    p = _hbv.scaled(np, unit)

    a = ends.get_loc(pd.Timestamp("2016-10-01 06:00", tz="UTC"))
    mm, _state, _snow = _hbv.simulate(np, p, rain[:, a:], temp[:, a:],
                                      _hbv.pet(temp[:, a:], (ends[a:] - runoff.STEP / 2).day_of_year.to_numpy()))  # fmt: skip
    day = (ends[a:] - pd.Timedelta("1h")).floor("D")
    sim = (
        pd.DataFrame(mm.T * scale, index=day).groupby(level=0).mean().reindex(pd.date_range(*CHECK, freq="D", tz="UTC"))
    )
    seen = obs[:, days.get_loc(pd.Timestamp(CHECK[0], tz="UTC")) :]
    good = np.where(np.isfinite(seen).sum(axis=1) >= 365, kge(sim.to_numpy().T, seen), np.nan)

    points = grid.astype("float64").drop_duplicates()
    points = points[(points * 4 % 1 == 0).all(axis=1)].to_numpy()  # today's grid of 0.25 degrees
    codes = gauges["code"].to_dict()
    out: dict[str, Any] = {}
    for i, g in enumerate(ids):
        w = shares(streams[g], points[:, 0], points[:, 1])
        out[codes[g]] = {
            "name": gauges["name"][g],
            "streams_km": round(float(streams[g][:, 2].sum() / 1000), 1),
            "kge": None if np.isnan(good[i]) else round(float(good[i]), 2),
            "scale": float(f"{scale[i]:.5g}"),
            "rain": 1.0,
            "temp": 0.0,
            "params": {k: float(f"{p[k][i]:.4g}") for k in _hbv.BOUNDS},
            "points": {
                f"{la:g}_{lo:g}": round(float(x), 4) for (la, lo), x in zip(points, w, strict=True) if x > 0.002
            },
            "above": sorted(codes[h] for h in above[g]),
        }
    doc = {"version": dt.datetime.now(dt.UTC).strftime("%Y-%m-%d"), "gauges": out}
    order = [sorted(out).index(codes[g]) for g in ids]
    factor, warmer = against_ecmwf(runoff.parse(doc), ends, rain[np.argsort(order)], temp[np.argsort(order)])
    for i, c in enumerate(sorted(out)):
        out[c]["rain"], out[c]["temp"] = round(float(factor[i]), 3), round(float(warmer[i]), 2)
    log.info("KGE 2019-2024 (10, 50, 90 %%): %s", np.nanquantile(good, [0.1, 0.5, 0.9]).round(2).tolist())
    doc["gauges"] = {c: out[c] for c in sorted(out)}
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rounds", type=int, default=20)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    doc = build(args.rounds)
    head, tail = json.dumps({"version": doc["version"]})[:-1], []
    for code, g in doc["gauges"].items():  # a line per gauge, so that a new fit can be compared with the old one
        tail.append(f'  "{code}": {json.dumps(g, ensure_ascii=False)}')
    args.out.write_text(head + ', "gauges": {\n' + ",\n".join(tail) + "\n}}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
