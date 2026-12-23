import { expect, test } from 'vitest';

import { apart } from './remarks';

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
