// Events by hour over the last days: a row for each kind of event, a column for each hour, the
// colour for how many began in it. Days are marked below; a hover tells the hour and the count.
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { EventSummary } from '../../api/queries';
import { formatNumber, locale } from '../../format';
import { HEAT, heatClass } from './geo';
import css from './overview.module.css';

const LABEL_W = 170;
const ROW_H = 22;
const GAP = 2;
const AXIS = 26;

interface Props {
  summary: EventSummary;
  /** the kind of event a type is counted under */
  groupOf: (type: string) => string;
  nameOf: (group: string) => string;
  width: number;
}

export function Activity({ summary, groupOf, nameOf, width }: Props) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [hot, setHot] = useState<{ row: number; col: number } | null>(null);
  const start = new Date(summary.start).getTime();
  const hours = Math.round((new Date(summary.end).getTime() - start) / 3_600_000);

  const rows = useMemo(() => {
    const by = new Map<string, number[]>();
    for (const r of summary.by_hour) {
      const g = groupOf(r.type);
      const row = by.get(g) ?? new Array<number>(hours).fill(0);
      const col = Math.round((new Date(r.hour).getTime() - start) / 3_600_000);
      if (col >= 0 && col < hours) row[col]! += r.n;
      by.set(g, row);
    }
    return [...by.entries()]
      .map(([group, counts]) => ({ group, counts, total: counts.reduce((a, b) => a + b, 0) }))
      .sort((a, b) => b.total - a.total);
  }, [summary, groupOf, hours, start]);

  const plotW = Math.max(200, width - LABEL_W - 64);
  const cw = plotW / hours;
  const height = rows.length * (ROW_H + GAP) + AXIS;
  const dayFormat = new Intl.DateTimeFormat(locale(lang), {
    weekday: 'short',
    day: 'numeric',
    timeZone: 'Europe/Ljubljana',
  });
  const hourFormat = new Intl.DateTimeFormat(locale(lang), {
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Europe/Ljubljana',
  });
  // local midnights within the span
  const days: number[] = [];
  for (let col = 0; col < hours; col++) {
    const local = new Date(start + col * 3_600_000).toLocaleString('en-GB', {
      hour: '2-digit',
      hour12: false,
      timeZone: 'Europe/Ljubljana',
    });
    if (local === '00') days.push(col);
  }

  if (rows.length === 0) return <p className={css.quiet}>{t('overview.noEvents')}</p>;
  const cell = hot ? rows[hot.row] : undefined;

  return (
    <div className={css.activity}>
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={t('overview.activity')}
        onMouseLeave={() => setHot(null)}
      >
        {days.map((col) => (
          <g key={col}>
            <line
              className={css.dayLine}
              x1={LABEL_W + col * cw}
              x2={LABEL_W + col * cw}
              y1={0}
              y2={height - AXIS + 6}
            />
            <text className={css.axis} x={LABEL_W + col * cw + 4} y={height - 8}>
              {dayFormat.format(start + col * 3_600_000)}
            </text>
          </g>
        ))}
        {rows.map((row, r) => (
          <g key={row.group} transform={`translate(0, ${r * (ROW_H + GAP)})`}>
            <text className={css.rowLabel} x={0} y={ROW_H / 2 + 4}>
              {nameOf(row.group)}
            </text>
            <text className={css.rowTotal} x={width - 4} y={ROW_H / 2 + 4} textAnchor="end">
              {formatNumber(row.total, lang)}
            </text>
            <rect className={css.track} x={LABEL_W} y={0} width={plotW} height={ROW_H} rx={3} />
            {row.counts.map((n, col) =>
              n > 0 ? (
                <rect
                  key={col}
                  x={LABEL_W + col * cw + 0.5}
                  y={0}
                  width={Math.max(1, cw - 1)}
                  height={ROW_H}
                  rx={1.5}
                  fill={HEAT[heatClass(n)]}
                  data-hot={hot?.row === r && hot.col === col ? true : undefined}
                  onMouseEnter={() => setHot({ row: r, col })}
                />
              ) : null,
            )}
          </g>
        ))}
      </svg>
      {hot && cell && (
        <div className={css.tip} role="status" style={{ left: LABEL_W + hot.col * cw, top: hot.row * (ROW_H + GAP) }}>
          <b>{nameOf(cell.group)}</b>
          <span>{hourFormat.format(start + hot.col * 3_600_000)}</span>
          <span>
            {t('overview.eventCount', { count: cell.counts[hot.col]!, n: formatNumber(cell.counts[hot.col]!, lang) })}
          </span>
        </div>
      )}
    </div>
  );
}
