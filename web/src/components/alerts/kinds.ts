// What an alert is about, for its icon and its line of text. One place, so that the alerts page, the
// map and the overview draw and say the same.
//   shape   what it regards: a triangle for a hazard, a circle for one sensor, a square for a source or the system,
//           a diamond for something reported to have happened
//   glyph   its type: water, air, radiation ...; no signal, a flat line, a spike ...
//   level   its severity: outlined for a warning, filled for an alarm (never colour alone)
import type { TFunction } from 'i18next';

import type { Alert } from '../../api/queries';
import { formatDuration, formatNumber, formatTime, formatUnit } from '../../format';

export type Shape = 'hazard' | 'sensor' | 'source' | 'report';
export const HAZARDS = ['water', 'air', 'radiation', 'temperature', 'wind', 'other'] as const;
/** Nothing comes, or not everything (class `data`); what comes looks wrong (class `values`). */
export const MISSING = ['silent', 'gap'] as const;
export const WRONG = ['jump', 'spike', 'flatline', 'range', 'neighbour'] as const;
export type Glyph = (typeof HAZARDS)[number] | (typeof MISSING)[number] | (typeof WRONG)[number] | 'system' | 'jam';

const OF_QUANTITY: Record<string, Glyph> = {
  discharge: 'water',
  water_level: 'water',
  sea_level: 'water',
  groundwater_level: 'water',
  precipitation: 'water',
  pm10: 'air',
  pm2_5: 'air',
  no2: 'air',
  so2: 'air',
  o3: 'air',
  co: 'air',
  benzene: 'air',
  dose_rate: 'radiation',
  air_temperature: 'temperature',
  water_temperature: 'temperature',
  wind_speed: 'wind',
};
/** The rules on the data by the beginning of their code: stale, stale_daily; flatline, flatline_co. */
const OF_RULE: [string, Glyph][] = [
  ['stale', 'silent'],
  ['gap', 'gap'],
  ['flatline', 'flatline'],
  ['range', 'range'],
  ['spike', 'spike'],
  ['jump', 'jump'],
  ['neighbour', 'neighbour'],
];

type Judged = Pick<Alert, 'class' | 'rule' | 'subject' | 'quantity'>;

export function shapeOf(a: Judged): Shape {
  if (a.class === 'hazard') return 'hazard';
  return a.subject.startsWith('series:') ? 'sensor' : 'source';
}

export function glyphOf(a: Judged): Glyph {
  if (a.class === 'hazard') return OF_QUANTITY[a.quantity ?? ''] ?? 'other';
  return OF_RULE.find(([start]) => a.rule.startsWith(start))?.[1] ?? 'system';
}

const isNumber = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** Many series of a source that jumped at once: how many of how many; null for any other alert. */
function crowdOf(a: Alert): { source: string; n: number; of: number } | null {
  const { together, of } = a.evidence ?? {};
  return glyphOf(a) === 'jump' && a.subject.startsWith('source:') && isNumber(together) && isNumber(of)
    ? { source: a.subject.slice('source:'.length), n: together, of }
    : null;
}

/** The title of an alert. The API has those of series and places in both languages, that of a whole source in English only. */
export function titleOfAlert(a: Alert, t: TFunction): string {
  const crowd = crowdOf(a);
  return crowd ? t('alertDetail.crowd', { ...crowd, source: t(`map.source.${crowd.source}`, { defaultValue: crowd.source }) }) : a.title;
}

/** The sentence of explanation, in the language of the page where we know it. */
export const textOfAlert = (a: Alert, t: TFunction): string | null | undefined => (crowdOf(a) ? t('alertDetail.crowdWhy') : a.text);

/** When the last measurement of a sensor that went silent came; null for any other alert. */
export function lastMeasurement(a: Alert): string | null {
  const at = a.evidence?.last_value_at;
  return glyphOf(a) === 'silent' && shapeOf(a) === 'sensor' && typeof at === 'string' && !isNaN(Date.parse(at))
    ? at
    : null;
}

