import { across, asWeight, burjaness, force, lean, swell } from './wind';

test('burja comes from the right of the picture, a south wind goes up it', () => {
  expect(across(65)).toBeCloseTo(-0.78, 1);
  expect(across(104)).toBeCloseTo(-1);
  expect(across(284)).toBeCloseTo(1);
});

test('twice the wind has four times the force', () => {
  for (const thing of ['person', 'umbrella', 'lorry'] as const) expect(force(thing, 40) / force(thing, 20)).toBeCloseTo(4);
  // by hand: 0.5 * 1.23 * 20² * 0.7 * 1.1 = 189 N, the weight of 19 kg
  expect(force('person', 20)).toBeCloseTo(189.4, 1);
  expect(asWeight(force('person', 20))).toBeCloseTo(19.3, 1);
  expect(lean(0)).toBe(0);
  expect(lean(20)).toBeCloseTo(14.4, 1);
});

test('a cap of cloud belongs to a strong wind from the north-east only', () => {
  expect(burjaness(30, 65)).toBe(1);
  expect(burjaness(30, 180)).toBe(0);
  expect(burjaness(5, 65)).toBe(0);
});

test('the drawn swell stays between the mean and the gust', () => {
  const all = Array.from({ length: 2000 }, (_, i) => swell(i / 10));
  expect(Math.min(...all)).toBeGreaterThanOrEqual(0);
  expect(Math.max(...all)).toBeLessThanOrEqual(1);
  expect(Math.max(...all)).toBeGreaterThan(0.9);
});
