import type { TFunction } from 'i18next';
import { expect, test } from 'vitest';

import { apart, byFuel, listed, sampled, samplesOnly } from './remarks';

test('a limit is taken out of the curve and kept beside it', () => {
  const { measured, limits } = apart({ value: [1, 2, null, 100, 4], remarks: { below_detection: [1, 2], above_range: [3] } });
  expect(measured).toEqual([1, null, null, null, 4]);
  expect(limits!.value).toEqual([null, 2, null, 100, null]);
  expect(limits!.word).toEqual([undefined, 'below_detection', undefined, 'above_range', undefined]);
  expect(limits!.count).toEqual({ below_detection: 1, above_range: 1 }); // a hidden value is not counted
});

test('without remarks the curve is the very same', () => {
  const value = [1, null, 3];
  expect(apart({ value }).measured).toBe(value);
  expect(apart({ value }).limits).toBeUndefined();
});

test('samples taken now and then are told as such, yearly counts and live values are not', () => {
  expect(sampled({ source: 'river_quality', statistic: 'instant' })).toBe(true);
  expect(sampled({ source: 'drinking_water', statistic: 'max' })).toBe(true);
  expect(sampled({ source: 'drinking_water', statistic: 'sum' })).toBe(false);
  expect(sampled({ source: 'arso_hydro', statistic: 'instant' })).toBe(false);
  expect(samplesOnly([{ source: 'river_quality' }])).toBe(true);
  expect(samplesOnly([{ source: 'arso_river_quality' }, { source: 'river_quality' }])).toBe(true);
  expect(samplesOnly([{ source: 'river_quality' }, { source: 'arso_hydro' }])).toBe(false);
  expect(samplesOnly([])).toBe(false);
});

test('a list names a series in the language of the page, and the English name of the registry only where there is one', () => {
  const t = ((_: string, o: { defaultValue: string }) => o.defaultValue) as unknown as TFunction;
  const series = { source: 'eles', name: 'Production of hydro plants' };
  expect(listed(t, 'en', series, 'Electric power', 'p')).toEqual({ name: 'Production of hydro plants' });
  expect(listed(t, 'sl', series, 'Električna moč', 'p')).toEqual({ name: 'Električna moč', english: 'Production of hydro plants' });
  expect(listed(t, 'sl', series, undefined, 'p')).toEqual({ name: 'Production of hydro plants' });
  expect(listed(t, 'sl', { source: 'eles', name: null }, 'Električna moč', 'p')).toEqual({ name: 'Električna moč' });
  const both = { source: 'arso_live', name: 'Wind gust', name_sl: 'Sunek vetra' };
  expect(listed(t, 'sl', both, 'Hitrost vetra', 'w')).toEqual({ name: 'Sunek vetra' });
  expect(listed(t, 'en', both, 'Wind speed', 'w')).toEqual({ name: 'Wind gust' });
  const river = ((k: string) => (k === 'riverQuality.nitrate' ? 'Nitrat, kot NO₃' : '')) as unknown as TFunction;
  expect(listed(river, 'sl', { source: 'river_quality', variable: 'nitrate' }, 'Nitrat v rekah', 'n')).toEqual({ name: 'Nitrat, kot NO₃' });
});

test('the prices of a petrol station are in the order of the fuels, those no longer sold last', () => {
  const price = (fuel: string, last_ts = '2026-12-30T00:00:00Z') => ({ quantity: 'fuel_price', variable: `price_${fuel}`, last_ts });
  const list = [price('new'), price('KOEL'), price('dizel-premium'), price('100'), price('dizel'), price('98', '2024-05-01T00:00:00Z'), price('95')];
  expect(byFuel(list).map((s) => s.variable)).toEqual(['95', '100', 'dizel', 'dizel-premium', 'KOEL', 'new', '98'].map((f) => `price_${f}`));
  const other = [{ quantity: 'discharge' }, price('95')];
  expect(byFuel(other)).toBe(other);
});
