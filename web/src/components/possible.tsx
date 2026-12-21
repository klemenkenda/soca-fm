// Values that cannot be right (a petrol price of 0.001 EUR/L): judged by the range of the quantity, never
// by a rule for one source. The place stays; its impossible value is marked and not shown as a number. Only a map of
// one quantity, where the place has nothing else to show, leaves it out and says so.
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

/** What stands in place of such a value. For a price the provider probably means that there is none. */
export const insteadOf = (quantity: string | null | undefined) =>
  quantity === 'fuel_price' ? 'possible.noPrice' : 'possible.short';

/** Says that values are not shown (`marked`) or whole places left out; nothing when there are none. */
export function LeftOut({
  places,
  marked = false,
  to,
  title,
}: {
  places: number;
  marked?: boolean;
  to?: string;
  title?: string;
}) {
  const { t, i18n } = useTranslation();
  if (places === 0) return null;
  return (
    <p className={css.leftOut} role="note" title={title}>
      {t(marked ? 'possible.marked' : 'possible.leftOut', { count: places, n: formatNumber(places, i18n.language) })}
      {to && (
        <>
          {' '}
          <Link to={to}>{t('possible.which')}</Link>
        </>
      )}
    </p>
  );
}
