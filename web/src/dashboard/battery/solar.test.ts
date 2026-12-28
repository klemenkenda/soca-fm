import { describe, expect, it } from 'vitest';

import given from '../../../e2e/battery-solar.json';
import { axis, reckon, sameMoney, solarSettings, type Solar, type Sum } from './solar';

// a stored answer: public prices and public radiation of 365 days, and the page's own starting values
const ANSWER = { ...given.about, attribution: [], cases: given.rows.map((r) => ({ limits: null, ...Object.fromEntries(given.columns.map((c, i) => [c, r[i]])) })) } as unknown as Solar;
const s = solarSettings(ANSWER.defaults, {});
const LV = { hours: 2, grid: 'lv' } as const;
const short = (v: Sum) => [Math.round(v.investment), Math.round(v.nets[0]!), v.payback && +v.payback.toFixed(1), Math.round(v.left), v.rate && +v.rate.toFixed(1)];
const of = (hours: number, grid: 'lv_line' | 'lv' | 'mv' | 'mv_free', kwh = 1500, kw = 200) => reckon(ANSWER, { hours, grid }, s).one(kwh, kw);

// the numbers were reckoned apart from this program, in Python (D-230)
describe('the money of a battery with panels', () => {
  it('tells the four steps apart', () => {
    const r = reckon(ANSWER, LV, s).steps(1500, 200);
    expect(short(r.solar)).toEqual([170_000, 15_188, 11.6, 182_344, 6.8]);
    expect(short(r.battery)).toEqual([219_000, 40_514, 5.8, 516_834, 14.6]);
    expect(short(r.own)).toEqual([389_000, 55_701, 7.5, 699_178, 11.1]);
    expect(short(r.one)).toEqual([389_000, 62_043, 6.6, 850_660, 13.1]);
  });
  it('holds for the other powers and connections', () => {
    const part = (v: Sum) => [+v.payback!.toFixed(1), Math.round(v.left)];
    expect(part(of(1, 'lv'))).toEqual([6.3, 921_248]);
    expect(part(of(4, 'lv'))).toEqual([7.7, 668_845]);
    expect(part(of(2, 'lv_line'))).toEqual([6.8, 813_568]);
    expect(part(of(2, 'mv'))).toEqual([6.4, 892_547]);
    expect(part(of(2, 'mv_free'))).toEqual([5.6, 939_618]);
  });
  it('lets panels beyond the last ratio sell by themselves', () => {
    expect(short(of(2, 'lv', 250, 2000)).slice(2)).toEqual([10.4, 2_254_970, 8]);
  });
  it('never pays back panels that earn half as much', () => {
    const r = reckon(ANSWER, LV, { ...s, solar_future_income: 50 }).steps(1500, 200);
    expect(short(r.solar).slice(2)).toEqual([null, -15_920, -0.8]);
    expect(short(r.one).slice(2)).toEqual([7.8, 652_397, 10.4]);
  });
  it('buys the second battery without the connection and without the subsidy', () => {
    const full = reckon(ANSWER, LV, s).one(1500, 0);
    const half = reckon(ANSWER, LV, { ...s, subsidy: 50 }).one(1500, 0);
    expect(full.nets[14]! - full.nets[15]!).toBeGreaterThan(150_000);
    expect(half.nets).toEqual(full.nets);
    expect(half.investment).toBe(full.investment / 2);
    expect(full.rest).toBeCloseTo((195_000 * 5) / 15, 6);
  });
  it('without panels is the battery alone', () => {
    const r = reckon(ANSWER, LV, s).steps(1500, 0);
    expect(r.one).toEqual(r.battery);
  });
});

it('finds the mix that leaves most for the same money', () => {
  const r = reckon(ANSWER, LV, s);
  const best = sameMoney(r, s)!;
  expect(best.kwh * 146 + best.kw * 850).toBeCloseTo(389_000, 3);
  expect(best.sum.left).toBeGreaterThan(r.one(1500, 200).left);
  expect(sameMoney(r, { ...s, battery_price: 0, connection: 0 })).toBeNull();
});

it('puts the chosen size among the round ones', () => {
  expect(axis([0, 100, 200], 200)).toEqual([0, 100, 200]);
  expect(axis([0, 100, 200], 140)).toEqual([0, 100, 140, 200]);
});
