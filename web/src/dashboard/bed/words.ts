import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../format';
import { PERIODS, type Period } from './data';

export function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const num = (v: number) => formatNumber(Math.round(v), lang, 0).replace(/^-/, '−');
  const span = (p: Period) => PERIODS[p].join('–');
  /** "75 cm lower", "3 cm higher", "as high": against the first period. */
  const against = (lower: number) => (Math.round(lower) === 0 ? t('bed.same') : t(lower > 0 ? 'bed.lower' : 'bed.higher', { v: num(Math.abs(lower)) }));
  return { t, lang, num, span, against };
}
