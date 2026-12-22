import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { Refreshed } from './parts';

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-22T04:12:35Z'));
});
afterEach(() => vi.useRealTimers());

test('a page that asks again by itself says when it got its answer and counts down to the next question', () => {
  const at = new Date('2026-12-22T04:12:30Z').getTime();
  render(<Refreshed at={at} every={30_000} />);
  expect(screen.getByText('updated 05:12:30, again in 25 s')).toBeInTheDocument();
  act(() => void vi.advanceTimersByTime(10_000));
  expect(screen.getByText('updated 05:12:30, again in 15 s')).toBeInTheDocument();
});

test('a long period is counted in minutes, a question on its way says so, and nothing before the first answer', () => {
  const at = new Date('2026-12-22T04:12:30Z').getTime();
  const { rerender, container } = render(<Refreshed at={at} every={300_000} />);
  expect(screen.getByText('updated 05:12:30, again in 5 min')).toBeInTheDocument();
  rerender(<Refreshed at={at} every={300_000} fetching />);
  expect(screen.getByText('updating…')).toBeInTheDocument();
  rerender(<Refreshed at={0} every={300_000} />);
  expect(container).toBeEmptyDOMElement();
});
