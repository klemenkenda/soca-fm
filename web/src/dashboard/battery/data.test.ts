import { describe, expect, it } from 'vitest';

import { caseOf, dearest, levels, rateOf, reached, result, settings, type Battery, type Case, type Grid } from './data';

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
    const r = result({ cases: CASES }, LV, s);
    expect(r.investment).toBe(95_000);
    expect(Math.round(r.years[0]!.net)).toBe(11_871);
    expect(r.payback).toBeCloseTo(9.1, 1);
    expect(Math.round(r.profit)).toBe(3_223);
    expect(Math.round(dearest({ cases: CASES }, LV, s)!)).toBe(244);
    expect([100, 90, 80, 70].map((income) => result({ cases: CASES }, LV, s, income).rate!.toFixed(1))).toEqual(['10.0', '6.2', '1.9', '-3.3']);
    expect(result({ cases: CASES }, LV, s, 70).payback).toBeNull();
  });
  it('has no rate without an investment, and none where nothing comes back', () => {
    expect(result({ cases: CASES }, LV, { ...s, subsidy: 100 }).rate).toBeNull();
    expect(result({ cases: CASES }, LV, { ...s, subsidy: 100 }).payback).toBe(0);
    expect(rateOf(100, [-5, -5])).toBeNull();
    expect(rateOf(100, [110])).toBeCloseTo(10, 6);
  });
  it('pays no network charge in the first three years only', () => {
    const { years } = result({ cases: CASES }, { hours: 2, grid: 'mv_free' }, s);
    expect(years.map((y) => y.networkEnergy > 0)).toEqual(years.map((_, i) => i >= 3));
    expect(caseOf(CASES, 2, 'mv_free', 4)!.grid).toBe('mv');
  });
  it('takes the cases of each step from its year on', () => {
    const later = [2027, 2028].map((year, i) => ({ year, cases: [of('lv', { network_power: 6 + i }), of('mv', { network_power: 8 + i })] }));
    const steps = { cases: CASES, first_year: 2026, later };
    const power = (grid: Grid, from = 2026) => result({ ...steps, first_year: from }, { hours: 2, grid }, s).years.slice(0, 5).map((y) => y.networkPower / s.size);
    expect(power('lv')).toEqual([5.1149, 6, 7, 7, 7]);
    expect(power('mv_free')).toEqual([0, 0, 0, 9, 9]);
    expect(power('lv', 2027).slice(0, 3)).toEqual([6, 7, 7]);
    expect(result({ cases: CASES }, LV, s).years[4]!.networkPower / s.size).toBe(5.1149); // stored before there were steps
  });
  it('holds a plan against the best one by what is left, not by the income', () => {
    // a low-voltage line by the rules of 2027: more income than the best plan, but also more to pay
    const made = of('lv_line', { bought: 41.1927, sold: 94.6952, network_energy: 8.1594, network_power: 3.89, charged_kwh: 458.88 });
    const best = of('lv_line', { bought: 37.556, sold: 90.7903, network_energy: 7.6966, network_power: 3.5962, charged_kwh: 436.41 });
    expect(made.sold - made.bought).toBeGreaterThan(best.sold - best.bought);
    expect(reached(made, best, 11)).toBeCloseTo(98.0, 1);
  });
  it('takes a quote in place of the sliders, each sum for the whole battery', () => {
    const q = settings(DEFAULTS, { own: { size: 1000 }, quote: { total: 150_000, connection: 0, maintenance: 3000, share: 10, warranty: 12 } });
    expect(q).toMatchObject({ size: 1000, battery_price: 150, connection: 0, maintenance: 2, share: 10, fees: 6, lifetime: 12 });
    expect(settings(DEFAULTS, { own: {}, quote: { total: 80_000 } })).toMatchObject({ battery_price: 160, connection: 16, fees: 11 });
  });
});

it('fills the battery and empties it, and never beyond', () => {
  const power = [-1, -1, 0, 1, 0.62, null];
  const l = levels(power, 2, 0.81); // 0.9 of what is taken goes in, and what is given takes 1/0.9 out
  expect(l.map((v) => +v.toFixed(2))).toEqual([0, 0.45, 0.9, 0.9, 0.34, 0, 0]);
  // hours that do not add up: still empty at midnight
  expect(levels([-1, 0.5], 1, 0.81).at(-1)).toBeCloseTo(0, 9);
});
