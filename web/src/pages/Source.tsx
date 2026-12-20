// One source: whose it is, under what licence, and its series.
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router';

import { useSeriesList, useSource } from '../api/queries';
import { SeriesTable } from '../components/SeriesTable';
import { Answer } from '../components/states';
import { formatDay, formatNumber, plainCode } from '../format';
import css from './page.module.css';

const web = (url: string | null | undefined) => (url && /^https?:\/\//i.test(url) ? url : undefined);

export function Source() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { name = '' } = useParams();
  const source = useSource(name);
  const series = useSeriesList({ source: name });

  return (
    <>
      <p className={css.crumbs}>
        <Link to="/catalogue">{t('catalogue.title')}</Link>
      </p>
      <Answer query={source}>
        {(data) => (
          <>
            <h1>{data.title}</h1>
            <dl className={css.facts}>
              <dt>{t('source.publisher')}</dt>
              <dd>{data.publisher ?? t('state.noData')}</dd>
              <dt>{t('source.domain')}</dt>
              <dd>{t(`domain.${data.domain}`, { defaultValue: plainCode(data.domain) })}</dd>
              <dt>{t('source.licence')}</dt>
              <dd>
                {data.licence ?? t('source.noLicence')}
                {web(data.licence_url) && (
                  <>
                    {' '}
                    <a href={web(data.licence_url)} target="_blank" rel="noreferrer noopener">
                      {t('source.licenceText')}
                    </a>
                  </>
                )}
              </dd>
              {data.attribution && (
                <>
                  <dt>{t('source.attribution')}</dt>
                  <dd>{data.attribution}</dd>
                </>
              )}
              <dt>{t('source.access')}</dt>
              <dd>{t(`access.${data.access_class}`)}</dd>
              <dt>{t('source.coverage')}</dt>
              <dd>
                {data.first_ts && data.last_ts
                  ? `${formatDay(data.first_ts, lang)} – ${formatDay(data.last_ts, lang)}`
                  : t('state.noData')}
              </dd>
              <dt>{t('source.series')}</dt>
              <dd>{formatNumber(data.n_series, lang)}</dd>
              {web(data.landing_url) && (
                <>
                  <dt>{t('source.origin')}</dt>
                  <dd>
                    <a href={web(data.landing_url)} target="_blank" rel="noreferrer noopener">
                      {data.landing_url}
                    </a>
                  </dd>
                </>
              )}
            </dl>
            <section className={css.section}>
              <h2>{t('source.itsSeries')}</h2>
              <SeriesTable list={series} />
            </section>
          </>
        )}
      </Answer>
    </>
  );
}
