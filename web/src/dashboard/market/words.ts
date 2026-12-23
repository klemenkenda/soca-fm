import { useTranslation } from 'react-i18next';

import { dateFormat, formatNumber } from '../../format';
import type { Kind, Sold } from './data';

export function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const num = (v: number) => formatNumber(v, lang, 0);
  return {
    t, lang, num,
    eur: (v: number) => t('market.eur', { v: num(v) }),
    price: (v: number | null | undefined, kind: Kind) => (v == null ? '–' : t(kind === 'flat' ? 'market.eurM2' : 'market.eur', { v: num(v) })),
    sold: (s: Sold | undefined) => (s === '<5' ? t('market.few') : typeof s === 'number' ? num(s) : '–'),
    date: (d: string) => dateFormat(lang, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${d}T00:00:00Z`)),
  }; // prettier-ignore
}
