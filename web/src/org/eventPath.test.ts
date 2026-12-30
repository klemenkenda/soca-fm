import type { EventItem } from '../api/queries';
import { eventPath, searchPath } from './eventPath';

const event = (event_id: number, type: string, t_start: string) => ({ event_id, type, t_start }) as EventItem;

test('one event leads to its page, several to the search of their kinds and days', () => {
  expect(eventPath([event(5, 'intervention_fire', '2026-12-10T10:00:00Z')])).toBe('/events/5');
  // 23:30 UTC is the next day in Slovenia
  const some = [event(5, 'intervention_fire', '2026-12-10T23:30:00Z'), event(6, 'intervention_fire', '2026-12-09T10:00:00Z'), event(7, 'closure', '2026-12-10T10:00:00Z')];
  expect(eventPath(some)).toBe('/events?type=intervention_fire&type=closure&from=2026-12-09&to=2026-12-11');
  expect(searchPath({ types: ['closure'], from: '2026-12-10T10:00:00Z', around: true })).toBe('/events?type=closure&from=2026-12-10&around=1');
});
