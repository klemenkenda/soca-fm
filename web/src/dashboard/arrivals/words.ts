import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../../api/client';
import type { Family } from '../../components/catalogue/fields';
import { formatAge, formatLocalDay, formatNumber, ZONE } from '../../format';
import { wall, type Unit } from './scale';

export function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  return useMemo(() => {
    const place = lang === 'sl' ? 'sl-SI' : 'en-GB';
    const say = (at: number, how: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(place, { ...how, timeZone: ZONE }).format(at);
    const clock = (at: number) => say(at, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
    const day = (at: number) => say(at, { weekday: 'short', day: 'numeric', month: 'numeric' });
    const date = (at: number) => say(at, { day: 'numeric', month: 'numeric' });
    const year = (at: number) => say(at, { year: 'numeric' });
    const num = (n: number) => formatNumber(n, lang, 0);
    const amount = (s: Schemas['Arrival']) =>
      [
        s.n_series ? t('arrivals.series', { count: s.n_series, n: num(s.n_series) }) : '',
        s.n_events ? t('arrivals.events', { count: s.n_events, n: num(s.n_events) }) : '',
        !s.n_series && s.n_records ? t('arrivals.records', { count: s.n_records, n: num(s.n_records) }) : '',
      ]
        .filter(Boolean)
        .join(', ');
    /** How far the data reach now: an age for what lives, a date for what ended or lies ahead. */
    const reach = (s: Schemas['Arrival'], now: number) => {
      if (!s.last_ts) return '';
      const last = Date.parse(s.last_ts);
      if (last > now + 3_600_000) return t('arrivals.ahead', { day: formatLocalDay(last, lang) });
      return now - last < 7 * 86_400_000 ? formatAge(Math.max(0, now - last) / 1000, lang) : t('arrivals.until', { day: formatLocalDay(last, lang) });
    };
    return {
      t, lang, clock, day, num, amount, reach,
      /** With the year once the story, from its first moment to now, holds more than one. */
      momentIn: (first: number, now: number) => (at: number) =>
        `${year(first) === year(now) ? day(at) : say(at, { weekday: 'short', day: 'numeric', month: 'numeric', year: 'numeric' })} ${clock(at)}`,
      full: (at: number) => `${say(at, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}, ${clock(at)}`,
      field: (f: Family) => (f === 'other' ? t('arrivals.registers') : t(`field.${f}`)),
      forecast: (group: string, title: string) => t(`forecasts.group.${group}`, { defaultValue: title }),
      /** What stands under the line at the beginning of a piece. */
      tick: (at: number, unit: Unit, tight: boolean) => {
        const w = new Date(wall(at));
        if (unit === 'year') return say(at, { year: 'numeric' });
        if (unit === 'month' || unit === 'quarter') return w.getUTCMonth() === 0 ? say(at, { year: 'numeric' }) : say(at, { month: 'short' });
        if (unit === 'week' || (unit === 'day' && tight)) return date(at);
        return unit === 'day' || w.getUTCHours() + w.getUTCMinutes() === 0 ? day(at) : clock(at);
      },
      /** A busiest day, week or month by its name. */
      piece: (from: number, unit: 'day' | 'week' | 'month') =>
        unit === 'day'
          ? say(from, { weekday: 'long', day: 'numeric', month: 'numeric' })
          : unit === 'week'
            ? t('arrivals.weekOf', { day: say(from, { day: 'numeric', month: 'numeric', year: 'numeric' }) })
            : say(from, { month: 'long', year: 'numeric' }),
    }; // prettier-ignore
  }, [t, lang]);
}
