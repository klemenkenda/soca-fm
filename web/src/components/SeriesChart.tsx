// A series over a chosen range: the curve, what it says in words, where it is from, and the same
// values as a file.
import { lazy, Suspense, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useForecast, useQuantities, useSeriesData, useThresholds, type Series } from '../api/queries';
import { API } from '../auth';
import { formatInstant, formatNumber, formatUnit } from '../format';
import { Attribution } from './Attribution';
import { Download } from './Download';
import { withoutImpossible } from './possible';
import css from './SeriesChart.module.css';
import { Answer, Loading } from './states';

const TimeChart = lazy(() => import('./TimeChart'));

const RANGES = { '7d': 7, '30d': 30, '1y': 365, all: 0 } as const;
type Range = keyof typeof RANGES;

/** The range ends at the series' last value, not at today: an archive that ended in 2024 shows 2024. */
function span(series: Series, days: number): { start: string; end: string } {
  const last = series.last_ts ? Date.parse(series.last_ts) : Date.now();
  const end = new Date(last + 1000); // the end is not part of the answer
  const first = series.first_ts ? Date.parse(series.first_ts) : last - 365 * 86400_000;
  const start = days === 0 ? new Date(first) : new Date(Math.max(first, last - days * 86400_000));
  return { start: start.toISOString(), end: end.toISOString() };
}

const RANK: Record<string, number> = { info: 0, warning: 1, alarm: 2 };

/** One line where two thresholds say the same number (a warning and an alarm both at 90): the
 * higher level is drawn, and its label names both. */
export function sameValueOnce<T extends { value: number; level: string; label: string }>(items: T[]): T[] {
  const by = new Map<number, T>();
  for (const x of items) {
    const before = by.get(x.value);
    if (!before) by.set(x.value, x);
    else {
      const [hi, lo] = (RANK[x.level] ?? 0) > (RANK[before.level] ?? 0) ? [x, before] : [before, x];
      by.set(x.value, { ...hi, label: `${hi.label} / ${lo.label}` });
    }
  }
  return [...by.values()].sort((a, b) => a.value - b.value);
}

/** A forecast of some days would be a speck on a chart of a year. */
const FORECAST_DAYS = 31;

