// The store behind the API, at the top of the overview: the loader's lag and how much the caller
// sees of what there is, each number with its unit and time.
import { useTranslation } from 'react-i18next';

import { useMe, useReady, useSources } from '../api/queries';
import { Answer } from '../components/states';
import { Value } from '../components/Value';
import css from './Situation.module.css';

/** The loader normally follows the files within a minute; five minutes behind is worth a mark. */
const LOADER_STALE_S = 300;

/** What the store holds that is no time series, counted for everybody (D-126). */
const NOT_SERIES = [
  ['events', 'situation.events'],
  ['buildings', 'situation.buildings'],
  ['places', 'situation.places'],
  ['road_sections', 'situation.roadSections'],
] as const;

export function StoreStrip() {
  const { t, i18n } = useTranslation();
  const ready = useReady();
  const sources = useSources(i18n.language);
  const me = useMe();

  return (
    <section className={css.strip} aria-label={t('situation.store')}>
      <h2 className={css.stripTitle}>{t('situation.store')}</h2>
      <div className={css.cells}>
        <Answer query={ready} failed={(status) => (status === 503 ? t('situation.notReady') : undefined)}>
          {(data) => (
            <Value
              label={t('situation.lag')}
              value={data.loader_lag_s}
              unit={t('unit.second')}
              time={data.last_loaded}
              staleAfterS={LOADER_STALE_S}
              maxDigits={0}
            />
          )}
        </Answer>
        <Answer query={sources} isEmpty={(data) => data.items.length === 0}>
          {(data) => {
            const series = data.items.reduce((sum, source) => sum + source.n_series, 0);
            const values = data.items.reduce((sum, source) => sum + source.n_obs, 0);
            const partial =
              data.total != null &&
              (data.total.sources > data.items.length ||
                data.total.series > series ||
                data.total.observations > values);
            return (
              <>
                <Value
                  label={t('situation.sources')}
                  value={data.items.length}
                  of={data.total?.sources}
                  time={sources.dataUpdatedAt}
                />
                <Value
                  label={t('situation.series')}
                  value={series}
                  of={data.total?.series}
                  time={sources.dataUpdatedAt}
                />
                <Value
                  label={t('situation.values')}
                  value={values}
                  of={data.total?.observations}
                  compact
                  time={sources.dataUpdatedAt}
                />
                {NOT_SERIES.map(
                  ([key, label]) =>
                    !!data.total?.[key] && (
                      <Value key={key} label={t(label)} value={data.total[key]} time={sources.dataUpdatedAt} />
                    ),
                )}
                {partial && (
                  <p className={css.note}>
                    {me.data && !me.data.anonymous ? t('situation.partRole') : t('situation.partPublic')}
                  </p>
                )}
              </>
            );
          }}
        </Answer>
      </div>
    </section>
  );
}
