import { expect, test } from 'vitest';

import { impossible, withoutImpossible } from './components/possible';

const price = { unit: 'EUR/L', valid_min: 0.1, valid_max: 5 };

test('a value outside the range of its quantity is impossible, but only in the unit of the quantity', () => {
  expect(impossible(0.001, 'EUR/L', price)).toBe(true);
  expect(impossible(6, 'EUR/L', price)).toBe(true);
  expect(impossible(1.5, 'EUR/L', price)).toBe(false);
  expect(impossible(0.1, 'EUR/L', price)).toBe(false);
  expect(impossible(1500, 'EUR/m3', price)).toBe(false); // the range is not of this unit
  expect(impossible(null, 'EUR/L', price)).toBe(false);
  expect(impossible(0.001, 'EUR/L', undefined)).toBe(false);
  expect(impossible(-500, 'Cel', { unit: 'Cel', valid_min: null, valid_max: 60 })).toBe(false);
});

test('an impossible value becomes a hole, and the rest of the curve stays', () => {
  const raw = { value: [1.6, 0.001, null, 1.7] };
  const { curve, left } = withoutImpossible(raw, 'EUR/L', price);
  expect(curve.value).toEqual([1.6, null, null, 1.7]);
  expect(left).toBe(1);
  expect(withoutImpossible(raw, 'EUR/m3', price)).toEqual({ curve: raw, left: 0 });
});

test('a day goes out whole when its mean looks right but an impossible value is mixed in', () => {
  const days = { value: [1.6, 1.2, 1.7], min: [1.5, 0.001, 1.6], max: [1.7, 1.6, 1.8] };
  const { curve, left } = withoutImpossible(days, 'EUR/L', price);
  expect(curve).toEqual({ value: [1.6, null, 1.7], min: [1.5, null, 1.6], max: [1.7, null, 1.8] });
  expect(left).toBe(1);
});
