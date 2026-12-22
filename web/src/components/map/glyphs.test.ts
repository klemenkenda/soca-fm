import { expect, test } from 'vitest';

import { GROUPS, lookOf } from './entityKinds';
import { GLYPHS } from './glyphs';

test('every symbol is of a type that the map knows', () => {
  const known = new Set(GROUPS.flatMap((g) => g.types));
  expect(Object.keys(GLYPHS).filter((type) => !known.has(type))).toEqual([]);
});

test('no two types of one colour have the same symbol', () => {
  const seen = Object.entries(GLYPHS).map(([type, g]) => `${lookOf(type).colour} ${g.d}`);
  expect(new Set(seen).size).toBe(seen.length);
});

test('the middle and the size of a symbol are within its box', () => {
  for (const [type, g] of Object.entries(GLYPHS)) {
    expect(Math.abs(g.x - 7.5), type).toBeLessThan(2);
    expect(Math.abs(g.y - 7.5), type).toBeLessThan(2);
    expect(g.half, type).toBeGreaterThan(3);
    expect(g.half, type).toBeLessThan(8.5);
  }
});
