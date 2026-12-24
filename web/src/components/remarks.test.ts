import type { TFunction } from 'i18next';
import { expect, test } from 'vitest';

import { apart, listed, sampled, samplesOnly } from './remarks';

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
