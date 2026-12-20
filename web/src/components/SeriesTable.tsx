// A list of series, a page at a time.
import type { UseInfiniteQueryResult, InfiniteData } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import type { Schemas } from '../api/client';
import { useQuantities } from '../api/queries';
import { formatDay, formatNumber, formatPeriod, formatUnit, plainCode } from '../format';
import css from '../pages/page.module.css';
import { Attribution } from './Attribution';
import { Failed, Loading, NoData } from './states';

type List = UseInfiniteQueryResult<InfiniteData<Schemas['SeriesPage']>>;

export function SeriesTable({ list }: { list: List }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  if (list.isPending) return <Loading />;
  if (list.isError) return <Failed onRetry={() => void list.refetch()} />;
  const items = list.data.pages.flatMap((page) => page.items);
  if (items.length === 0) return <NoData />;
  const credits = new Map(list.data.pages.flatMap((page) => page.attribution ?? []).map((c) => [c.source, c]));

  return (
    <>
      <div className={css.scroll}>
        <table className={css.table}>
          <thead>
            <tr>
              <th>{t('series.quantity')}</th>
              <th>{t('series.key')}</th>
              <th>{t('series.period')}</th>
              <th>{t('source.coverage')}</th>
              <th className={css.num}>{t('series.values')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((series) => {
              const code = series.quantity ?? series.variable ?? '';
              const unit = formatUnit(series.unit);
              return (
                <tr key={series.series_id}>
                  <td>
                    <Link to={`/series/${series.series_id}`}>{quantities.data?.get(code)?.name ?? plainCode(code)}</Link>
                    {unit && <span className={css.sub}>{unit}</span>}
                  </td>
                  <td className={css.key}>{series.key}</td>
                  <td>{formatPeriod(series.period_s)}</td>
                  <td>
                    {series.first_ts && series.last_ts
                      ? `${formatDay(series.first_ts, lang)} – ${formatDay(series.last_ts, lang)}`
                      : t('state.noData')}
                  </td>
                  <td className={css.num}>{series.n_obs == null ? '' : formatNumber(series.n_obs, lang)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {list.hasNextPage && (
        <button type="button" className={`${css.button} ${css.more}`} disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {t('list.more')}
        </button>
      )}
      <Attribution credits={[...credits.values()]} />
    </>
  );
}
