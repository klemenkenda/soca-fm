// The day in words, the same for the drawing, the slider and the reader of a screen.
import { useTranslation } from 'react-i18next';

import { formatNumber, locale } from '../../format';
import { BOHINJ, type Lake, type Moment } from './data';

export function useWords(lake: Lake) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const day = (d: Date) => new Intl.DateTimeFormat(locale(lang), { dateStyle: 'long', timeZone: 'UTC' }).format(d);
  const num = (v: number, digits = 1) => formatNumber(v, lang, digits);
  const size = (km2: number) => `${num(km2)} km²`;
  /** The one sentence that says it all: for the slider and for tables. */
  const say = (m: Moment) => {
    if (m.level === null) return `${day(m.date)}: ${t('lake.noLevel')}`;
    const water = m.area ? t('lake.areaRange', { area: size(m.area.area), low: num(m.area.low), high: size(m.area.high) }) : t(m.kind === 'future' ? 'lake.tooHighAhead' : 'lake.tooHigh', { top: lake.raw.top_cm });
    return `${day(m.date)}: ${t('lake.levelIs', { level: num(m.level, 0) })}, ${water}`;
  };
  /** Beside something known. */
  const compare = (km2: number) => {
    const times = km2 / BOHINJ;
    if (times >= 1.15) return t('lake.bohinjTimes', { n: num(times) });
    if (times >= 0.85) return t('lake.bohinjSame');
    return t('lake.bohinjPart', { n: num(times * 100, 0) });
  };
  return { t, lang, day, num, size, say, compare };
}
