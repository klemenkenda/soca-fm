// When the API says 429, too many requests: wait as long as it says and ask again, one request after another. All at
// once would only be refused again, as a visitor earns back one request a second. For questions only: what writes
// (a mutation) is never sent again by itself.
import { useSyncExternalStore } from 'react';

import { ApiError } from './client';

const TRIES = 3; // after that the part says that it failed
const APART = 1100; // ms
let last = 0; // when the last of those that wait asks again
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());

const isRefused = (error: unknown): error is ApiError => error instanceof ApiError && error.status === 429;

/** For a query that must not ask again after any other failure. */
export const retryRefused = (count: number, error: unknown) => isRefused(error) && count < TRIES;

/** Asking again does not help when the API said no; it may when the network failed, and does when it said "later". */
export const retry = (count: number, error: unknown) =>
  isRefused(error) ? count < TRIES : !(error instanceof ApiError && error.status < 500) && count < 2;

/** Milliseconds until a request is made again. Each refused one gets a turn of its own. */
export function retryDelay(count: number, error: unknown): number {
  if (!isRefused(error)) return Math.min(1000 * 2 ** count, 30_000);
  const now = Date.now();
  last = Math.max(now + (error.wait ?? 1) * 1000, last + APART);
  clearTimeout(timer);
  timer = setTimeout(() => {
    timer = undefined;
    tell();
  }, last - now);
  tell();
  return last - now;
}

/** Whether something on the page waits for its turn. */
export const useWaiting = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    () => timer !== undefined,
  );
