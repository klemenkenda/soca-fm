import { expect, test } from 'vitest';

import { along, leftUnder, RAIN_AT, whatIf, type Choice, type Place, type Rules } from './rules';

const shape = Array.from({ length: 26 }, (_, i) => Math.max(0, i < 3 ? 0.3 + 0.35 * i : 1 - 0.25 * (i - 2)));
const course = (up_to_h: number) => ({ up_to_h, mean: shape, low: shape.map((v) => v * 0.6), high: shape.map((v) => v * 1.4) });
// invented places: one with still nights and one without
const still = Array.from({ length: 24 }, (_, i) => 10 * Math.sin((i / 23) * Math.PI));
const place: Place = { entity_id: 1, name: 'A', usual: { low: 90, middle: 100, high: 110 }, afternoon: 95, factor: 10, still, still_range: [6, 14] };
const rules = { allowed: true, attribution: [], places: [place], courses: [course(1), course(10)], rain_mm: [1, 50], snow_cm: [0, 130] } as Rules;
const dry: Choice = { mm: 0, hours: 2, snow: 0, still: false };

test('an ordinary day stays at the usual level', () => {
  const out = whatIf(rules, place, dry);
  // with the usual spread, never as if it were known exactly
  expect(out.points.every((p) => p.value === 100 && p.low === 90 && p.high === 110)).toBe(true);
  expect(out.backAfter).toBeNull();
});

test('four times the rain doubles the rise, which begins with the rain and is over again', () => {
  const [a, b] = [4, 16].map((mm) => whatIf(rules, place, { ...dry, mm }));
  expect((b!.top.value - 100) / (a!.top.value - 100)).toBeCloseTo(2);
  expect(a!.points.filter((p) => p.h <= RAIN_AT).every((p) => p.value === 100)).toBe(true);
  expect(a!.points.at(-1)!.value).toBe(100);
  expect(a!.backAfter).toBeGreaterThan(1);
  expect(a!.top.low).toBeLessThan(a!.top.value);
});

test('snow holds back what comes from the ground, never more than a third; rain is added to it', () => {
  expect(leftUnder(0)).toBe(1);
  expect(leftUnder(130)).toBeGreaterThan(0.66);
  const [snow, both] = [0, 16].map((mm) => whatIf(rules, place, { ...dry, mm, snow: 60 }));
  const rain = whatIf(rules, place, { ...dry, mm: 16 });
  expect(both!.top.value - both!.base).toBeCloseTo(rain.top.value - rain.base);
  expect(snow!.base).toBeLessThan(75);
});

test('a still night counts only without rain and snow, and where there is a rule for it', () => {
  // 10 % above the afternoons, not above the usual level
  expect(whatIf(rules, place, { ...dry, still: true }).top.value).toBeCloseTo(104.5, 0);
  expect(whatIf(rules, place, { ...dry, still: true, snow: 30 }).top.value).toBeCloseTo(whatIf(rules, place, { ...dry, snow: 30 }).top.value);
  expect(whatIf(rules, { ...place, still: null, still_range: null }, { ...dry, still: true }).top.value).toBe(100);
});

test('a course begins at nothing and ends at nothing', () => {
  expect(along(shape, 0)).toBe(0);
  expect(along(shape, 0.25)).toBeCloseTo(shape[0]!);
  expect(along(shape, 40)).toBe(0);
});
