// A series over a chosen range: the curve, what it says in words, where it is from, and the same
// values as a file.
import { lazy, Suspense, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  useForecast,
  useQuantities,
  useSeriesData,
  useThresholds,
  type ForecastRun,
  type Series,
  type SeriesData,
  type SeriesRule,
} from '../api/queries';
import { API } from '../auth';
import { formatInstant, formatNumber, formatShown, formatUnit, formatValue, shownUnit, shownValue, shownValues } from '../format';
import { Attribution } from './Attribution';
import { Download } from './Download';
import { withoutImpossible } from './possible';
import { apart, sampled, told } from './remarks';
import { toneOf } from '../colours';
import css from './SeriesChart.module.css';
import { Answer, Loading } from './states';
import type { Forecast } from './TimeChart';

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

/** With a choice of its range; asks for the values, the thresholds and the forecast apart, so that
 * another range asks only for the values. */
export function SeriesChart({ series, label }: { series: Series; label: string }) {
  const { t, i18n } = useTranslation();
  const [range, setRange] = useState<Range>(sampled(series) ? 'all' : (series.period_s ?? 0) >= 86400 ? '1y' : '7d');
  const days = RANGES[range];
  const { start, end } = span(series, days);
  const data = useSeriesData(series.series_id, start, end);
  const thresholds = useThresholds(series.series_id, i18n.language);
  const near = days > 0 && days <= FORECAST_DAYS;
  const model = useForecast(series.series_id, near).data;
  return (
    <div className={css.chart}>
      <div className={css.ranges} role="group" aria-label={t('chart.range')}>
        {(Object.keys(RANGES) as Range[]).map((key) => (
          <button key={key} type="button" aria-pressed={range === key} onClick={() => setRange(key)}>
            {t(`chart.ranges.${key}`)}
          </button>
        ))}
      </div>
      <Answer query={data} isEmpty={hasNoValue}>
        {(stored) => (
          <Curve
            series={series}
            label={label}
            stored={stored}
            start={start}
            end={end}
            rules={thresholds.data?.items ?? []}
            run={near ? model?.forecast : undefined}
          />
        )}
      </Answer>
    </div>
  );
}

export const hasNoValue = (answer: SeriesData) => answer.value.every((v) => v == null);

/** A forecast of daily means over readings of the hour: each mean, labelled by the end of its day, lies in the
 * middle of the day. Of a series that is daily itself the labels are its own. */
export function placed(ts: string, step: string, period_s: number | null | undefined): string {
  const days = Number(/^(\d+) days?/.exec(step)?.[1] ?? 0);
  if (days < 1 || (period_s ?? 0) >= 86400) return ts;
  return new Date(Date.parse(ts) - (days * 86400_000) / 2).toISOString();
}

/** What is drawn of a forecast: measured values as long as there are any, the forecast only after the last of them, so
 * that the two never lie over each other. The line goes on from that last value, unless the forecast is one for
 * another point (`joined` false). Undefined when nothing of it is still ahead. */
export function ahead(
  run: ForecastRun,
  last: { ts: string; v: number },
  period_s: number | null | undefined,
  joined = true,
): Forecast | undefined {
  const next = run.values
    .map((v) => ({ ...v, ts: placed(v.ts, run.step, period_s) }))
    .filter((v) => Date.parse(v.ts) > Date.parse(last.ts));
  if (next.length === 0) return undefined;
  // nor over a gap of days
  const on = joined && Date.parse(next[0]!.ts) - Date.parse(last.ts) < 3 * 86400_000;
  const start = on ? [last.v] : [];
  return {
    issued: run.issue_time,
    from: last.ts,
    ts: [...(on ? [last.ts] : []), ...next.map((v) => v.ts)],
    value: [...start, ...next.map((v) => v.p50 ?? null)],
    min: [...start, ...next.map((v) => v.p10 ?? null)],
    max: [...start, ...next.map((v) => v.p90 ?? null)],
  };
}

/** A forecast in the unit in which it is shown. */
const runShown = (run: ForecastRun, unit: string | null | undefined): ForecastRun => {
  if (shownUnit(unit) === unit) return run;
  const say = <T extends number | null | undefined>(v: T) => (v == null ? v : shownValue(v, unit)) as T;
  return { ...run, values: run.values.map((v) => ({ ...v, p10: say(v.p10), p50: say(v.p50), p90: say(v.p90) })) };
};

/** The highest middle value of a forecast after the last measured one. */
function highestAhead(forecast: { ts: string[]; value: (number | null)[] } | undefined, last: string | null | undefined) {
  let top: { v: number; ts: string } | undefined;
  forecast?.value.forEach((v, i) => {
    const ts = forecast.ts[i]!;
    if (v != null && (!last || Date.parse(ts) > Date.parse(last)) && (!top || v > top.v)) top = { v, ts };
  });
  return top;
}

