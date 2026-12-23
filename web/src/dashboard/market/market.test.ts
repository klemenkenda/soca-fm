import { expect, test } from 'vitest';

import { AREAS, areaFor, classOf, EDGES, indexOf, whyNone, type Property } from './data';
import { about, linesOf, topOf } from './Pictures';

test('a price on an edge belongs to the class above it, and there is a colour for every class', () => {
  expect([999, 1000, 3999, 4000, 9000].map((v) => classOf(v, EDGES.flat))).toEqual([0, 1, 4, 5, 5]);
  for (const edges of [EDGES.flat, EDGES.house, AREAS]) expect(edges).toHaveLength(5);
});

test('an amount buys amount / price', () => {
  expect(areaFor(150_000, 3000)).toBe(50);
});

test('a price from five to nine sales is called rough', () => {
  const write = (s: number | '<5' | null) => about(2000, s, String);
  expect([5, 9, 10].map(write)).toEqual(['≈ 2000', '≈ 2000', '2000']);
  expect(about(null, '<5', String)).toBe('–');
});

test('nothing is called "none sold" but a number of 0', () => {
  expect([0, '<5', 89, null, undefined].map((s) => whyNone(null, s as 0))).toEqual(['none', 'few', 'unknown', 'unknown', 'unknown']);
  expect(whyNone(2000, 5)).toBeNull();
});

test('a year without a price breaks the line', () => {
  expect(linesOf([1, 2, null, 3, null])).toEqual([[[0, 1], [1, 2]], [[3, 3]]]);
  expect(linesOf([null, null])).toEqual([]);
});

test('the axis ends at a round number in three steps, never below the values', () => {
  expect([3150, 6000, 6001, 480_000].map((v) => topOf([v]))).toEqual([6000, 6000, 7500, 600_000]);
  expect(topOf([])).toBeGreaterThan(0);
});

test('the newest year is shown until one is chosen', () => {
  const p = { years: [2023, 2024, 2025] } as Property;
  expect([indexOf(p, null), indexOf(p, 2023), indexOf(p, 1999)]).toEqual([2, 0, 2]);
});
