import { readFileSync } from 'node:fs';
import { expect, test } from 'vitest';

import { OF_SERIES, OF_WIDGET, ofSeries } from './about';
import { INDICATORS } from './spec';

const list = readFileSync('../src/soca_fm/indicators/indicators.csv', 'utf8');
const lines = list.split('\n').map((l) => l.split(','));

test('every definition behind an "i" is in the list', () => {
  const codes = new Set(lines.map((l) => l[0]));
  for (const code of [...Object.values(OF_WIDGET), ...OF_SERIES.map(([, c]) => c)]) expect(codes).toContain(code);
});

test('the editor offers the indicators that have values', () => {
  expect([...INDICATORS].sort()).toEqual(lines.filter((l) => l[1] === 'query').map((l) => l[0]).sort());
});

test('a series is known by the pattern of the list', () => {
  const listed = lines.filter((l) => l[1] === 'series').map((l) => [l[0], l[2]]);
  expect(OF_SERIES.map(([is, code]) => [code, is.source])).toEqual(listed);
  expect(ofSeries('events:lightning:SI:per_day')).toBe('events_per_day');
  expect(ofSeries('arso:obs:KOPER_LUKA:t')).toBeUndefined();
});
