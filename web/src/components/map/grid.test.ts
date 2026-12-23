import { expect, test } from 'vitest';

import type { Schemas } from '../../api/client';
import i18n from '../../i18n';
import { betweenOf, lineName, lineWidthOf, plantSize, powerOf } from './grid';

const t = i18n.getFixedT('en');

test('more power is a larger sign, and no power is the smallest, not a sign of its own size', () => {
  const sizes = [null, 10, 185, 696, 844].map(plantSize);
  expect(sizes).toEqual([...sizes].sort((a, b) => a - b));
  expect(plantSize(null)).toBeLessThan(plantSize(10));
  expect(lineWidthOf(110)).toBeLessThan(lineWidthOf(220));
  expect(lineWidthOf(220)).toBeLessThan(lineWidthOf(400));
});

test('a power says whose number it is; an unknown one is said to be unknown', () => {
  expect(powerOf(t, 'en', { power_mw: 696, power_source: 'ENTSO-E' })).toBe('696 MW (ENTSO-E)');
  expect(powerOf(t, 'en', { power_mw: null })).toBe('power not known');
});

test('a line without a name says between which two substations it runs, but only when there are exactly two', () => {
  expect(lineName(t, { name: 'Vod 110 kV', between: ['RTP A', 'RTP B'] })).toBe('Vod 110 kV: RTP A – RTP B');
  expect(lineName(t, { name: 'Vod 110 kV', between: [] })).toBe('Vod 110 kV');
  const tie = (entity_id: number, name: string, entity_type = 'substation') => ({ type: 'connects', direction: 'out', entity_id, name, entity_type });
  const line = (register: object, relations: object[]) => ({ type: 'power_line', attrs: { register }, relations }) as unknown as Schemas['EntityDetail'];
  const two = [tie(2, 'RTP B'), tie(1, 'RTP A'), tie(9, 'Krško', 'municipality')];
  expect(betweenOf(line({ unnamed: true }, two))).toEqual(['RTP A', 'RTP B']);
  expect(betweenOf(line({}, two))).toEqual([]); // its name says it
  expect(betweenOf(line({ unnamed: true }, [...two, tie(3, 'RTP C')]))).toEqual([]);
});
