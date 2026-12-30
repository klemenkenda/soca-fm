// The hour that a list is about is said once above it; a row says its own only when it is another.
import { ZONE } from '../../format';

/** The hour of the day in Slovenia, 0 to 23. */
export const hourOf = (ts: string): number => Number(new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hourCycle: 'h23', timeZone: ZONE }).format(new Date(ts)));

/** "20–21 h", for the hour that begins then. */
export const spanOf = (ts: string): string => `${hourOf(ts)}–${hourOf(ts) + 1} h`;

/** The time that most of a list have, the newer of two as frequent; null for an empty list. */
export function sharedTime(times: string[]): string | null {
  const count = new Map<string, number>();
  for (const ts of times) count.set(ts, (count.get(ts) ?? 0) + 1);
  return [...count].sort(([a, n], [b, m]) => m - n || Date.parse(b) - Date.parse(a))[0]?.[0] ?? null;
}
