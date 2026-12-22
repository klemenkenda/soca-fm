// The colours of a dashboard: what is shown twice (a number and its curve, a map and its ranking) has one
// colour, and things beside each other have different ones. Orange and red are left to warnings and alarms.
import type { DashboardSpec, DashboardWidget } from '../api/queries';

const SLOTS = [1, 3, 7, 5, 6, 4].map((n) => `var(--cat-${n})`);
export const slot = (i: number): string => SLOTS[i % SLOTS.length]!;

function subjectOf(w: DashboardWidget, id: string): string {
  if ('series' in w && w.series) return `series ${w.series}`;
  if ('quantity' in w && w.quantity) return `quantity ${w.quantity}`;
  if (w.type === 'indicator') return `indicator ${w.code}`;
  return id;
}

/** The colour of every widget, from the top left to the bottom right. */
export function tonesOf(spec: DashboardSpec): Map<string, string> {
  const slots = new Map<string, number>();
  const tones = new Map<string, string>();
  for (const p of [...spec.layout].sort((a, b) => a.y - b.y || a.x - b.x)) {
    const w = spec.widgets[p.id];
    if (!w) continue;
    if (w.type === 'text') tones.set(p.id, 'var(--accent)');
    else if (w.type === 'alert_list' || w.type === 'official_warnings' || (w.type === 'stat' && w.count)) tones.set(p.id, 'var(--state-warning)');
    else {
      const subject = subjectOf(w, p.id);
      if (!slots.has(subject)) slots.set(subject, slots.size);
      tones.set(p.id, slot(slots.get(subject)!));
    }
  }
  return tones;
}
