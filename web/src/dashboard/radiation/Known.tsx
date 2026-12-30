// An answer of the network, or the words for who has no access to it: that there is such a page, and no number.
import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../../components/Link';
import { useMe } from '../../api/queries';
import { Answer } from '../../components/states';
import css from './radiation.module.css';

/** `first`: the part at the top of the page, which says it in full; the others in a line. */
export function Known<T extends { allowed: boolean }>({ query, first = false, children }: { query: UseQueryResult<T>; first?: boolean; children: (data: T) => ReactNode }) {
  return <Answer query={query}>{(data) => (data.allowed ? <>{children(data)}</> : <Closed first={first} />)}</Answer>;
}

function Closed({ first }: { first: boolean }) {
  const { t } = useTranslation();
  const me = useMe();
  if (!first) return <p className={css.closed}>{t('radiation.closedShort')}</p>;
  return (
    <div className={css.closed}>
      <p>{t('radiation.closed')}</p>
      {me.data?.anonymous && <Link to="/login">{t('radiation.login')}</Link>}
    </div>
  );
}
