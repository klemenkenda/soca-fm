import { useTranslation } from 'react-i18next';

import { dateFormat, formatNumber } from '../../format';
import type { River } from './data';

export function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const cm = (v: number) => t('lake.cm', { v: formatNumber(Math.round(v), lang, 0) });
  const written = (d: Date) => dateFormat(lang, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(d);
  return {
    t, lang, cm,
    num: (v: number) => formatNumber(v, lang, 0),
    day: (river: River, i: number) => written(river.date(i)),
    paper: (p: { paper: string; day: string }) => `${p.paper}, ${written(new Date(`${p.day}T00:00:00Z`))}`,
    range: (r: { low: number; high: number }) => (r.low === r.high ? t('town.about', { v: r.low }) : `${r.low}–${r.high} cm`),
  }; // prettier-ignore
}
