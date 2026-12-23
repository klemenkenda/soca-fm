// The colours of a dashboard before a widget knows what it shows. A widget of a quantity then takes the colour of
// its field, as on every page (`quantityColour`, set by the frame in widgets.tsx); an indicator has the one here.
import type { DashboardSpec, DashboardWidget } from '../api/queries';

const SLOTS = [1, 3, 7, 5, 6, 4].map((n) => `var(--cat-${n})`);
const slot = (i: number): string => SLOTS[i % SLOTS.length]!;

/** Indicators about one field. */
const INDICATORS: Record<string, string> = { river_state: 'var(--field-water)', aq_exceedance_days: 'var(--field-air)' };

function subjectOf(w: DashboardWidget, id: string): string {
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
    else if (w.type === 'power_grid' || w.type === 'sun_price' || w.type === 'network_charge' || w.type === 'battery') tones.set(p.id, 'var(--field-energy)');
    else if (w.type === 'basin') tones.set(p.id, 'var(--field-air)');
    else if (w.type === 'burja') tones.set(p.id, 'var(--field-weather)');
    else if (w.type === 'radiation') tones.set(p.id, 'var(--field-radiation)');
    else if (w.type === 'buoy' || w.type === 'lake' || w.type === 'snow' || w.type === 'river_bed' || w.type === 'river_town') tones.set(p.id, 'var(--field-water)');
    else if (w.type === 'alert_list' || w.type === 'official_warnings' || (w.type === 'stat' && w.count)) tones.set(p.id, 'var(--state-warning)');
    else if (('series' in w && w.series) || ('quantity' in w && w.quantity)) tones.set(p.id, 'var(--field-other)');
    else if (w.type === 'indicator' && INDICATORS[w.code]) tones.set(p.id, INDICATORS[w.code]!);
    else {
      const subject = subjectOf(w, p.id);
      if (!slots.has(subject)) slots.set(subject, slots.size);
      tones.set(p.id, slot(slots.get(subject)!));
    }
  }
  return tones;
}
