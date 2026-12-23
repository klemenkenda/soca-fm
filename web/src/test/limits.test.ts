import { expect, test } from 'vitest';

import { refusal } from './limits';

const at = (path: string) => refusal('GET', `http://x/api/v1${path}`);

test('the made-up API refuses what the real one refuses', () => {
  expect(at('/events?limit=1000')).toBeNull();
  expect(at('/events?limit=1001')).toMatch(/over 1000/);
  expect(at('/events?limit=5000&format=geojson')).toBeNull();
  expect(at('/events?limit=5001&format=geojson')).toMatch(/over 5000/);
  expect(at('/alerts?limit=501')).toMatch(/over 500/);
  expect(at('/events/summary?days=0')).toMatch(/under 1/);
  expect(at(`/series/latest?${'id=1&'.repeat(101)}`)).toMatch(/at most 100/);
  expect(at('/series/7/data?max_points=2000')).toBeNull();
});
