// Events by hour over the last days: a row for each kind of event in its own colour, a column for each hour,
// the paler the fewer began in it; earthquakes are coloured by the strongest of the hour. Days are marked below; a hover tells the hour and the count.
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { EventSummary } from '../../api/queries';
import { formatNumber, locale } from '../../format';
import { eventColour, quakeColour, shade } from '../../colours';
import { useNothing } from '../events/Access';
import { heatClass } from './geo';
import css from './overview.module.css';

const LABEL_X = 17;
/** Room for the names: as much as the longest needs, for a name must not run under the bars. */
function labelWidth(names: string[]): number {
  const pen = document.createElement('canvas').getContext?.('2d');
  if (pen) pen.font = `12.5px ${getComputedStyle(document.body).fontFamily}`;
  const longest = Math.max(0, ...names.map((n) => pen?.measureText(n).width ?? n.length * 7));
  return Math.max(120, Math.ceil(LABEL_X + 1.07 * longest + 14));
}
const ROW_H = 22;
const GAP = 2;
const AXIS = 26;

function useFontsReady(): void {
  const [, setReady] = useState(false);
  useEffect(() => {
    let here = true;
    void document.fonts?.ready.then(() => here && setReady(true));
    return () => {
      here = false;
    };
  }, []);
}

interface Props {
  summary: Pick<EventSummary, 'start' | 'end' | 'by_hour'>;
  /** the kind of event a type is counted under */
  groupOf: (type: string) => string;
  nameOf: (group: string) => string;
  width: number;
  /** What the drawing is, for who does not see it. */
  label?: string;
}

export function Activity({ summary, groupOf, nameOf, width, label }: Props) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const nothing = useNothing();
  const [hot, setHot] = useState<{ row: number; col: number } | null>(null);
  const start = new Date(summary.start).getTime();
  const hours = Math.round((new Date(summary.end).getTime() - start) / 3_600_000);

  const rows = useMemo(() => {
    const by = new Map<string, number[]>();
    const strongest = new Map<number, number>();
    for (const r of summary.by_hour) {
      const g = groupOf(r.type);
      const row = by.get(g) ?? new Array<number>(hours).fill(0);
      const col = Math.round((new Date(r.hour).getTime() - start) / 3_600_000);
      if (col >= 0 && col < hours) row[col]! += r.n;
      if (r.magnitude != null) strongest.set(col, Math.max(strongest.get(col) ?? -9, r.magnitude));
      by.set(g, row);
    }
    return [...by.entries()]
      .map(([group, counts]) => ({
        group,
        counts,
        total: counts.reduce((a, b) => a + b, 0),
        magnitudes: group === 'earthquake' ? strongest : undefined,
      }))
      .sort((a, b) => b.total - a.total);
  }, [summary, groupOf, hours, start]);

  useFontsReady(); // drawn, and so measured, again when the page's own font is there
  const beside = labelWidth(rows.map((r) => nameOf(r.group)));
  // on a narrow screen a name stands over its bars, which then have the whole width
  const over = width - beside - 64 < 240;
  const left = over ? 0 : beside;
  const above = over ? 20 : 0;
  const rowH = above + ROW_H + (over ? 8 : GAP);
  const plotW = over ? width : width - left - 64;
  const cw = plotW / hours;
  const every = Math.max(1, Math.ceil(56 / (24 * cw))); // on a narrow screen not every day has room for its name
  const height = rows.length * rowH + AXIS;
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

  if (rows.length === 0) return <p className={css.quiet}>{nothing('important', t('overview.noEvents'))}</p>;
  const cell = hot ? rows[hot.row] : undefined;

  return (
    <div className={css.activity}>
      <div className={css.scroll}>
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={label ?? t('overview.activity')}
          onMouseLeave={() => setHot(null)}
        >
          {days.map((col, i) => (
            <g key={col}>
              <line
                className={css.dayLine}
                x1={left + col * cw}
                x2={left + col * cw}
                y1={over ? height - AXIS - 4 : 0} // else it would strike through the names
                y2={height - AXIS + 6}
              />
              {i % every === 0 && (
                <text className={css.axis} x={left + col * cw + 4} y={height - 8}>
                  {dayFormat.format(start + col * 3_600_000)}
                </text>
              )}
            </g>
          ))}
          {rows.map((row, r) => (
            <g key={row.group} transform={`translate(0, ${r * rowH})`}>
              <circle className={css.rowDot} cx={5} cy={over ? 9 : ROW_H / 2} r={4.5} fill={eventColour(row.group)} />
              <text className={css.rowLabel} x={LABEL_X} y={over ? 13 : ROW_H / 2 + 4}>
                {nameOf(row.group)}
              </text>
              <text className={css.rowTotal} x={width - 4} y={over ? 13 : ROW_H / 2 + 4} textAnchor="end">
                {formatNumber(row.total, lang)}
              </text>
              <rect className={css.track} x={left} y={above} width={plotW} height={ROW_H} rx={3} />
              {row.counts.map((n, col) =>
                n > 0 ? (
                  <rect
                    key={col}
                    x={left + col * cw + 0.5}
                    y={above}
                    width={Math.max(1, cw - 1)}
                    height={ROW_H}
                    rx={1.5}
                    fill={
                      row.magnitudes ? quakeColour(row.magnitudes.get(col)) : shade(eventColour(row.group), heatClass(n))
                    }
                    data-hot={hot?.row === r && hot.col === col ? true : undefined}
                    onMouseEnter={() => setHot({ row: r, col })}
                  />
                ) : null,
              )}
            </g>
          ))}
        </svg>
      </div>
      {hot && cell && (
        <div className={css.tip} role="status" style={{ left: `clamp(130px, ${left + hot.col * cw}px, 100% - 130px)`, top: hot.row * rowH + above }}>
          <b>{nameOf(cell.group)}</b>
          <span>{hourFormat.format(start + hot.col * 3_600_000)}</span>
          <span>
            {t('overview.eventCount', { count: cell.counts[hot.col]!, n: formatNumber(cell.counts[hot.col]!, lang) })}
            {cell.magnitudes?.get(hot.col) != null &&
              `, ${t('overview.magnitude')} ${formatNumber(cell.magnitudes.get(hot.col)!, lang, 1)}`}
          </span>
        </div>
      )}
    </div>
  );
}
