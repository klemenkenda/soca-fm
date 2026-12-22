// About the forecast of a series (its curve is in the series' chart): which model and run, and how
// that model has done on this series, on history (a back-test) and on the forecasts it issued.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useForecast, type Series } from '../api/queries';
import { formatDay, formatInstant, formatNumber, formatUnit } from '../format';
import { r2Text } from './r2';
import page from '../pages/page.module.css';
import css from './SeriesChart.module.css';

export function SeriesForecast({ series }: { series: Series }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const answer = useForecast(series.series_id);
  const data = answer.data;
  // the live feed of a well is not forecast, but the hourly readings of the same well are
  if (data?.beside != null)
    return (
      <section className={page.section} aria-label={t('forecast.title')}>
        <h2>{t('forecast.title')}</h2>
        <p className={css.summary}>
          {t('forecast.beside')} <Link to={`/series/${data.beside}`}>{t('forecast.besideLink')}</Link>
        </p>
      </section>
    );
  // most series are not forecast: then the page says nothing about forecasts
  if (!data || (!data.forecast && data.evaluation.length === 0)) return null;
  const unit = formatUnit(series.unit);
  const model = t(`forecast.model.${data.model}`, { defaultValue: data.model ?? '' });
  const reference = t(`forecast.model.${data.reference}`, { defaultValue: data.reference });
  const run = data.forecast;
  const percent = (v: number | null | undefined, signed = false) =>
    v == null ? '–' : `${signed && v > 0 ? '+' : ''}${formatNumber(v * 100, lang, 0)} %`;

  return (
    <section className={page.section} aria-label={t('forecast.title')}>
      <h2>{t('forecast.title')}</h2>
      {run && run.values.length > 0 ? (
        <p className={css.summary}>
          {t('forecast.run', {
            model,
            issued: formatInstant(run.issue_time, lang),
            to: formatInstant(run.values.at(-1)!.ts, lang, series.time_label),
          })}{' '}
          {t('forecast.band')}
        </p>
      ) : (
        <p className={css.summary}>{t('forecast.none', { model })}</p>
      )}
      {data.evaluation.map((part) => (
        <div key={part.origin} className={css.evaluation}>
          <h3>{t(`forecast.origin.${part.origin}`)}</h3>
          <p className={css.summary}>
            {t('forecast.period', {
              from: formatDay(part.first, lang),
              to: formatDay(part.last, lang),
              count: part.days,
            })}{' '}
            {data.model === data.reference ? t('forecast.isReference') : t('forecast.against', { reference })}
          </p>
          <table className={page.table}>
            <thead>
              <tr>
                <th>{t('forecast.lead')}</th>
                <th className={page.num}>{t('forecast.error', { unit })}</th>
                <th className={page.num}>{t('forecast.rmse', { unit })}</th>
                <th className={page.num}>{t('forecast.r2')}</th>
                {data.model !== data.reference && <th className={page.num}>{t('forecast.skill')}</th>}
                <th className={page.num}>{t('forecast.coverage')}</th>
                <th className={page.num}>{t('forecast.n')}</th>
              </tr>
            </thead>
            <tbody>
              {part.leads.map((lead) => (
                <tr key={lead.lead_bucket}>
                  <td>{t(`forecast.leads.${lead.lead_bucket}`, { defaultValue: lead.lead })}</td>
                  <td className={page.num}>{lead.mae == null ? '–' : formatNumber(lead.mae, lang, 3)}</td>
                  <td className={page.num}>{lead.rmse == null ? '–' : formatNumber(lead.rmse, lang, 3)}</td>
                  <td className={page.num}>{r2Text(lead.r2, lang, t)}</td>
                  {data.model !== data.reference && <td className={page.num}>{percent(lead.skill, true)}</td>}
                  <td className={page.num}>{percent(lead.coverage_80)}</td>
                  <td className={page.num}>{formatNumber(lead.n, lang)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {data.evaluation.length > 0 && <p className={css.summary}>{t('forecast.reading')}</p>}
      {data.model && (
        <p className={css.summary}>
          <Link to={`/forecasts/models/${encodeURIComponent(data.model)}`}>{t('forecast.aboutModel', { model })}</Link>
        </p>
      )}
    </section>
  );
}
