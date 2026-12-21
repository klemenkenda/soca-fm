"""Fit the net of ``river_net.py`` on ARSO's daily archive: writes ``river_net.npz``.

    python -m soca_fm.forecast.river_net_fit --out river_net.npz                  # needs the database, the lake and a GPU
    python -m soca_fm.forecast.river_net_fit --out held.npz --until 2018-12-31    # to be tested on the years after

Reads only. Run it after every new ``runoff.json``: the net is fitted to the flow those parameters simulate.

The past is that of ``runoff_fit.py``: daily discharge since 1995, ERA5-Land's rain and temperature, the flow
simulated from them. Every day of every gauge is an example: what was known at its end, and the three days
after. The loss is the pinball loss of every quantile, and an example counts ``1 + flow / 2`` (the highest of
its three days, in units of the mean, up to 20): a flood counts up to eleven times a day of mean flow and
more. Three nets from different starts are averaged. The number of rounds was chosen on 2019 to 2022.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from soca_fm.models.base import Array
from soca_fm.store import db

from . import _hbv, river_net, runoff, runoff_fit, targets
from .river_net import AHEAD, REACH, Net, State

log = logging.getLogger(__name__)
FIRST = "1995-01-01"
WIDTH, EMBEDDING, ROUNDS, BATCH, SEEDS = 256, 16, 5, 4096, 3
FLOWS = np.array([0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1, 1.5, 2, 3, 4, 6, 8, 11, 15, 20, 30])  # of the rating curve

_LEVELS = runoff_fit._DAILY.replace("'discharge'", "'water_level'")


def train(x: Array, d: Array, last: Array, gauge: Any, quantiles: list[float], gauges: int, seeds: int = SEEDS) -> tuple[Array, list[dict[str, Any]]]:  # fmt: skip
    """(scale, members). ``x``: [example, input]; ``d``: [example, AHEAD], the flow less the last known one ``last``."""
    import torch
    from torch import nn

    device = "cuda" if torch.cuda.is_available() else "cpu"
    scale = x.std(0) + 1e-6
    x_ = torch.tensor(x / scale, dtype=torch.float32, device=device)
    d_, last_ = (torch.tensor(a, dtype=torch.float32, device=device) for a in (d, last))
    g_ = torch.tensor(np.asarray(gauge), dtype=torch.long, device=device)
    tau = torch.tensor(quantiles, dtype=torch.float32, device=device)
    weight = 1 + 0.5 * (d_ + last_[:, None]).amax(1).clamp(0, 20)
    n, out = x.shape[1], AHEAD * len(quantiles)

    class Module(nn.Module):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.e, self.line, self.film = nn.Embedding(gauges, EMBEDDING), nn.Linear(n, out), nn.Linear(EMBEDDING, n)
            self.a, self.b, self.c = nn.Linear(n + EMBEDDING, WIDTH), nn.Linear(WIDTH, WIDTH), nn.Linear(WIDTH, out)
            self.drop = nn.Dropout(0.2)
            nn.init.zeros_(self.film.weight)
            nn.init.zeros_(self.film.bias)

        def forward(self, z: Any, g: Any) -> Any:
            e = self.e(g)
            h = self.drop(torch.relu(self.a(torch.cat([z.clamp(-REACH, REACH), e], -1))))
            h = self.c(self.drop(torch.relu(self.b(h))))
            return (self.line(z * (1 + self.film(e))) + h).unflatten(-1, (AHEAD, len(quantiles)))

    members = []
    for seed in range(seeds):
        torch.manual_seed(seed)
        m = Module().to(device)
        steps = max(len(x_) // BATCH, 1)
        size = min(BATCH, len(x_))
        opt = torch.optim.AdamW(m.parameters(), 1e-3, weight_decay=1e-2)
        plan = torch.optim.lr_scheduler.OneCycleLR(opt, 2e-3, total_steps=ROUNDS * steps + 1)
        for _ in range(ROUNDS):
            order = torch.randperm(len(x_), device=device)
            for k in range(steps):
                j = order[k * size : (k + 1) * size]
                miss = d_[j][..., None] - m(x_[j], g_[j])
                loss = (torch.maximum(tau * miss, (tau - 1) * miss).mean((1, 2)) * weight[j]).mean()
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(m.parameters(), 1.0)
                opt.step()
                plan.step()
        w = {k: v.detach().cpu().numpy().astype("float64") for k, v in m.state_dict().items()}
        members.append({"gauge": w["e.weight"], "wl": w["line.weight"], "bl": w["line.bias"], "wf": w["film.weight"],
                        "bf": w["film.bias"], "w1": w["a.weight"], "b1": w["a.bias"], "w2": w["b.weight"],
                        "b2": w["b.bias"], "w3": w["c.weight"], "b3": w["c.bias"]})  # fmt: skip
        log.info("net %d of %d", seed + 1, seeds)
    return np.asarray(scale, dtype="float64"), members


def later(a: Array) -> Array:
    """The AHEAD days after each day: [gauge, day, AHEAD]; NaN where the record has ended."""
    whole = np.concatenate([a, np.full((len(a), AHEAD), np.nan)], axis=1)
    return np.stack([whole[:, h : h + a.shape[1]] for h in range(1, AHEAD + 1)], -1)


def examples(s: State, y: Array, use: Any) -> tuple[Array, Array, Array, Any]:
    """(x, d, last, gauge) of every day in ``use`` whose flow, and that of the days after it, was measured (``y``)."""
    coming = [later(a) for a in (s.sim, s.rain, s.temp)]
    d = later(y) - y[..., None]
    ok = np.isfinite(d).all(-1) & np.isfinite(coming[0]).all(-1) & use[None]
    x = np.concatenate([river_net.features(s), river_net.ahead(s, *coming)], -1)
    return x[ok], d[ok], y[ok], np.broadcast_to(np.arange(len(y))[:, None], ok.shape)[ok]


def rating(flow: Array, level: Array) -> Array:
    """Water level at ``FLOWS``: the median of the days whose flow was near it, never falling; NaN where there were none."""
    out = np.full(len(FLOWS), np.nan)
    ok = np.isfinite(flow) & np.isfinite(level)
    for i, f in enumerate(FLOWS):
        near = ok & (np.abs(np.log(np.clip(flow, 1e-6, None) / f)) < 0.12)
        if near.sum() >= 3:
            out[i] = np.median(level[near])
    known = np.isfinite(out)
    out[known] = np.maximum.accumulate(out[known])
    return out


def archive() -> tuple[list[str], dict[str, list[str]], pd.DatetimeIndex, Array, Array, State]:
    """(codes, next upstream, days, mean flow, measured flow over the mean, water level) and the state of every day."""
    g = runoff.gauges()
    with db.connect() as conn:
        from soca_fm.infra import rivers

        placed, _open = rivers.place(conn)
        names = db.fetch_df(runoff_fit._GAUGES, {}, conn=conn).dropna(subset=["code"]).set_index("entity_id")["code"]
        ids = {q: db.fetch_df(sql, {}, conn=conn).drop_duplicates("entity_id").set_index("entity_id")["series_id"]
               for q, sql in (("flow", runoff_fit._DAILY), ("level", _LEVELS))}  # fmt: skip
        edges = db.fetch_df(runoff_fit._EDGES, {}, conn=conn)
    entity = {c: e for e, c in names.items() if e in placed}
    streams, _ = runoff_fit.catchments(edges, {e: (placed[e].edge, placed[e].frac) for e in entity.values()})
    who = [entity[c] for c in g.codes]
    ends, rain, temp = runoff_fit.era([streams[e] for e in who])
    a = ends.get_loc(pd.Timestamp("1992-10-01 06:00", tz="UTC"))
    ends, rain, temp = ends[a:], rain[:, a:], temp[:, a:]
    mm, _state, snow = _hbv.simulate(np, g.params, rain, temp, _hbv.pet(temp, (ends - runoff.STEP / 2).day_of_year.to_numpy()))  # fmt: skip
    day = pd.DatetimeIndex((ends - pd.Timedelta("1h")).floor("D"))
    days = pd.date_range(FIRST, "2024-12-31", freq="D", tz="UTC")

    def daily(x: Array, how: str) -> Array:
        return np.asarray(getattr(pd.DataFrame(x.T, index=day).groupby(level=0), how)().reindex(days).to_numpy().T)

    def measured(which: str) -> Array:
        have = [e for e in who if e in ids[which].index]
        wide = runoff_fit._wide([int(ids[which][e]) for e in have], FIRST, "2025-01-01").reindex(days).to_numpy().T
        out = np.full((len(who), len(days)), np.nan)
        out[[who.index(e) for e in have]] = wide
        return out

    flow, level = measured("flow"), measured("level")
    mean = np.nanmean(flow, axis=1)
    y, sim = flow / mean[:, None], daily(mm, "mean") * g.scale[:, None] / mean[:, None]
    whole = river_net.filled(y, sim)
    above, basin = river_net.upstream(whole, mean, g.codes, g.above)
    state = State(whole, sim, above, basin, daily(rain, "sum"), daily(temp, "mean"), daily(snow, "last"))
    return g.codes, g.above, days, mean, np.stack([y, level]), state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--until", default="2024-12-31", help="last day that is learnt from")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    codes, _above, days, mean, (y, level), state = archive()
    known = np.asarray(days <= pd.Timestamp(args.until, tz="UTC"))
    y = np.where(known, y, np.nan)  # not even as the days ahead of the last example
    use = known & (np.arange(len(days)) >= river_net.DAYS)
    x, d, last, gauge = examples(state, y, use)
    log.info("%d examples of %d inputs, %d gauges", *x.shape, len(codes))
    quantiles = list(targets.load().quantiles)
    scale, members = train(x, d, last, gauge, quantiles, len(codes))
    recent = np.asarray(days >= pd.Timestamp(args.until, tz="UTC") - pd.Timedelta("3650D")) & known
    levels = np.stack([rating(np.where(recent, a, np.nan), b) for a, b in zip(y, level, strict=True)])
    version = f"{runoff.gauges().version}+{dt.datetime.now(dt.UTC):%Y-%m-%d}"
    river_net.save(args.out, Net(codes, mean, quantiles, scale, members, levels, FLOWS, version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
