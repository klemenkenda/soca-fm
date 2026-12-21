import { expect, test } from 'vitest';

import { impossible } from './components/possible';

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
