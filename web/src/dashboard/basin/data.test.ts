import { expect, test } from 'vitest';

import { byDifference, compare, daysOf, example, inverted, kinds, usable, type Day, type WinterDays } from './data';
import { clearness, cover, lid, reach, type Weather } from './haze';

const day = (o: Partial<Day>): Day => ({ date: 0, city: 0, mountain: -5, wind: 0.5, rain: 0, pm10: 20, ...o });
const winter = (year: number, rows: Partial<Day>[]): WinterDays => {
  const d = rows.map(day);
  return { year, first: `${year}-11-01`, city: d.map((v) => v.city), hill: d.map(() => null), mountain: d.map((v) => v.mountain), wind: d.map((v) => v.wind), rain: d.map((v) => v.rain), pm10: d.map((v) => v.pm10) };
};
const warm = { mountain: 4, pm10: 50 };

test('a day has an inversion only when it is warmer on the mountain, and is not judged without both', () => {
  expect([day(warm), day({}), day({ mountain: 0 }), day({ city: null })].map(inverted)).toEqual([true, false, false, null]);
});

test('means count only days with dust and both temperatures', () => {
  expect(compare([day(warm), day({ ...warm, pm10: 30 }), day({ ...warm, pm10: null }), day({}), day({ city: null, pm10: 900 })])).toEqual({ with: { n: 2, mean: 40 }, without: { n: 1, mean: 20 } });
  expect(compare([])).toEqual({ with: { n: 0, mean: null }, without: { n: 0, mean: null } });
});

test('like is compared with like', () => {
  const k = kinds([day(warm), day({ wind: 3, pm10: 10 }), day({ rain: 1, pm10: 5 }), day({ wind: null })]);
  expect([k.calm.with.n, k.calm.without.n, k.wind.without.mean, k.rain.without.mean]).toEqual([1, 0, 10, 5]);
});

test('steps of the difference hold at least five days, and zero begins a step', () => {
  const some = [...Array(5)].map(() => day({ mountain: 0 }));
  expect(byDifference([...some, day({ mountain: -0.1 })])).toEqual([{ from: 0, n: 5, mean: 20 }]);
});

test('the page opens on the greatest difference of the newest winter that has one', () => {
  const old = winter(2024, [{ mountain: 20, pm10: 9 }]);
  expect(example([old, winter(2025, [{}, warm, { mountain: 8, pm10: null }, { mountain: 6 }])])).toEqual({ year: 2025, day: 3 });
  expect(example([old, winter(2025, [{}])])).toEqual({ year: 2024, day: 0 });
  expect(example([winter(2025, [{}])])).toBeNull();
  expect(usable([winter(2022, [{ city: null }]), old]).map((w) => w.year)).toEqual([2024]);
  expect(new Date(daysOf(old)[0]!.date).toISOString()).toBe('2024-11-01T12:00:00.000Z');
});

const air: Weather = { city: -5, hill: -4, mountain: 5, wind: 1, rain: 0, pm10: 45, known: true, time: 0 };
test('the lid is there when it is warm above, and never where the temperatures are not known', () => {
  expect(lid(air)).toBe(1);
  expect(lid({ ...air, mountain: -14 })).toBe(0);
  expect(lid({ ...air, known: false })).toBe(0);
});

test('the haze lies below Topol when it is warmer there than in the city, and above it when not', () => {
  expect(reach({ ...air, hill: 0 })).toBeLessThan(692);
  expect(reach({ ...air, hill: -9 })).toBeGreaterThan(692);
});

test('the haze hides what is low and far, more of it with more dust, and nothing of the mountains', () => {
  const [top, clear] = [600, clearness(air)];
  expect(cover(300, 20_000, top, clear)).toBeGreaterThan(cover(300, 5000, top, clear));
  expect(cover(1500, 30_000, top, clear)).toBeLessThan(0.01);
  expect(clearness({ ...air, pm10: 10 })).toBeGreaterThan(clear);
});
