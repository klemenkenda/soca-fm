// About the forecast of a series (its curve is in the series' chart): which model and run, and how
// that model has done on this series, on history (a back-test) and on the forecasts it issued.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useForecast, type Series } from '../api/queries';
import { formatDay, formatInstant, formatUnit } from '../format';
import { rough } from './forecasts/ErrorPlots';
import { HorizonPlot, known } from './forecasts/HorizonPlot';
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
  const run = data.forecast;
  const tried = data.evaluation
    .map((part) => ({
      ...part,
      points: part.leads
        .filter((l) => l.rmse != null && known(l.lead_bucket))
        .map((l) => ({ lead: l.lead_bucket, value: l.rmse! })),
    }))
    .filter((part) => part.points.length > 0);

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
      {tried.length > 0 && (
        <div className={css.evaluation}>
          <h3>{t('forecast.howGood')}</h3>
          <HorizonPlot
            measure={`RMSE, ${unit}`}
            format={(v) => rough(v, lang)}
            lines={tried.map((part) => ({
              key: part.origin,
              name: t(`forecast.origin.${part.origin}`),
              strong: part.origin === 'backtest',
              colour: part.origin === 'backtest' ? 'var(--accent)' : 'var(--cat-2)',
              points: part.points,
            }))}
          />
          {tried.map((part) => (
            <p key={part.origin} className={css.summary}>
              {t(`forecast.period_${part.origin}`, {
                from: formatDay(part.first, lang),
                to: formatDay(part.last, lang),
              })}
            </p>
          ))}
        </div>
      )}
      {data.model && (
        <p className={css.summary}>
          <Link to={`/forecasts/models/${encodeURIComponent(data.model)}`}>{t('forecast.aboutModel', { model })}</Link>
        </p>
      )}
    </section>
  );
}