/** The curve with its lines and its forecast, what it says in words, and the file. */
export function Curve({ series, label, stored, start, end, rules, run, weatherKm, inDashboard }: {
  series: Series;
  label: string;
  stored: SeriesData;
  start: string;
  end: string;
  rules: SeriesRule[];
  run?: ForecastRun | null;
  /** The forecast is ECMWF's, for a grid point this far away. */
  weatherKm?: number | null;
  /** Without the file to download: that is on the page of the series. */
  inDashboard?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  const quantity = quantities.data?.get(series.quantity ?? '');
  // the possible range holds in the stored unit; from there on all is in the unit that is shown: curve, lines and forecast
  const { curve: answer, left } = useMemo(() => {
    const { curve, left } = withoutImpossible(stored, series.unit, quantity);
    const shown = (row: (number | null)[] | null | undefined) => shownValues(row, series.unit);
    return { curve: shownUnit(series.unit) === series.unit ? curve : { ...curve, value: shownValues(curve.value, series.unit), min: shown(curve.min), max: shown(curve.max) }, left };
  }, [stored, series.unit, quantity]);
  const own = shownUnit(series.unit);
  const { measured, limits } = useMemo(() => apart(answer), [answer]);
  const thresholds = sameValueOnce(rules.map((r) => ({ ...r, value: shownValue(r.value, series.unit) })));
  const lines = thresholds.map((x) => ({
    value: x.value,
    level: x.level,
    label: `${x.label} ${formatShown(x.value, own, lang, 3)}`,
  }));
  const { last_ts, period_s } = series;
  const joined = weatherKm == null;
  const forecast = useMemo(() => {
    // a series that went silent long ago has a forecast that lies apart from its data
    if (!run || !last_ts || Date.parse(run.issue_time) - Date.parse(last_ts) >= 3 * 86400_000) return undefined;
    const i = answer.value.findLastIndex((v) => v != null);
    return i < 0 ? undefined : ahead(runShown(run, series.unit), { ts: answer.ts[i]!, v: answer.value[i]! }, period_s, joined);
  }, [run, last_ts, period_s, answer, joined, series.unit]);

  if (quantities.isPending) return <Loading />; // else an impossible value would show for a moment
  const leftOut = left > 0 && (
    <p className={css.leftOut} role="note">
      {t(`chart.leftOut.${answer.resolution}`, { count: left, n: formatNumber(left, lang) })}
    </p>
  );
  const present = answer.value
    .map((v, i) => ({ v, ts: answer.ts[i]!, remark: limits?.word[i] }))
    .filter((point): point is { v: number; ts: string; remark: string | undefined } => point.v != null);
  const lows = (answer.min ?? measured).filter((v): v is number => v != null);
  const highs = (answer.max ?? measured).filter((v): v is number => v != null);
  const last = present.at(-1);
  const number = (v: number) => formatValue(v, own, lang, 3);
  const peak = inDashboard ? highestAhead(forecast, last_ts) : undefined;
  const csv = `${API}/series/${series.series_id}/data?${new URLSearchParams({ format: 'csv', start, end, resolution: answer.resolution })}`;
  const download = (
    <>
      {!inDashboard && (
        <p className={css.download}>
          <Download href={csv} sources={[series.source]}>
            {t('chart.csv', { count: answer.ts.length })}
          </Download>
          {own !== series.unit && <> {t('chart.csvWind')}</>}
        </p>
      )}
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
        <div style={toneOf(series.quantity)}>
          <TimeChart
            ts={answer.ts}
            value={measured}
            limits={limits}
            min={answer.min}
            max={answer.max}
            unit={formatUnit(own)}
            localDay={series.time_label === 'local_day'}
            periodS={series.period_s}
            lang={lang}
            label={label}
            lines={lines}
            forecast={forecast}
          />
        </div>
      </Suspense>
      {leftOut}
      {peak && weatherKm == null && (
        <p className={css.peak}>
          {t('chart.peak', {
            value: number(Number(peak.v.toPrecision(3))), // a forecast is not known to more
            time: formatInstant(peak.ts, lang, series.time_label),
          })}
        </p>
      )}
      {forecast && (
        <p className={css.forecastKey} style={toneOf(series.quantity)}>
          <span aria-hidden="true" />
          {t(weatherKm == null ? 'chart.forecast' : 'chart.weather', {
            issued: formatInstant(forecast.issued, lang),
            to: formatInstant(forecast.ts.at(-1)!, lang, series.time_label),
            km: formatNumber(weatherKm ?? 0, lang, 0),
          })}
        </p>
      )}
      {limits && (
        <ul className={css.lines} style={toneOf(series.quantity)} aria-label={t('chart.limits')}>
          {Object.entries(limits.count).map(([word, n]) => (
            <li key={word}>
              <svg className={css.limitKey} viewBox="0 0 12 12" aria-hidden="true">
                <path d={word === 'above_range' ? 'M1.5 10h9L6 2z' : 'M1.5 2h9L6 10z'} />
              </svg>
              {t([`chart.limit.${word}`, 'chart.limit.not_exact'], { n: formatNumber(n, lang, 0) })}
            </li>
          ))}
        </ul>
      )}
      {lines.length > 0 && (
        <ul className={css.lines} aria-label={t('chart.thresholds')}>
          {thresholds.map((x) => (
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
        {t(!limits ? 'chart.summary' : lows.length ? 'chart.summaryMeasured' : 'chart.summaryNone', {
          from: formatInstant(answer.ts[0]!, lang, series.time_label),
          to: formatInstant(last.ts, lang, series.time_label),
          min: lows.length ? number(Math.min(...lows)) : '',
          max: highs.length ? number(Math.max(...highs)) : '',
          last: told(t, number(last.v), last.remark),
        })}
        {answer.resolution !== 'raw' && ` ${t(`chart.resolution.${answer.resolution}`)}`}
      </p>
      {download}
    </>
  );
}
