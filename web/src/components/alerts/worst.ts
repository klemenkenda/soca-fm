// One thing is told once. A place above its second mark is above its first too, and both alerts are open: of the open
// alerts for a hazard at the same series only the most serious is shown and counted. The page of alerts has them all.
import type { Alert } from '../../api/queries';
import { glyphOf } from './kinds';

/** `also`: the numbers of the milder alerts that it stands for, so that a link to one of them finds it. */
export type Standing = Alert & { also?: number[] };

const RANK: Record<string, number> = { alarm: 2, warning: 1 };
/** Of the same level the one that was passed later is further on: the second high-water mark after the first. */
const worse = (a: Alert, b: Alert) =>
  (RANK[a.level] ?? 0) - (RANK[b.level] ?? 0) || Date.parse(a.opened_at) - Date.parse(b.opened_at) || (a.threshold ?? 0) - (b.threshold ?? 0);

export function onlyWorst(alerts: Alert[]): Standing[] {
  const keyOf = (a: Alert) => (a.class === 'hazard' ? `${a.subject}|${glyphOf(a)}` : `${a.alert_id}`);
  const by = new Map<string, Alert[]>();
  for (const a of alerts) by.set(keyOf(a), [...(by.get(keyOf(a)) ?? []), a]);
  return alerts.flatMap((a) => {
    const all = by.get(keyOf(a))!;
    if (all.length === 1) return [a];
    return all.reduce((x, y) => (worse(y, x) > 0 ? y : x)) === a ? [{ ...a, also: all.filter((x) => x !== a).map((x) => x.alert_id) }] : [];
  });
}

/** Whether an alert is the one of this number, or stands for it. */
export const standsFor = (a: Standing, id: number | null): boolean => id !== null && (a.alert_id === id || (a.also?.includes(id) ?? false));
