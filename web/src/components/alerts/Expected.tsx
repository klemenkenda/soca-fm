// What the forecasts expect: thresholds likely to be passed in the coming days. Kept apart from the
// open warnings everywhere, for these have not happened.
import { useTranslation } from 'react-i18next';

import { useExpected } from '../../api/queries';
import css from '../overview/overview.module.css';
import { AlertList } from './AlertList';

/** `group`: of the forecasts (rivers, air); without it all. `quiet`: nothing at all when nothing is expected. */
export function Expected({ group, quiet = false, most = 8 }: { group?: string; quiet?: boolean; most?: number }) {
  const { t, i18n } = useTranslation();
  const expected = useExpected(i18n.language);
  const items = (expected.data?.items ?? []).filter((a) => !group || a.expected?.group === group);
  if (quiet && items.length === 0) return null;
  return (
    <section className={css.expected} aria-label={t('expected.title')}>
      <h3>{t('expected.title')}</h3>
      {expected.isPending ? (
        <p className={css.quiet}>{t('state.loading')}</p>
      ) : expected.isError ? (
        <p className={css.quiet}>{t('state.failed')}</p>
      ) : items.length === 0 ? (
        <p className={css.quiet}>{t('expected.none')}</p>
      ) : (
        <>
          <AlertList items={items.slice(0, most)} />
          {items.length > most && <p className={css.quiet}>{t('expected.more', { count: items.length - most })}</p>}
        </>
      )}
    </section>
  );
}
