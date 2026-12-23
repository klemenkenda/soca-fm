import { balance, given, lastStep, shift, type Day } from './data';

const day = (over: Partial<Day>): Day => ({
  allowed: true, attribution: [], date: '2026-12-20', today: '2026-12-22', first: '2026-12-19T23:00:00Z', step_s: 900,
  kinds: { hydro: [500, 400, null], oil: [0, null, null], wind: [2, 3, null] }, use: [450, 450, null], pumping: [10, 0, null],
  borders: {}, plants: [], until: { production: null, borders: null }, ...over,
});

test('the exchange is measured where all four borders are, else calculated, and never guessed', () => {
  expect(balance(day({}), 0)).toEqual({ made: 502, use: 450, out: 42, how: 'calculated' });
  const three = { AT: [-100, -100, null], HU: [5, 5, null], HR: [40, 40, null] };
  expect(balance(day({ borders: three }), 0).how).toBe('calculated');
  expect(balance(day({ borders: { ...three, IT: [100, null, null] } }), 0)).toMatchObject({ out: 45, how: 'measured' });
  expect(balance(day({ borders: { ...three, IT: [100, null, null] } }), 1).how).toBe('calculated');
  expect(balance(day({}), 2)).toEqual({ made: null, use: null, out: null, how: null });
});

test('kinds, the end of the values, and days', () => {
  expect(given(day({}), ['oil', 'wind'], 1)).toBe(3);
  expect(given(day({}), ['oil', 'wind'], 2)).toBeNull();
  expect(lastStep(day({}))).toBe(1);
  expect(shift('2026-12-31', 1)).toBe('2027-01-01');
  expect(shift('2026-03-30', -1)).toBe('2026-03-29');
});
