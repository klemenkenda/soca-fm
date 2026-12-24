import { expect, test } from 'vitest';

import published from '../../../e2e/charge.json';
import en from '../../i18n/locales/charge/en.json';
import sl from '../../i18n/locales/charge/sl.json';
import { againstNight, agreed, before, bill, HOMES, perKw, stepOf, type Charge, type Kind } from './data';

const charge = { ...published, years: [], attribution: [] } as unknown as Charge;
const total = (year: number, home: Parameters<typeof bill>[2]) => {
  const b = bill(charge, year, home);
  return Math.round(b.power + b.energy);
};
const old = (home: Parameters<typeof before>[1]) => {
  const b = before(charge, home);
  return Math.round(b.power + b.energy);
};

test('the bills are those of the study, and the house of 2027 is within 1 EUR of the regulator (193)', () => {
  const row = (home: Parameters<typeof bill>[2]) => [old(home), ...[2025, 2026, 2027].map((y) => total(y, home))];
  expect(row(HOMES.flat)).toEqual([126, 79, 96, 105]);
  expect(row(HOMES.house)).toEqual([221, 150, 179, 194]);
  expect(row(HOMES.heat)).toEqual([438, 289, 336, 362]);
  expect(row(HOMES.sun)).toEqual([190, 137, 165, 181]);
  expect(row(HOMES.car)).toEqual([537, 463, 560, 608]); // it pays more than before
  expect(row({ ...HOMES.car, car: 0 })).toEqual([520, 350, 402, 482]);
  expect(perKw(charge, 2027)).toBeCloseTo(28.2, 1);
});

test('a car raises the agreed power from the lowest block it touches, and never less in a higher one', () => {
  const hours = charge.rules.find((r) => r.code === '2027')!.hours as Record<Kind, number[]>;
  expect(agreed(HOMES.car, hours)).toEqual([13.7, 13.7, 13.7, 13.7, 13.7]);
  expect(agreed({ ...HOMES.car, car: 0 }, hours)).toEqual([6.7, 6.7, 13.7, 13.7, 13.7]);
  expect(agreed({ ...HOMES.car, car: 23 }, hours)).toEqual([6.7, 6.7, 13.7, 13.7, 13.7]); // over midnight
});

test('hours are set against the night, and prices against the mean of their day', () => {
  const values = Array.from({ length: 24 }, (_, h) => (h >= 10 && h < 14 ? 850 : 1000));
  expect(againstNight(values, 10, 14)).toBe(85);
  expect([50, 85, 100, 120, 200].map((p) => stepOf(p, [100, 100]))).toEqual([0, 1, 2, 3, 4]);
});

const keys = (o: object, at = ''): string[] => Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' ? keys(v as object, `${at}${k}.`) : [`${at}${k} ${[...String(v).matchAll(/{{(\w+)}}/g)].map((m) => m[1]).sort().join(' ')}`]));
const once = (o: object) => [...new Set(keys(o).map((k) => k.replace(/_(one|two|few|other) /, ' ')))];
test('both languages say the same things with the same numbers', () => expect(once(sl)).toEqual(once(en)));
