import { formatAge, formatDay, formatNumber, formatTime } from './format';

test('numbers follow the language', () => {
  expect(formatNumber(12345.6, 'sl')).toBe('12.345,6');
  expect(formatNumber(12345.6, 'en')).toBe('12,345.6');
});

test('an instant is shown in Slovenian time, summer and winter', () => {
  expect(formatTime('2026-07-01T10:00:00Z', 'en')).toContain('12:00');
  expect(formatTime('2026-12-20T10:00:00Z', 'en')).toContain('11:00');
});

test('the day of a daily value does not move with the zone of the browser', () => {
  // 00:00 UTC labels the local day; read west of Greenwich it would be the day before
  expect(formatDay('2023-08-04T00:00:00Z', 'en')).toBe('4 Aug 2023');
  expect(formatDay('2023-08-04T00:00:00Z', 'sl')).toBe('4. avg. 2023');
});

test('Slovenian ages use the four plural forms', () => {
  expect(formatAge(60, 'sl')).toBe('pred 60 sekundami');
  expect(formatAge(3, 'sl')).toBe('zdaj');
  expect(formatAge(3, 'en')).toBe('now');
  expect(formatAge(1 * 3600 * 2, 'sl')).toBe('pred 2 urama');
  expect(formatAge(3 * 3600, 'sl')).toBe('pred 3 urami');
  expect(formatAge(5 * 60, 'sl')).toBe('pred 5 minutami');
  expect(formatAge(5 * 60, 'en')).toBe('5 minutes ago');
});
