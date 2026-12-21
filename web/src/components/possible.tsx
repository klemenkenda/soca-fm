// Values that cannot be right (a petrol price of 0.001 EUR/L): judged by the range of the quantity, never
// by a rule for one source. Maps leave them out and say so; the page of the series keeps the value.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import type { Schemas } from '../api/client';
import { formatNumber } from '../format';
import css from './states.module.css';

type Range = Pick<Schemas['Quantity'], 'unit' | 'valid_min' | 'valid_max'>;

/** Whether a value lies outside the range of its quantity. The range holds only in the quantity's own unit. */
export function impossible(
  value: number | null | undefined,
  unit: string | null | undefined,
  quantity: Range | undefined,
): boolean {
  if (value == null || !quantity || unit !== quantity.unit) return false;
  return (
    (quantity.valid_min != null && value < quantity.valid_min) ||
    (quantity.valid_max != null && value > quantity.valid_max)
  );
}

/** Says that something is left out because of such values; nothing when nothing is. */
export function LeftOut({ places, to, title }: { places: number; to?: string; title?: string }) {
  const { t, i18n } = useTranslation();
  if (places === 0) return null;
  return (
    <p className={css.leftOut} role="note" title={title}>
      {t('possible.leftOut', { count: places, n: formatNumber(places, i18n.language) })}
      {to && (
        <>
          {' '}
          <Link to={to}>{t('possible.which')}</Link>
        </>
      )}
    </p>
  );
}
