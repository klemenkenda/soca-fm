// One series: what it measures, how it is stamped and where it is from; its curve and a file of it.
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { Link } from '../components/Link';
import { TabName } from '../components/TabName';
import { downloadUrl, useMe, useQuantities, useSeries } from '../api/queries';
import { hasRole } from '../auth';
import flow from '../components/catalogue/catalogue.module.css';
import { OfficialWarningsAt } from '../components/alerts/OfficialWarnings';
import { SourceNote } from '../components/Attribution';
import { Download } from '../components/Download';
import { impossible } from '../components/possible';
import { listed, sampled } from '../components/remarks';
import { SeriesChart } from '../components/SeriesChart';
import { SeriesForecast } from '../components/SeriesForecast';
import { Answer } from '../components/states';
import states from '../components/states.module.css';
import { Value } from '../components/Value';
import { formatCount, formatInstant, formatNumber, formatPeriod, formatUnit, plainCode } from '../format';
import { placeName } from '../placeName';
import css from './page.module.css';

/** With `crumb` it stands within another page, as `EntityPage` does. */
export function SeriesPage({ crumb }: { crumb?: ReactNode } = {}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const id = Number(useParams().id);
  const series = useSeries(id);
  const quantities = useQuantities(lang);
  const me = useMe();
  const Title = crumb ? 'h2' : 'h1';
  const insider = hasRole(me.data, 'viewer'); // the catalogue is for those who are logged in

  return (
    <>
      {(crumb || insider) && <p className={css.crumbs}>{crumb ?? <Link to="/catalogue">{t('catalogue.title')}</Link>}</p>}
      <Answer query={series}>
        {(data) => {
          const code = data.quantity ?? data.variable ?? '';
          const quantity = quantities.data?.get(code)?.name ?? plainCode(code);
          const { name, english } = listed(t, lang, data, quantities.data?.get(code)?.name, plainCode(code));
          const lead = [data.place && placeName(data.place, t), name === quantity ? null : quantity].filter(Boolean).join(' · ');
          const wrong = impossible(data.latest?.value, data.unit, quantities.data?.get(code));
          return (
            <>
              <TabName name={[data.place && placeName(data.place, t), name].filter(Boolean).join(', ')} />
              <Title>{name}</Title>
              {lead && <p className={css.lead}>{lead}</p>}
              {english && (
                <p className={css.lead} lang="en">
                  {english}
                </p>
              )}
              {data.entity_id != null && <OfficialWarningsAt entity={data.entity_id} />}
              <div className={css.card}>
                <div className={css.cardHead}>
                  <Value
                    label={t('series.latest')}
                    value={wrong ? null : data.latest?.value}
                    remark={data.latest?.remark}
                    unit={formatUnit(data.unit)}
                    time={data.latest?.ts}
                    timeLabel={data.time_label}
                    sample={sampled(data)}
                    maxDigits={3}
                    lastTime={data.latest ? null : data.last_ts}
                  />
                  {me.data?.may_download && (
                    <Download
                      className={flow.download}
                      href={downloadUrl({ series: [data.series_id] })}
                      sources={[data.source]}
                    >
                      {t('catalogue.download')}
                    </Download>
                  )}
                </div>
                {(wrong || (data.latest && data.latest.value == null)) && (
                  <p className={states.leftOut} role="note">
                    {t(wrong ? 'possible.here' : 'possible.invalidHere')}
                  </p>
                )}
                <SeriesChart series={data} label={name} />
                <SourceNote source={data.source} first={data.first_ts} seriesKey={data.key} />
              </div>
              <SeriesForecast series={data} />
              <section className={css.section}>
                <h2>{t('series.about')}</h2>
                <dl className={css.facts}>
                  <dt>{t('series.key')}</dt>
                  <dd className={css.key}>{data.key}</dd>
                  <dt>{t('series.source')}</dt>
                  <dd>
                    {insider ? (
                      <Link to={`/catalogue/sources/${encodeURIComponent(data.source)}`}>{data.source}</Link>
                    ) : (
                      data.source
                    )}
                  </dd>
                  {data.entity_id != null && (
                    <>
                      <dt>{t('series.place')}</dt>
                      <dd className={css.placeCell}>
                        <Link to={`/entities/${data.entity_id}`}>{data.place ? placeName(data.place, t) : t('series.openPlace')}</Link>
                        <Link to={`/map?place=${data.entity_id}`}>{t('explore.onMap')}</Link>
                      </dd>
                    </>
                  )}
                  <dt>{t('series.kind')}</dt>
                  <dd>
                    {t(`kind.${data.kind}`, {
                      defaultValue: plainCode(data.kind),
                    })}
                    {data.official && `, ${t('series.official')}`}
                  </dd>
                  <dt>{t('series.statistic')}</dt>
                  <dd>
                    {t(`statistic.${sampled(data) && data.statistic === 'instant' ? 'sample' : data.statistic}`, {
                      defaultValue: plainCode(data.statistic),
                    })}
                    {data.period_s ? `, ${formatPeriod(data.period_s)}` : ''}
                  </dd>
                  <dt>{t('series.stamp')}</dt>
                  <dd>
                    {t(`timeLabel.${data.time_label}`)}
                    {'; '}
                    {t(`timeSource.${data.time_source}`)}
                  </dd>
                  <dt>{t('source.coverage')}</dt>
                  <dd>
                    {data.first_ts && data.last_ts
                      ? `${formatInstant(data.first_ts, lang, data.time_label)} – ${formatInstant(data.last_ts, lang, data.time_label)}`
                      : t('state.noData')}
                  </dd>
                  <dt>{t('series.values')}</dt>
                  <dd title={data.n_obs == null ? undefined : formatNumber(data.n_obs, lang)}>
                    {data.n_obs == null ? t('state.noData') : formatCount(data.n_obs, lang)}
                  </dd>
                  <dt>{t('source.access')}</dt>
                  <dd>{t(`access.${data.access_class}`)}</dd>
                </dl>
              </section>
            </>
          );
        }}
      </Answer>
    </>
  );
}