/** The numbers of an alert as they are said: the wind in whole km/h, as in ARSO's warnings; the rest in its own unit. */
export function measuredIn(a: Pick<Alert, 'quantity' | 'unit'>, lang: string, digits = 3): (v: number) => string {
  if (a.quantity === 'wind_speed' && a.unit === 'm/s') return (v) => `${formatNumber(v * 3.6, lang, 0)} km/h`;
  const unit = formatUnit(a.unit);
  return (v) => `${formatNumber(v, lang, digits)}${unit ? ` ${unit}` : ''}`;
}

/**
 * The numbers of an alert in words, or its type where it has none to show. What `last_value` means
 * depends on the rule: a measurement for a threshold, but a count of equal values, a share or hours
 * for the rules on the data, so it is never shown as a measurement there.
 */
export function detailOf(a: Alert, t: TFunction, lang: string, now: number): string {
  const measured = measuredIn(a, lang);
  const ev = (a.evidence ?? {}) as Record<string, unknown>;
  const glyph = glyphOf(a);
  const kind = t(`alertKind.${glyph}`);
  if (a.expected && isNumber(a.threshold))
    return t('alertDetail.expected', {
      from: formatTime(a.expected.from, lang),
      threshold: measured(a.threshold),
      probability: formatNumber(100 * a.expected.probability, lang, 0),
      peak: measured(Number(a.expected.peak.toPrecision(3))), // a forecast is no more exact
    });
  if (a.class === 'hazard') {
    // of one that is over the peak: the last value is what closed it, on the good side of the threshold
    if (a.state === 'closed' && isNumber(a.peak_value) && isNumber(a.threshold))
      return t('alertDetail.peak', { value: measured(a.peak_value), threshold: measured(a.threshold) });
    if (!isNumber(a.last_value)) return kind;
    // the wind drops between two gusts while the alert goes on: the strongest gust is what it is about
    if (glyph === 'wind' && isNumber(a.peak_value) && isNumber(a.threshold))
      return t('alertDetail.gust', { value: measured(a.peak_value), threshold: measured(a.threshold), from: formatTime(a.opened_at, lang) });
    return isNumber(a.threshold)
      ? t('alertDetail.threshold', { value: measured(a.last_value), threshold: measured(a.threshold) })
      : measured(a.last_value);
  }
  const last = lastMeasurement(a);
  if (last) {
    const end = a.closed_at ? Date.parse(a.closed_at) : now;
    return t('alertDetail.silent', { duration: formatDuration((end - Date.parse(last)) / 1000, lang) });
  }
  if (glyph === 'gap' && isNumber(a.last_value))
    return t('alertDetail.gap', { share: formatNumber(a.last_value * 100, lang, 0) });
  if (glyph === 'flatline' && isNumber(ev.value)) return t('alertDetail.flatline', { value: measured(ev.value) });
  if (glyph === 'range' && isNumber(a.last_value)) {
    const value = measured(a.last_value);
    if (isNumber(ev.valid_max) && a.last_value > ev.valid_max)
      return t('alertDetail.above', { value, limit: measured(ev.valid_max) });
    if (isNumber(ev.valid_min) && a.last_value < ev.valid_min)
      return t('alertDetail.below', { value, limit: measured(ev.valid_min) });
    return value;
  }
  if (glyph === 'spike' && isNumber(ev.jump)) return t('alertDetail.spike', { value: measured(Math.abs(ev.jump)) });
  if (glyph === 'jump' && isNumber(ev.together))
    return t('alertDetail.jumpTogether', { n: formatNumber(ev.together, lang, 0) });
  if (glyph === 'jump' && isNumber(ev.from) && isNumber(ev.to))
    return t('alertDetail.jump', { from: measured(ev.from), to: measured(ev.to) });
  if (glyph === 'neighbour' && isNumber(ev.value) && isNumber(ev.median))
    return t('alertDetail.neighbour', { value: measured(ev.value), median: measured(ev.median) });
  return kind;
}
