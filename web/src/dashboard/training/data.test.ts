import { common, piecesOf, yearOf } from './data';

const row = (name: string, ...stretches: [string, string][]) => ({ name, stretches });

test('years alike are one piece, and what lies outside a series is none', () => {
  expect(piecesOf([null, 99, 97, 60, 0, 12, null])).toEqual([
    { at: 1, n: 2, level: 'full' },
    { at: 3, n: 1, level: 'some' },
    { at: 4, n: 1, level: 'none' },
    { at: 5, n: 1, level: 'few' },
  ]);
});

test('a day is a year with its part', () => {
  expect(yearOf('2024-01-01')).toBe(2024);
  expect(yearOf('2023-07-02')).toBeCloseTo(2023.5, 2);
});

test('only the time that all have is common, also in pieces', () => {
  const river = row('river', ['1960-01-01', '1980-01-01'], ['1995-01-01', '2024-01-01']);
  const rain = row('rain', ['1970-01-01', '2026-01-01']);
  const got = common([river, rain])!;
  expect(got.pieces).toEqual([['1970-01-01', '1980-01-01'], ['1995-01-01', '2024-01-01']]);
  expect([got.years, got.late.name, got.early.name]).toEqual([39, 'rain', 'river']);
  expect(common([river, row('new', ['2025-01-01', '2026-01-01'])])).toBeNull();
  expect(common([river, row('none')])).toBeNull();
});
