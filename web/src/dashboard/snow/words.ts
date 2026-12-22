import { useTranslation } from 'react-i18next';

import { formatNumber, locale } from '../../format';
import type { Snow } from './data';

/** "2000/01" */
export const winterName = (year: number) => `${year}/${String((year + 1) % 100).padStart(2, '0')}`;

export function useWords(snow: Snow) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const day = (i: number, dateStyle: 'long' | 'medium' = 'long') => new Intl.DateTimeFormat(locale(lang), { dateStyle, timeZone: 'UTC' }).format(snow.date(i));
  const num = (v: number, digits = 0) => formatNumber(v, lang, digits).replace(/^-/, '−');
  const depth = (v: number | null) => (v === null ? t('snow.unknown') : v === 0 ? t('snow.bare') : t('snow.deep', { v: num(v) }));
  const say = (i: number) => {
    const fresh = snow.fresh[i];
    return `${day(i)}: ${depth(snow.value(i))}${fresh ? `, ${t('snow.freshIs', { v: num(fresh) })}` : ''}`;
  };
  return { t, lang, day, num, depth, say };
}
