import { around, seriesLabel, axisLabel, formatAge, formatCompact,
  formatCount, formatDay, formatNumber, formatTime, formatDuration, formatEnd, sayWhen } from './format';

test('news of today and yesterday are named so, by the day in Slovenia', () => {
  const now = Date.parse('2026-12-23T23:30:00Z'); // 24 December, half past midnight
  expect(sayWhen('2026-12-23T23:10:00Z', 'sl', now)).toBe('danes, 00:10');
  expect(sayWhen('2026-12-23T15:20:00Z', 'en', now)).toBe('yesterday, 16:20');
  expect(sayWhen('2026-12-22T15:20:00Z', 'en', now)).toBe(formatTime('2026-12-22T15:20:00Z', 'en'));
});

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
  expect(formatAge(400 * 86400, 'en')).toBe('400 days ago');
  expect(formatAge(1892 * 86400, 'sl')).toBe('pred 5 leti');
});

import { formatPeriod, formatShown, formatUnit, formatValue, shownUnit, shownValues, withGaps } from './format';

test('units are written as people write them', () => {
  expect(formatUnit('m3/s')).toBe('m³/s');
  expect(formatUnit('ug/m3')).toBe('µg/m³');
  expect(formatUnit('{count}')).toBe('');
  expect(formatUnit('1')).toBe('');
  expect(formatUnit('hPa')).toBe('hPa');
  expect(formatUnit('W/m2')).toBe('W/m²');
  expect(formatUnit(null)).toBe('');
  expect(formatUnit('{NTU}')).toBe('NTU');
  expect(formatUnit('dB{A}')).toBe('dB(A)');
  expect(formatUnit('{CFU}/(100.mL)')).toBe('CFU/100 mL');
  expect([900, 3600, 86400, 45].map(formatPeriod)).toEqual(['15 min', '1 h', '1 d', '45 s']);
});

test('a missing stretch becomes a hole in the curve, not a line across it', () => {
  const hour = 3600;
  const { ts, columns } = withGaps([0, hour, 2 * hour, 10 * hour, 11 * hour], [[1, 2, 3, 4, 5]], hour);
  expect(ts).toEqual([0, hour, 2 * hour, 3 * hour, 10 * hour, 11 * hour]);
  expect(columns[0]).toEqual([1, 2, 3, null, 4, 5]);
  // evenly spaced values stay as they are, whatever the series' own period (a bucketed answer)
  expect(withGaps([0, 86400, 172800, 259200], [[1, 2, 3, 4]], hour).ts).toHaveLength(4);
  // without a period the commonest distance is the step
  expect(withGaps([0, 10, 20, 100, 110], [[1, 1, 1, 1, 1]]).columns[0]).toEqual([1, 1, 1, null, 1, 1]);
});

test('large counts in few characters, with B for billions', () => {
  expect(formatCompact(1_121_972_269, 'en')).toBe('1.12B');
  expect(formatCompact(902_859_133, 'en')).toBe('902.86M');
  expect(formatCompact(999_960, 'en')).toBe('1.00M');
  expect(formatCompact(34_200, 'en')).toBe('34.2K');
  expect(formatCompact(812, 'en')).toBe('812');
  expect(formatCount(1_844_035, 'en')).toBe('1.84M');
  expect(formatCount(999_999, 'en')).toBe('999,999');
  expect(formatCount(156_690, 'sl')).toBe('156.690');
  expect(formatCompact(1_121_972_269, 'sl')).toBe('1,12\u00a0mrd.');
});

test('the time axis shows the day as soon as the chart covers more than one', () => {
  const day = 86400;
  expect(axisLabel(6 * 3600, false)).toEqual({ hour: '2-digit', minute: '2-digit' });
  // three days of half-hourly values: a label without the day would read as one night
  expect(axisLabel(3 * day, false)).toMatchObject({ day: 'numeric', month: 'numeric', hour: '2-digit' });
  expect(axisLabel(30 * day, false)).toEqual({ day: 'numeric', month: 'short' });
  expect(axisLabel(3 * 365 * day, false)).toEqual({ month: 'short', year: 'numeric' });
  // daily values labelled by the local day never show a time of day
  expect(axisLabel(day, true)).toEqual({ day: 'numeric', month: 'short' });
});

test('a broken sensor stays out of the scale; temperature classes step evenly through zero', async () => {
  const { diverging, plausible } = await import('./components/overview/geo');
  const temps = [-3.8, 0.3, 0.5, 0.9, 2, 3.1, 4, 5.5, 6, 7.2, 8, 9.4, 10.9, 12.5, -110];
  const ok = plausible(temps, -50, 60);
  expect(ok(-110)).toBe(false);
  expect(ok(-3.8)).toBe(true);
  const good = temps.filter(ok);
  const c = diverging(good);
  expect(c.edges).toContain(0);
  expect(c.edges.every((e, i) => i === 0 || e - c.edges[i - 1]! === c.edges[1]! - c.edges[0]!)).toBe(true);
  expect(new Set(c.colours).size).toBe(c.colours.length); // no two classes share a shade
  // with a broken value the edges would have spread over a hundred degrees
  expect(c.edges.at(-1)! - c.edges[0]!).toBeLessThan(20);
});

