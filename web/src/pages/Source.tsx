// One source: whose it is, under what licence, and its series.
import { type CSSProperties, Suspense, lazy } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { Link } from '../components/Link';
import { TabName } from '../components/TabName';
import { downloadUrl, useCatalogue, useMe, useQuantities, useSeriesList, useSource } from '../api/queries';
import { hasRole } from '../auth';
import { Coverage } from '../components/catalogue/Coverage';
import { colourOf, familyOf } from '../components/catalogue/fields';
import flow from '../components/catalogue/catalogue.module.css';
import { Download } from '../components/Download';
import { Originals } from '../components/Originals';
import { SeriesTable } from '../components/SeriesTable';
import { Answer } from '../components/states';
import { creditOf, licenceOf, SourceNote, unnamedLicence } from '../components/Attribution';
import { withoutSeries } from '../components/catalogue/noSeries';
import { formatCount, formatDay, formatNumber, plainCode } from '../format';
import css from './page.module.css';

// for operators only: its code and words are fetched when one of them looks
const MissingHere = lazy(() => import('../components/ops/MissingHere'));

const web = (url: string | null | undefined) => (url && /^https?:\/\//i.test(url) ? url : undefined);

export function Source() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { name = '' } = useParams();
  const source = useSource(name, lang);
  const series = useSeriesList({ source: name });
  const catalogue = useCatalogue({ source: name });
  const quantities = useQuantities(lang);
  const me = useMe();

  return (
    <>
      <p className={css.crumbs}>
        <Link to="/catalogue">{t('catalogue.title')}</Link>
      </p>
      <Answer query={source}>
        {(data) => (
          <>
            <TabName name={data.title} />
            <h1>{data.title}</h1>
            <dl className={css.facts}>
              <dt>{t('source.publisher')}</dt>
              <dd>{data.publisher ?? t('state.noData')}</dd>
              <dt>{t('source.domain')}</dt>
              <dd>
                <span
                  className={flow.dot}
                  style={{ '--c': colourOf(familyOf(data.domain)) } as CSSProperties}
                  aria-hidden="true"
                />
                {t(`domain.${data.domain}`, {
                  defaultValue: plainCode(data.domain),
                })}
              </dd>
              <dt>{t('source.licence')}</dt>
              <dd>
                {data.licence && !unnamedLicence(data.licence) ? data.licence : licenceOf(t, data.licence)}
                {web(data.licence_url) && (
                  <>
                    {' '}
                    <a href={web(data.licence_url)} target="_blank" rel="noreferrer noopener">
                      {t('source.licenceText')}
                    </a>
                  </>
                )}
                {/* what our record says beyond that, in English */}
                {data.licence && unnamedLicence(data.licence) && !/^not stated( by the publisher)?\.?$/i.test(data.licence) && (
                  <span className={css.sub} lang="en">
                    {data.licence}
                  </span>
                )}
              </dd>
              {data.attribution && (
                <>
                  <dt>{t('source.attribution')}</dt>
                  <dd>{creditOf(data)}</dd>
                </>
              )}
              <dt>{t('source.access')}</dt>
              <dd>{t(`access.${data.access_class}`)}</dd>
              {!withoutSeries(data) && (
                <>
                  <dt>{t('source.coverage')}</dt>
                  <dd>
                    {data.first_ts && data.last_ts
                      ? `${formatDay(data.first_ts, lang)} – ${formatDay(data.last_ts, lang)}`
                      : t('state.noData')}
                  </dd>
                  <dt>{t('source.series')}</dt>
                  <dd>{formatNumber(data.n_series, lang)}</dd>
                </>
              )}
              {data.n_road_sections > 0 && (
                <>
                  <dt>{t('situation.roadSections')}</dt>
                  <dd>{formatNumber(data.n_road_sections, lang)}</dd>
                </>
              )}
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
              {!!data.originals?.length && ( // an older API has no list
                <>
                  <dt>{t('source.originals')}</dt>
                  <dd>
                    <Originals files={data.originals} />
                  </dd>
                </>
              )}
            </dl>
            <SourceNote source={data.name} />
            {data.name === 'drinking_water' && (
              <p>
                <Link to="/objects?layer=water">{t('waterAreas.show')}</Link>
              </p>
            )}
            {withoutSeries(data) ? (
              <p>{t(`source.without.${withoutSeries(data)}`)}</p>
            ) : (
              <>
                <section className={css.section}>
                  <h2>{t('source.variables')}</h2>
                  <Answer query={catalogue} isEmpty={(c) => !c.variables?.length}>
                    {(c) => (
                      <div className={css.card}>
                        <Coverage
                          variables={c.variables ?? []}
                          colour={colourOf(familyOf(data.domain))}
                          more={(c.n_variables ?? 0) - (c.variables?.length ?? 0)}
                          label={(v) => {
                            if (v.quantity === '-') return v.variable === '-' ? t('catalogue.noVariable') : v.variable;
                            // two variables of one quantity are told apart by their own names, or by the publisher's codes
                            const same = (c.variables ?? []).filter((o) => o.quantity === v.quantity);
                            const called = (o: typeof v) => (lang === 'sl' ? o.name_sl : o.name);
                            const alone = same.filter((o) => called(o)?.slice(0, 29) === called(v)?.slice(0, 29)).length === 1;
                            if (same.length > 1 && v.variable !== '-') return (alone && called(v)) || v.variable;
                            return quantities.data?.get(v.quantity)?.name ?? plainCode(v.quantity);
                          }}
                        />
                      </div>
                    )}
                  </Answer>
                </section>
                {hasRole(me.data, 'operator') && (
                  <Suspense fallback={null}>
                    <MissingHere source={data.name} />
                  </Suspense>
                )}
                <div className={flow.actions}>
                  <h2>{t('source.itsSeries')}</h2>
                  {me.data?.may_download && data.n_series > 0 && (
                    <Download className={flow.download} href={downloadUrl({ source: name })} sources={[name]}>
                      {t('catalogue.download')}{' '}
                      <small>
                        {t('catalogue.downloadSize', {
                          series: formatNumber(data.n_series, lang),
                          values: formatCount(data.n_obs, lang),
                        })}
                      </small>
                    </Download>
                  )}
                </div>
                <SeriesTable list={series} />
              </>
            )}
          </>
        )}
      </Answer>
    </>
  );
}