/** `days`: the range is chosen outside (a dashboard's period), and the chart has no choice of its own. */
export function SeriesChart({ series, label, days }: { series: Series; label: string; days?: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [range, setRange] = useState<Range>((series.period_s ?? 0) >= 86400 ? '1y' : '7d');
  const { start, end } = span(series, days ?? RANGES[range]);
  const data = useSeriesData(series.series_id, start, end);
  const quantities = useQuantities(lang);
  const quantity = quantities.data?.get(series.quantity ?? '');
  const shown = useMemo(
    () => data.data && withoutImpossible(data.data, series.unit, quantity),
    [data.data, series.unit, quantity],
  );
  const thresholds = useThresholds(series.series_id, lang);
  const lines = sameValueOnce(thresholds.data?.items ?? []).map((x) => ({
    value: x.value,
    level: x.level,
    label: `${x.label} ${formatNumber(x.value, lang, 3)}`,
  }));
  const unit = formatUnit(series.unit);
  const shownDays = days ?? RANGES[range];
  const near = shownDays > 0 && shownDays <= FORECAST_DAYS;
  const model = useForecast(series.series_id, near).data;
  const run = near ? model?.forecast : undefined;
  const last_ts = series.last_ts;
  const forecast = useMemo(
    () =>
      // a series that went silent long ago has a forecast that lies apart from its data
      run && run.values.length > 0 && last_ts && Date.parse(run.issue_time) - Date.parse(last_ts) < 3 * 86400_000
        ? {
            issued: run.issue_time,
            ts: run.values.map((v) => v.ts),
            value: run.values.map((v) => v.p50 ?? null),
            min: run.values.map((v) => v.p10 ?? null),
            max: run.values.map((v) => v.p90 ?? null),
          }
        : undefined,
    [run, last_ts],
  );

  return (
    <div className={css.chart}>
      {days === undefined && (
        <div className={css.ranges} role="group" aria-label={t('chart.range')}>
          {(Object.keys(RANGES) as Range[]).map((key) => (
            <button key={key} type="button" aria-pressed={range === key} onClick={() => setRange(key)}>
              {t(`chart.ranges.${key}`)}
            </button>
          ))}
        </div>
      )}
      <Answer query={data} isEmpty={(answer) => answer.value.every((v) => v == null)}>
        {(stored) => {
          if (quantities.isPending) return <Loading />; // else an impossible value would show for a moment
          const { curve: answer, left } = shown ?? { curve: stored, left: 0 };
          const leftOut = left > 0 && (
            <p className={css.leftOut} role="note">
              {t(`chart.leftOut.${answer.resolution}`, { count: left, n: formatNumber(left, lang) })}
            </p>
          );
          const present = answer.value
            .map((v, i) => ({ v, ts: answer.ts[i]! }))
            .filter((point): point is { v: number; ts: string } => point.v != null);
          const lows = (answer.min ?? answer.value).filter((v): v is number => v != null);
          const highs = (answer.max ?? answer.value).filter((v): v is number => v != null);
          const last = present.at(-1);
          const number = (v: number) => `${formatNumber(v, lang, 3)}${unit ? ` ${unit}` : ''}`;
          const csv = `${API}/series/${series.series_id}/data?${new URLSearchParams({ format: 'csv', start, end, resolution: answer.resolution })}`;
          const download = (
            <>
              <p className={css.download}>
                <Download href={csv} sources={[series.source]}>
                  {t('chart.csv', { count: answer.ts.length })}
                </Download>
              </p>
              <Attribution credits={answer.attribution} />
            </>
          );
          if (!last)
            return (
              <>
                {leftOut}
                {download}
              </>
            );
          return (
            <>
              <Suspense fallback={<Loading />}>
                <TimeChart
                  ts={answer.ts}
                  value={answer.value}
                  min={answer.min}
                  max={answer.max}
                  unit={unit}
                  localDay={series.time_label === 'local_day'}
                  periodS={series.period_s}
                  lang={lang}
                  label={label}
                  lines={lines}
                  forecast={forecast}
                />
              </Suspense>
              {leftOut}
              {forecast && (
                <p className={css.forecastKey}>
                  <span aria-hidden="true" />
                  {t('chart.forecast', {
                    issued: formatInstant(forecast.issued, lang),
                    to: formatInstant(forecast.ts.at(-1)!, lang, series.time_label),
                  })}
                </p>
              )}
              {lines.length > 0 && (
                <ul className={css.lines} aria-label={t('chart.thresholds')}>
                  {sameValueOnce(thresholds.data?.items ?? []).map((x) => (
                    <li key={x.rule} data-level={x.level}>
                      <span className={css.lineKey} aria-hidden="true" />
                      {t(`chart.level.${x.level}`)}: {x.label}, {number(x.value)}
                      {x.compared && ` (${x.compared})`}
                      {x.basis_url ? (
                        <>
                          {' '}
                          <a href={x.basis_url} target="_blank" rel="noreferrer noopener" title={x.basis || undefined}>
                            {t('chart.basis')}
                          </a>
                        </>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
              <p className={css.summary}>
                {t('chart.summary', {
                  from: formatInstant(answer.ts[0]!, lang, series.time_label),
                  to: formatInstant(last.ts, lang, series.time_label),
                  min: number(Math.min(...lows)),
                  max: number(Math.max(...highs)),
                  last: number(last.v),
                })}
                {answer.resolution !== 'raw' && ` ${t(`chart.resolution.${answer.resolution}`)}`}
              </p>
              {download}
            </>
          );
        }}
      </Answer>
    </div>
  );
}
