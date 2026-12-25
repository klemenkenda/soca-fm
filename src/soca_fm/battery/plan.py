"""The best plan of a battery for prices that are known, as a linear program (D-200). HiGHS solves it.

Quarter-hours. The battery is ``KWH`` large; what comes out is divided by it. It buys and sells at the price of the day
before, pays the network charge for what it buys, and may take no more power in a block than was agreed for it.

With panels behind the same connection (``Sun``, D-230) it may also be filled from them, which pays neither the price nor
the network charge; what goes out of the battery and straight from the panels has to fit through the connection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

Array = npt.NDArray[np.float64]
KWH = 100.0
STEP = 0.25  # hours
ROUND_TRIP = 0.88
WAY = ROUND_TRIP**0.5  # of what is taken in or given out
CYCLES = 2.0  # a day, at most
TINY = 1e-3


@dataclass(frozen=True)
class Charge:
    """The network charge of the steps: the block of each (0 to 4), EUR/kWh of each, EUR a year for a kW in each block."""

    block: npt.NDArray[np.int64]
    energy: Array
    power: Array


@dataclass(frozen=True)
class Sun:
    """What the panels can give in each step, kW, and the most that may go out through the connection, kW."""

    power: Array
    way_out: float


@dataclass(frozen=True)
class Plan:
    taken: Array  # kW from the grid
    given: Array  # kW out of the battery to the grid
    limits: Array | None  # kW agreed for each block
    stored: Array | None = None  # kW from the panels into the battery
    direct: Array | None = None  # kW from the panels to the grid; what is in neither was cut


def solve(
    price: Array,
    day: npt.NDArray[np.int64],
    kw: float,
    fee: float,
    charge: Charge | None = None,
    limits: Array | None = None,
    *,
    smallest: float = 0.0,
    overnight: bool = False,
    switch: bool = False,
    sun: Sun | None = None,
) -> Plan:
    """The plan that earns most.

    ``price``: EUR/kWh. ``day``: the number of the day of each step, from 0. ``fee``: EUR/kWh bought. ``limits``: kW of
    each block; without them (and with a charge) the program chooses them too, each at least ``smallest`` times ``kw``.
    ``overnight``: energy may be kept over midnight. ``switch``: never in and out at once, which a plain program does
    when the price is below zero, to waste energy.
    """
    import highspy  # here: only the job needs it

    n, days = len(price), int(day[-1]) + 1
    at = np.arange(n)
    free = charge is not None and limits is None
    taken, given, level = at, at + n, at + 2 * n
    on = at + 3 * n
    agreed = np.arange(5) + 3 * n + (n if switch else 0)
    columns = 3 * n + (n if switch else 0) + (5 if free else 0)
    stored, direct = at + columns, at + columns + n
    if sun is not None:
        columns += 2 * n
    into = [taken] if sun is None else [taken, stored]
    rows: list[tuple[Any, Any, Any]] = []  # row, column, value
    low: list[Array] = []
    high: list[Array] = []
    count = 0

    def add(size: int, least: float, most: float | Array, *parts: tuple[Any, Any, float]) -> None:
        nonlocal count
        for row, column, value in parts:
            rows.append((row + count, column, np.full(len(row), value)))
        low.append(np.full(size, least))
        high.append(np.broadcast_to(np.asarray(most, float), (size,)))
        count += size

    inf = highspy.kHighsInf
    # what is in the battery: as before, and what came in, less what went out
    add(
        n,
        0,
        0,
        (at, level, 1.0),
        (at[1:], level[:-1], -1.0),
        *((at, i, -WAY * STEP) for i in into),
        (at, given, STEP / WAY),
    )
    add(days, -inf, CYCLES * KWH * WAY, (day, given, STEP))
    if switch:
        add(n, -inf, 0, *((at, i, 1.0) for i in into), (at, on, -kw))
        add(n, -inf, kw, (at, given, 1.0), (at, on, kw))
    else:
        add(n, -inf, kw, *((at, i, 1.0) for i in into), (at, given, 1.0))
    if sun is not None:
        add(n, -inf, sun.power, (at, stored, 1.0), (at, direct, 1.0))
        add(n, -inf, sun.way_out, (at, given, 1.0), (at, direct, 1.0))
    if free and charge is not None:
        add(n, -inf, 0, (at, taken, 1.0), (at, agreed[charge.block], -1.0))
        add(4, -inf, 0, (np.arange(4), agreed[:-1], 1.0), (np.arange(4), agreed[1:], -1.0))  # never less than before

    cost, least, most = np.zeros(columns), np.zeros(columns), np.empty(columns)
    cost[taken] = (price + fee + (charge.energy if charge else 0)) * STEP
    cost[given] = -price * STEP
    most[taken] = limits[charge.block] if charge is not None and limits is not None else kw
    most[given], most[level] = kw, KWH
    if sun is not None:
        cost[direct] = -price * STEP
        most[stored] = most[direct] = sun.power
    if not overnight:
        most[level[np.r_[np.flatnonzero(np.diff(day)), n - 1]]] = 0
    if switch:
        most[on] = 1
    if free and charge is not None:
        cost[agreed], least[agreed], most[agreed] = charge.power, smallest * kw, kw

    row, column, value = (np.concatenate(p) for p in zip(*rows, strict=True))
    order = np.lexsort((row, column))
    lp = highspy.HighsLp()
    lp.num_col_, lp.num_row_ = columns, count
    lp.col_cost_, lp.col_lower_, lp.col_upper_ = cost, least, most
    lp.row_lower_, lp.row_upper_ = np.concatenate(low), np.concatenate(high)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_ = np.r_[0, np.cumsum(np.bincount(column, minlength=columns))].astype(np.int32)
    lp.a_matrix_.index_ = row[order].astype(np.int32)
    lp.a_matrix_.value_ = value[order]
    if switch:
        kinds = [highspy.HighsVarType.kContinuous] * columns
        for i in on:
            kinds[i] = highspy.HighsVarType.kInteger
        lp.integrality_ = kinds
    make: Any = highspy.Highs
    solver = make()
    solver.setOptionValue("output_flag", False)
    solver.setOptionValue("threads", 1)
    if free:
        solver.setOptionValue("solver", "ipm")  # the simplex takes minutes when the limits are open
    solver.passModel(lp)
    solver.run()
    status = solver.getModelStatus()
    if status != highspy.HighsModelStatus.kOptimal:
        raise RuntimeError(f"no plan found: {solver.modelStatusToString(status)}")
    x = np.asarray(solver.getSolution().col_value)
    both = (None, None) if sun is None else (x[stored], x[direct])
    return Plan(x[taken], x[given], x[agreed] if free else limits, *both)


def by_day(
    price: Array,
    day: npt.NDArray[np.int64],
    kw: float,
    fee: float,
    charge: Charge | None,
    limits: Array | None,
    sun: Sun | None = None,
) -> Plan:
    """The plan with an empty battery at every midnight: each day by itself, and never in and out at once."""
    parts = []
    for of in np.split(np.arange(len(price)), np.flatnonzero(np.diff(day)) + 1):
        mine = None if charge is None else Charge(charge.block[of], charge.energy[of], charge.power)
        ask = (price[of], np.zeros(len(of), np.int64), kw, fee, mine, limits)
        light = None if sun is None else Sun(sun.power[of], sun.way_out)
        plan = solve(*ask, sun=light)
        into = plan.taken if plan.stored is None else plan.taken + plan.stored
        if ((into > TINY) & (plan.given > TINY)).any():
            plan = solve(*ask, switch=True, sun=light)
        parts.append(plan)

    def whole(name: str) -> Array:
        return np.concatenate([getattr(p, name) for p in parts])

    both = (None, None) if sun is None else (whole("stored"), whole("direct"))
    return Plan(whole("taken"), whole("given"), limits, *both)
