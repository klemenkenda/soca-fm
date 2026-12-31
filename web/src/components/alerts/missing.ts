// Missing data in words: one line per station and cause, and one per source that lost many stations (D-198).
// The API puts the alerts together; here each group becomes a line that the lists and the map can draw.
import type { TFunction } from 'i18next';

import type { Alert, MissingPlace, MissingSource } from '../../api/queries';
import { formatDuration, formatInstant, seriesLabel } from '../../format';
import { saysLittle } from '../remarks';

const KINDS = ['meteo', 'hydro', 'air_quality', 'groundwater', 'sea', 'radiation'];

export function sourceTitle(s: MissingSource, t: TFunction): string {
  // the rules speak of the source themselves: their title has the numbers, in series
  const said = s.alerts[0]?.title;
  const numbers = said?.match(/: (\d+) of (\d+) series /);
  if (numbers)
    return t('missing.series', {
      source: t(`missing.name.${s.source}`, { defaultValue: s.source }),
      silent: numbers[1],
      live: numbers[2],
    });
  if (said) return said;
  const kind = s.kind && KINDS.includes(s.kind) ? s.kind : 'other';
  return t('missing.source', {
    source: t(`missing.name.${s.source}`, { defaultValue: s.source }),
    silent: s.silent,
    stations: s.stations,
    kind: t(`missing.stations.${kind}`),
  });
}

/** From when to when the stations of a source had their last values. */
export function sourceDetail(s: MissingSource, t: TFunction, lang: string): string {
  if (!s.first_at || !s.last_at) return t('alertKind.silent');
  const from = formatInstant(s.first_at, lang);
  const to = formatInstant(s.last_at, lang);
  return from === to ? t('missing.lastAt', { time: to }) : t('missing.lastBetween', { from, to });
}

export function placeTitle(p: MissingPlace, t: TFunction): string {
  const first = p.alerts[0]!;
  if (p.entity_id == null || !p.place) return first.title;
  if (p.whole) return t('missing.whole', { place: p.place });
  // one measurement: the alert's own title names it
  if (p.alerts.length === 1) return first.title;
  return t(p.cause === 'gap' ? 'missing.gap' : 'missing.part', { place: p.place, count: p.alerts.length });
}

/** The measurement: its quantity, and the name of its own where the station has several of that quantity. */
export function measurementName(a: Alert, p: MissingPlace, nameOf: (code: string) => string): string | null {
  if (!a.quantity) return null;
  const several = new Set(p.alerts.filter((o) => o.quantity === a.quantity).map((o) => o.series_name)).size > 1;
  return several || saysLittle(a.quantity) ? seriesLabel({ name: a.series_name }, nameOf(a.quantity)) : nameOf(a.quantity);
}

export function placeDetail(p: MissingPlace, t: TFunction, lang: string, now: number, nameOf: (code: string) => string): string {
  const names = [...new Set(p.alerts.map((a) => measurementName(a, p, nameOf)))].filter((x): x is string => !!x);
  return [
    p.cause === 'silent' && p.last_value_at
      ? t('alertDetail.silent', { duration: formatDuration((now - Date.parse(p.last_value_at)) / 1000, lang) })
      : t(`alertKind.${p.cause}`),
    p.whole || names.length === 0 ? t('missing.measurements', { count: p.alerts.length }) : p.alerts.length > 1 ? names.join(', ') : null,
    p.back > 0 ? t('missing.back', { count: p.back }) : null,
  ]
    .filter(Boolean)
    .join('; ');
}

export const alertsOf = (s: MissingSource): Alert[] => [...s.alerts, ...s.places.flatMap((p) => p.alerts)];
/** What an acknowledgement of a group is for: those that nobody has seen yet. */
export const unseen = (alerts: Alert[]): number[] => alerts.filter((a) => a.state === 'open').map((a) => a.alert_id);

/** A station as one alert, for the lists and the map that draw alerts. */
export const placeAsAlert = (p: MissingPlace, t: TFunction): Alert => ({
  ...p.alerts[0]!,
  title: placeTitle(p, t),
  level: p.level,
  state: p.state,
  opened_at: p.opened_at,
});

/** A source as one alert: it stands at no place. */
export const sourceAsAlert = (s: MissingSource, t: TFunction): Alert => ({
  ...(s.alerts[0] ?? s.places[0]!.alerts[0]!),
  title: sourceTitle(s, t),
  subject: `source:${s.source}`,
  entity_id: null,
  series_id: null,
  lat: null,
  lon: null,
  level: s.level,
  state: s.state,
  opened_at: s.opened_at,
});
