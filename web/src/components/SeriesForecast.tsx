// About the forecast of a series (its curve is in the series' chart): which model and run, and how
// that model has done on this series, on history (a back-test) and on the forecasts it issued.
import { useTranslation } from 'react-i18next';

import { Link } from './Link';
import { useForecast, type Series } from '../api/queries';
import { formatDay, formatInstant, formatUnit, shownUnit, shownValue } from '../format';
import { HorizonBars, rough } from './forecasts/HorizonBars';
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
  if (!data || (!data.forecast && !data.left_out && data.evaluation.length === 0)) return null;
  const unit = formatUnit(shownUnit(series.unit));
  const model = t(`forecast.model.${data.model}`, { defaultValue: data.model ?? '' });
  const run = data.forecast;
  const out = data.left_out;
  const daily = (step: string) => step.startsWith('1 day');
  // from which day a daily forecast starts, when that is not simply the last whole day before it
  const start = run?.start && daily(run.step) ? run.start : null;
  const day = start && formatDay(start.ts, lang);
  const tried = data.evaluation
    .map((part) => ({
      ...part,
      points: part.leads
        .filter((l) => l.rmse != null)
        .map((l) => ({ lead: l.lead_bucket, value: shownValue(l.rmse!, series.unit) })),
    }))
    .filter((part) => part.points.length > 0);

  return (
    <section className={page.section} aria-label={t('forecast.title')}>
      <h2>{t('forecast.title')}</h2>
      {out && (
        <p className={css.summary}>
          {out.last_ts == null
            ? t('forecast.leftOutNothing')
            : t(out.known != null && daily(out.step) ? 'forecast.leftOutShort' : 'forecast.leftOut', {
                last: formatInstant(out.last_ts, lang, series.time_label),
                issued: formatInstant(out.issue_time, lang),
                known: out.known,
                needed: out.needed,
              })}
        </p>
      )}
      {run && run.values.length > 0 ? (
        <p className={css.summary}>
          {out && <>{t('forecast.older')} </>}
          {t('forecast.run', {
            model,
            issued: formatInstant(run.issue_time, lang),
            to: formatInstant(run.values.at(-1)!.ts, lang, series.time_label),
          })}{' '}
          {t('forecast.band')}
          {run.beside != null && run.beside.filled_hours > 0 && <> {t('forecast.filled', { n: run.beside.filled_hours, of: run.beside.hours })}</>}
          {start?.readings != null && <> {t('forecast.startPart', { day, n: start.readings })}</>}
          {start && start.readings == null && start.behind > 0 && <> {t('forecast.startOld', { day })}</>}
        </p>
      ) : (
        !out && <p className={css.summary}>{t('forecast.none', { model })}</p>
      )}
      {tried.length > 0 && (
        <div className={css.evaluation}>
          <h3>{t('forecast.howGood')}</h3>
          <HorizonBars
            title={t('forecasts.rmseTitle')}
            axis={`RMSE, ${unit}`}
            format={(v) => rough(v, lang)}
            sets={tried.map((part) => ({
              key: part.origin,
              name: t(`forecast.origin.${part.origin}`),
              colour: part.origin === 'backtest' ? '#0072b2' : '#e69f00',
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
