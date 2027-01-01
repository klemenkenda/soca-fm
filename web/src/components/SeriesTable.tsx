// A list of series, a page at a time.
import type { UseInfiniteQueryResult, InfiniteData } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { CSSProperties } from 'react';

import { Link } from './Link';
import type { Schemas } from '../api/client';
import { useQuantities } from '../api/queries';
import { quantityColour } from '../colours';
import { formatCount, formatDay, formatNumber, formatPeriod, formatUnit, plainCode, shownUnit } from '../format';
import flow from './catalogue/catalogue.module.css';
import css from '../pages/page.module.css';
import { Icon } from '../shell/icons';
import { Attribution } from './Attribution';
import { listed } from './remarks';
import { Failed, Loading, NoData } from './states';
import { placeName } from '../placeName';

type List = UseInfiniteQueryResult<InfiniteData<Schemas['SeriesPage']>>;

/** What a series is, in words: its statistic and period, then its place. */
export function useDescribe() {
  const { t } = useTranslation();
  return (series: Schemas['Series']) =>
    [
      [
        t(`statistic.${series.statistic}`, { defaultValue: plainCode(series.statistic) }),
        series.period_s ? formatPeriod(series.period_s) : '',
      ]
        .filter(Boolean)
        .join(', '),
      series.official ? t('series.officialShort') : '',
    ]
      .filter(Boolean)
      .join('; ');
}

export function SeriesTable({
  list,
  picked,
  onPick,
}: {
  list: List;
  /** where a list lets one choose a series to look at below it: the chosen one */
  picked?: number | null;
  onPick?: (series: Schemas['Series']) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  const describe = useDescribe();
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
              <th>{t('series.description')}</th>
              <th>{t('source.coverage')}</th>
              <th className={css.num}>{t('series.values')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((series) => {
              const code = series.quantity ?? series.variable ?? '';
              const unit = formatUnit(shownUnit(series.unit));
              const { name, english } = listed(t, lang, series, quantities.data?.get(code)?.name, plainCode(code));
              const chosen = picked === series.series_id;
              return (
                <tr
                  key={series.series_id}
                  aria-current={chosen || undefined}
                  className={chosen ? css.picked : undefined}
                >
                  <td>
                    <span
                      className={flow.dot}
                      style={{ '--c': quantityColour(series.quantity) } as CSSProperties}
                      aria-hidden="true"
                    />
                    {onPick ? (
                      <button
                        type="button"
                        className={css.pick}
                        aria-pressed={chosen}
                        onClick={() => onPick(series)}
                        title={t('explore.pick')}
                      >
                        {name}
                      </button>
                    ) : (
                      <Link to={`/series/${series.series_id}`}>{name}</Link>
                    )}
                    {english && (
                      <span className={css.sub} lang="en">
                        {english}
                      </span>
                    )}
                    {unit && <span className={css.sub}>{unit}</span>}
                  </td>
                  <td>
                    {series.place ? (
                      <span className={css.placeCell}>
                        {series.entity_id != null ? (
                          <Link to={`/entities/${series.entity_id}`}>{placeName(series.place, t)}</Link>
                        ) : (
                          placeName(series.place, t)
                        )}
                        {series.entity_id != null && series.on_map !== false && (
                          <Link
                            className={css.mapLink}
                            to={`/map?place=${series.entity_id}`}
                            title={t('explore.onMap')}
                            aria-label={t('explore.onMapOf', { place: placeName(series.place, t) })}
                          >
                            <Icon name="pin" size={14} />
                          </Link>
                        )}
                      </span>
                    ) : null}
                    <span className={css.sub}>{describe(series)}</span>
                    <span className={`${css.sub} ${css.key}`}>{series.key}</span>
                  </td>
                  <td>
                    {series.first_ts && series.last_ts
                      ? `${formatDay(series.first_ts, lang)} – ${formatDay(series.last_ts, lang)}`
                      : t('state.noData')}
                  </td>
                  <td className={css.num} title={series.n_obs == null ? undefined : formatNumber(series.n_obs, lang)}>
                    {series.n_obs == null ? '' : formatCount(series.n_obs, lang)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {list.hasNextPage && (
        <button
          type="button"
          className={`${css.button} ${css.more}`}
          disabled={list.isFetchingNextPage}
          onClick={() => void list.fetchNextPage()}
        >
          {t('list.more')}
        </button>
      )}
      <Attribution credits={[...credits.values()]} />
    </>
  );
}
