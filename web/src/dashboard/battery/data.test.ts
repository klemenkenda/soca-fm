import { describe, expect, it } from 'vitest';

import { caseOf, dearest, levels, rateOf, result, settings, type Battery, type Case, type Grid } from './data';

// the prototype's own case, reckoned with its inputs: two hours at low voltage, by published prices
const of = (grid: Grid, more: Partial<Case> = {}): Case => ({
  hours: 2, grid, strategy: 'published', bought: 46.83911, sold: 100.13124, network_energy: 6.54543, network_power: 5.1149, charged_kwh: 491.94642,
  cycles: 461, months: [], limits: null, ...more,
}); // prettier-ignore
const CASES = [of('lv'), of('mv', { network_energy: 5 }), of('mv_free', { network_energy: 0, network_power: 0 })];
const VALUES = { size: 500, battery_price: 174, connection: 16, subsidy: 0, lifetime: 15, maintenance: 2.5, fixed_costs: 1200, fees: 11, capacity_loss: 2, future_income: 90 };
const DEFAULTS = Object.entries(VALUES).map(([code, value]) => ({ code, value })) as Battery['defaults'];
const START = { own: {}, quote: {} };
const LV = { hours: 2, grid: 'lv' } as const;

describe('the money of a battery', () => {
  const s = settings(DEFAULTS, START);
  it('gives the numbers of the prototype', () => {
    const r = result(CASES, LV, s);
    expect(r.investment).toBe(95_000);
    expect(Math.round(r.years[0]!.net)).toBe(11_871);
    expect(r.payback).toBeCloseTo(9.1, 1);
    expect(Math.round(r.profit)).toBe(3_223);
    expect(Math.round(dearest(CASES, LV, s)!)).toBe(244);
    expect([100, 90, 80, 70].map((income) => result(CASES, LV, s, income).rate!.toFixed(1))).toEqual(['10.0', '6.2', '1.9', '-3.3']);
    expect(result(CASES, LV, s, 70).payback).toBeNull();
  });
  it('has no rate without an investment, and none where nothing comes back', () => {
    expect(result(CASES, LV, { ...s, subsidy: 100 }).rate).toBeNull();
    expect(result(CASES, LV, { ...s, subsidy: 100 }).payback).toBe(0);
    expect(rateOf(100, [-5, -5])).toBeNull();
    expect(rateOf(100, [110])).toBeCloseTo(10, 6);
  });
  it('pays no network charge in the first three years only', () => {
    const { years } = result(CASES, { hours: 2, grid: 'mv_free' }, s);
    expect(years.map((y) => y.networkEnergy > 0)).toEqual(years.map((_, i) => i >= 3));
    expect(caseOf(CASES, 2, 'mv_free', 4)!.grid).toBe('mv');
  });
  it('takes a quote in place of the sliders, each sum for the whole battery', () => {
    const q = settings(DEFAULTS, { own: { size: 1000 }, quote: { total: 150_000, connection: 0, maintenance: 3000, share: 10, warranty: 12 } });
    expect(q).toMatchObject({ size: 1000, battery_price: 150, connection: 0, maintenance: 2, share: 10, fees: 6, lifetime: 12 });
    expect(settings(DEFAULTS, { own: {}, quote: { total: 80_000 } })).toMatchObject({ battery_price: 160, connection: 16, fees: 11 });
  });
});

it('fills the battery and empties it, and never beyond', () => {
  const power = [-1, -1, 0, 1, 1, null];
  const l = levels(power, 2, 0.81); // 0.9 of what is taken goes in, and what is given takes 1/0.9 out
  expect(l.map((v) => +v.toFixed(2))).toEqual([0, 0.45, 0.9, 0.9, 0.34, 0, 0]);
});
