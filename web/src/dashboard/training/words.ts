import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { useQuantities } from '../../api/queries';
import { formatCompact, formatLocalDay, formatNumber, plainCode } from '../../format';
import { WEEK, type Row } from './data';

export function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang).data;
  return useMemo(() => {
    const num = (n: number, digits = 0) => formatNumber(n, lang, digits);
    const quantity = (code: string) => quantities?.get(code)?.name ?? plainCode(code);
    return {
      t, lang, num, quantity,
      many: (n: number) => (n < 10_000 ? num(n) : formatCompact(n, lang)),
      day: (d: string) => formatLocalDay(d, lang),
      domain: (d: Row['domain']) => t(`field.${d}`),
      step: (s: number) => (s === 3600 ? t('training.step.hour') : s === 86400 ? t('training.step.day') : s === WEEK ? t('training.step.week') : t('training.step.minutes', { n: num(s / 60) })),
      /** The place first: ten series of one name are told apart by it. */
      title: (r: Pick<Row, 'name' | 'place'>) => (r.place && r.place !== r.name ? `${r.place}, ${r.name}` : r.name),
      /** From when to when, in years. */
      span: (r: Pick<Row, 'first' | 'last'>) => (!r.first || !r.last ? '' : [...new Set([r.first.slice(0, 4), r.last.slice(0, 4)])].join('–')),
      reason: (r: NonNullable<Row['reason']>) =>
        t(`training.why.${r.code}`, { defaultValue: plainCode(r.code), n: r.n == null ? '?' : num(r.n, 2), of: r.of == null ? '?' : num(r.of, 2) }),
    }; // prettier-ignore
  }, [t, lang, quantities]);
}
