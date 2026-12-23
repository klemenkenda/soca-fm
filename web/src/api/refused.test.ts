import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { ApiError } from './client';
import { createQueryClient } from './queries';
import { retry, retryDelay, retryRefused } from './refused';

const refused = (wait?: number) => new ApiError(429, undefined, wait);

beforeEach(() => vi.useFakeTimers({ now: 1_800_000_000_000 }));
afterEach(() => vi.useRealTimers());

test('those that are refused together ask again one after another, none before the API allows it', () => {
  expect([1, 2, 3].map(() => retryDelay(0, refused(7)))).toEqual([7000, 8100, 9200]);
  vi.advanceTimersByTime(60_000);
  expect(retryDelay(0, refused())).toBe(1000);
});

test('the asking has an end, and a plain no is not asked again', () => {
  expect([0, 2, 3].map((n) => retry(n, refused(1)))).toEqual([true, true, false]);
  expect([0, 2, 3].map((n) => retryRefused(n, refused(1)))).toEqual([true, true, false]);
  expect([retry(0, new ApiError(403)), retry(0, new ApiError(500)), retry(2, new ApiError(500))]).toEqual([false, true, false]);
  expect([retryRefused(0, new ApiError(500)), retryRefused(0, new ApiError(404))]).toEqual([false, false]);
});

test('what writes is sent once, also when it is refused', async () => {
  const client = createQueryClient(() => {});
  const send = vi.fn(() => Promise.reject(refused(1)));
  const sent = client.getMutationCache().build(client, { mutationFn: send }).execute(undefined).catch(() => 'refused');
  await vi.advanceTimersByTimeAsync(120_000);
  expect(await sent).toBe('refused');
  expect(send).toHaveBeenCalledTimes(1);
});
