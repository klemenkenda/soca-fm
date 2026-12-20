// The states every page and widget shares: loading, nothing, old, refused, failed.
import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ApiError } from '../api/client';
import { formatAge } from '../format';
import css from './states.module.css';

export function Loading() {
  const { t } = useTranslation();
  return (
    <p className={css.state} role="status">
      {t('state.loading')}
    </p>
  );
}

export function NoData() {
  const { t } = useTranslation();
  return <p className={css.state}>{t('state.noData')}</p>;
}

/** The newest data is older than it should be; `ageS` is how old. */
export function Stale({ ageS }: { ageS: number }) {
  const { t, i18n } = useTranslation();
  return (
    <p className={`${css.state} ${css.warn}`} role="status">
      {t('state.stale', { age: formatAge(ageS, i18n.language) })}
    </p>
  );
}

export function Forbidden() {
  const { t } = useTranslation();
  return <p className={css.state}>{t('state.forbidden')}</p>;
}

/** `message` says what failed when the page knows better than "could not be loaded". */
export function Failed({ onRetry, message }: { onRetry?: () => void; message?: string }) {
  const { t } = useTranslation();
  return (
    <div className={`${css.state} ${css.bad}`} role="alert">
      <p>{message ?? t('state.failed')}</p>
      {onRetry && (
        <button type="button" className={css.retry} onClick={onRetry}>
          {t('state.retry')}
        </button>
      )}
    </div>
  );
}

/** A query's answer, or the state that stands in for it. */
export function Answer<T>({
  query,
  isEmpty,
  failed,
  children,
}: {
  query: UseQueryResult<T>;
  isEmpty?: (data: T) => boolean;
  /** What to say for a failure with this HTTP status, where the page knows. */
  failed?: (status: number) => string | undefined;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <Loading />;
  if (query.isError) {
    const status = query.error instanceof ApiError ? query.error.status : 0;
    // 404 as well: the API answers so for what the caller may not know exists.
    if (status === 403 || status === 404) return <Forbidden />;
    return <Failed onRetry={() => void query.refetch()} message={failed?.(status)} />;
  }
  if (isEmpty?.(query.data)) return <NoData />;
  return <>{children(query.data)}</>;
}