test('a first look at a series: numbers, spread, a typical day, completeness by year', async () => {
  const { summarise, histogram, profile, completeness } = await import('./components/explore/stats');
  const ts = ['2024-01-01T00:00:00Z', '2024-01-01T12:00:00Z', '2024-01-02T00:00:00Z', '2024-01-02T12:00:00Z'];
  const s = summarise(ts, [1, 3, null, 5])!;
  expect(s).toMatchObject({ n: 3, missing: 1, mean: 3, min: 1, max: 5, maxAt: ts[3] });
  expect(s.q.p50).toBe(3);
  // a stray value goes into the last bin, it does not stretch the bins
  const values = [...Array.from({ length: 1000 }, (_, i) => i / 100), 1e6];
  const bins = histogram(values);
  expect(bins.length).toBeLessThanOrEqual(25);
  expect(bins.reduce((a, b) => a + b.n, 0)).toBe(1001);
  expect(bins.at(-1)!.to).toBeLessThan(20);
  // hours of the local day: midnight UTC is 1 o'clock in Ljubljana in winter
  expect(profile(ts, [1, 3, 2, 5], 'hour', 'Europe/Ljubljana').map((p) => [p.key, p.mean])).toEqual([
    [1, 1.5],
    [13, 4],
  ]);
  expect(completeness(['2023-12-31T00:00:00Z', '2024-01-01T00:00:00Z'], [1, null])).toEqual([
    { year: 2023, share: 1 / 365, days: 1 },
    { year: 2024, share: 0, days: 0 },
  ]);
});

test('two thresholds at the same number are one line of the higher level, naming both', async () => {
  const { sameValueOnce } = await import('./components/SeriesChart');
  const lines = sameValueOnce([
    { value: 90, level: 'warning', label: 'information threshold' },
    { value: 50, level: 'info', label: 'limit' },
    { value: 90, level: 'alarm', label: 'alert threshold' },
  ]);
  expect(lines).toEqual([
    { value: 50, level: 'info', label: 'limit' },
    { value: 90, level: 'alarm', label: 'alert threshold / information threshold' },
  ]);
});

test('a peak of a weather service is cold, not broken; a garden with the same value is not believed', async () => {
  const { plausible } = await import('./components/overview/geo');
  // values from 5 to 7 degrees: eight of their deviations are about 4 degrees, twice that is 8
  const values = Array.from({ length: 101 }, (_, i) => 5 + i / 50);
  const garden = plausible(values, -90, 60);
  const service = plausible(values, -90, 60, true, 2);
  expect([garden(0), service(0)]).toEqual([false, true]);
  expect([garden(-149), service(-149)]).toEqual([false, false]);
});

test('snow and rain keep their few large values: most stations have none, and those that have are the news', async () => {
  const { plausible } = await import('./components/overview/geo');
  // the snow of 21 Dec 2026: 59 stations without, eight with, up to 164 cm on Kanin
  const snow = [...Array<number>(59).fill(0), 1, 1, 1, 7, 23, 31, 44, 164];
  const amount = plausible(snow, 0, 1000, false);
  expect(snow.filter(amount)).toHaveLength(67);
  expect(amount(-5)).toBe(false); // outside the valid range all the same
  // what went wrong: judged like a temperature, everything above 0.8 cm was a broken sensor
  expect(snow.filter(plausible(snow, 0, 1000))).toHaveLength(59);
});

test('what is no number is a dash, and a duration is in the units people use', () => {
  expect(formatNumber(NaN, 'sl')).toBe('–');
  expect(formatDuration(5 * 3600, 'sl')).toBe('5 ur');
  expect(formatDuration(3 * 86400, 'en')).toBe('3 days');
});

test('a series is called by its own name, and by its quantity where it has none', () => {
  const own = 'Production of hydro plants on the transmission grid';
  expect(seriesLabel({ name: own }, 'Electric power')).toBe(own);
  expect(seriesLabel({ name: null }, 'Electric power')).toBe('Electric power');
  expect(seriesLabel({ name: '  ' }, 'Electric power')).toBe('Electric power');
  expect(seriesLabel({}, 'Electric power')).toBe('Electric power');
});

test('a chart of a single value shows some hours round it, of a daily one some days, and never years', () => {
  expect(around(1000, 5000, 60)).toEqual([1000, 5000]);
  expect(around(100_000, 100_000, null)).toEqual([100_000 - 21_600, 100_000 + 21_600]);
  expect(around(900_000, 900_000, 86_400)).toEqual([900_000 - 432_000, 900_000 + 432_000]);
});

test('the end of a monthly series is a day without an hour, that of an hourly one keeps it', () => {
  expect(formatEnd('2026-09-01T00:00:00Z', 'sl', 'instant')).toBe('1. sep. 2026');
  expect(formatEnd('2026-04-01T08:15:00Z', 'en', 'instant')).toBe('1 Apr 2026, 10:15');
});

test('the wind is stored in m/s and read in whole km/h, a low one with a decimal', () => {
  expect(formatValue(25, 'm/s', 'en')).toBe('90 km/h');
  expect(formatValue(3.4, 'm/s', 'sl', 3)).toBe('12 km/h');
  expect([0, 0.1, 0.97, 1.5].map((v) => formatShown(v, 'm/s', 'sl'))).toEqual(['0', '0,4', '3,5', '5']);
  expect(formatValue(-2.5, 'm/s', 'en')).toBe('-9 km/h'); // a component of the wind
});

test('what comes in km/h is not changed twice, and no other unit changes', () => {
  expect(formatValue(47.988, 'km/h', 'en', 3)).toBe('48 km/h');
  expect(formatValue(12.34, 'cm/s', 'en')).toBe('12.34 cm/s');
  expect(formatValue(3.25, 'm3/s', 'en')).toBe('3.25 m³/s');
  expect(formatValue(7, null, 'en')).toBe('7');
  expect([shownUnit('m/s'), shownUnit('km/h'), shownUnit('cm/s'), shownUnit(null)]).toEqual(['km/h', 'km/h', 'cm/s', null]);
  const row = [1, null];
  expect(shownValues(row, 'm/s')).toEqual([3.6, null]);
  expect(shownValues(row, 'km/h')).toBe(row);
});
