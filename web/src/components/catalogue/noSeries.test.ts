import { expect, test } from 'vitest';

import { withoutSeries } from './noSeries';

test('a source without series is told by its kind, one with series is as before', () => {
  expect(withoutSeries({ name: 'icon_eu', n_series: 0 })).toBe('files');
  expect(withoutSeries({ name: 'gurs_rn', n_series: 0 })).toBe('register');
  expect(withoutSeries({ name: 'firms', n_series: 0 })).toBe('events');
  expect(withoutSeries({ name: 'something_new', n_series: 0 })).toBe('unknown');
  expect(withoutSeries({ name: 'icon_eu', n_series: 3 })).toBeNull(); // should it get series one day
});
