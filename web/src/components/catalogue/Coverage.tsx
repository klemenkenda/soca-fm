// A source's variables over time: one bar from the first value to the last on a shared axis, with
// the number of series beside it. Hovering a row says how many values it holds.
import type { CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import type { CatalogueVariable } from '../../api/queries';
import { formatCompact, formatDay, formatNumber } from '../../format';
import css from './catalogue.module.css';

const ROW = 22;
const LABEL_W = 220;
const COUNT_W = 64;
const TOP = 22;
const WIDTH = 900;
const DAY_W = 170; // room for the first day before the last one is written

export function Coverage({
  variables,
  more,
  label,
  colour = 'var(--accent)',
}: {
  variables: CatalogueVariable[];
  more: number;
  label: (v: CatalogueVariable) => string;
  colour?: string;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const rows = variables.filter((v) => v.first_ts && v.last_ts);
  if (rows.length === 0) return null;
  const lo = Math.min(...rows.map((v) => Date.parse(v.first_ts!)));
  const hi = Math.max(...rows.map((v) => Date.parse(v.last_ts!)));
  const span = Math.max(hi - lo, 86_400_000);
  const plotW = WIDTH - LABEL_W - COUNT_W;
  const at = (ms: number) => LABEL_W + ((ms - lo) / span) * plotW;
  const years = new Date(hi).getUTCFullYear() - new Date(lo).getUTCFullYear();
  const step = [1, 2, 5, 10, 20, 25, 50].find((s) => years / s <= 8) ?? 100; // at most about eight years on the axis
  const ticks: number[] = [];
  for (let y = Math.ceil((new Date(lo).getUTCFullYear() + 1) / step) * step; y <= new Date(hi).getUTCFullYear(); y += step)
    ticks.push(Date.UTC(y, 0, 1));
  const height = TOP + rows.length * ROW + 6;
  const ends = ticks.length < 2; // a span of days or months: its first and last day instead of years

  return (
    <figure style={{ margin: 0, '--c': colour } as CSSProperties}>
      <svg
        className={css.coverage}
        viewBox={`0 0 ${WIDTH} ${height}`}
        role="img"
        aria-label={t('source.coverageSummary', {
          count: rows.length,
          from: formatDay(lo, lang),
          to: formatDay(hi, lang),
        })}
      >
        {!ends &&
          ticks.map((ms) => (
            <g key={ms}>
              <line className={css.grid} x1={at(ms)} x2={at(ms)} y1={TOP - 6} y2={height} />
              <text className={css.axis} x={at(ms)} y={12} textAnchor="middle">
                {new Date(ms).getUTCFullYear()}
              </text>
            </g>
          ))}
        {ends && (
          <>
            <text className={css.axis} x={at(lo)} y={12} textAnchor="start">
              {formatDay(lo, lang)}
            </text>
            {formatDay(hi, lang) !== formatDay(lo, lang) && (
              <text className={css.axis} x={Math.max(at(hi), at(lo) + DAY_W)} y={12} textAnchor="end">
                {formatDay(hi, lang)}
              </text>
            )}
          </>
        )}
        {rows.map((v, i) => {
          const y = TOP + i * ROW;
          const x1 = at(Date.parse(v.first_ts!));
          const x2 = Math.max(at(Date.parse(v.last_ts!)), x1 + 3);
          return (
            <g key={`${v.variable}\u0000${v.quantity}`} className={css.row}>
              <title>
                {t('source.coverageRow', {
                  name: v.variable === '-' || v.variable === label(v) ? label(v) : `${label(v)} (${v.variable})`,
                  from: formatDay(v.first_ts!, lang),
                  to: formatDay(v.last_ts!, lang),
                  series: formatNumber(v.n_series, lang),
                  values: formatNumber(v.n_obs, lang),
                })}
              </title>
              <text className={css.label} x={LABEL_W - 10} y={y + 14} textAnchor="end">
                {label(v).length > 30 ? `${label(v).slice(0, 29)}…` : label(v)}
              </text>
              <rect className={css.bar} x={x1} y={y + 5} width={x2 - x1} height={ROW - 10} rx={4} />
              <text className={css.count} x={WIDTH - 4} y={y + 14} textAnchor="end">
                {formatCompact(v.n_obs, lang)}
              </text>
            </g>
          );
        })}
      </svg>
      {more > 0 && (
        <figcaption className={css.more}>
          {t('catalogue.moreNodes', {
            count: more,
            n: formatNumber(more, lang),
          })}
        </figcaption>
      )}
    </figure>
  );
}
