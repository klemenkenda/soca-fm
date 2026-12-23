import type { ReactNode } from 'react';

import { ApiError } from '../../api/client';
import { Answer } from '../../components/states';
import { useWords } from '../radiation/words';
import { useBattery, type Battery } from './data';

/** The answer, or why there is none: not worked out yet, or a year with too many days without a price. */
export function Known({ children }: { children: (b: Battery) => ReactNode }) {
  const { t, num } = useWords();
  const query = useBattery();
  if (query.error instanceof ApiError && query.error.status === 404) return <p>{t('gridBattery.notYet')}</p>;
  return <Answer query={query}>{(b) => (b.whole_year && b.cases.length > 0 ? children(b) : <p>{t('gridBattery.noYear', { n: num(b.missing.length) })}</p>)}</Answer>;
}
