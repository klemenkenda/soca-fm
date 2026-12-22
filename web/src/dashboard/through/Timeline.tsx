// One slider from the first year over today into the days to come. The past is to one scale; the days to come, which would be
// thinner than a point, have a stretch of their own with its own marks.
import { useCallback, useMemo, useRef, type KeyboardEvent, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useWidth } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { gaps, yearsOn, type Days } from './days';

const HEIGHT = 92;
const TOP = 16;
const BASE = 68;

interface Props {
  days: Days;
  index: number;
  onChoose: (i: number) => void;
  /** The day in words, for the reader of a screen. */
  say: (i: number) => string;
  label: string;
  /** The value at the upper edge. */
  highest: number;
  /** What stands in the place of the days to come when there is no forecast; without it there is no such place. */
  none?: string;
  /** The words for a time without values, and for the last day with one. */
  gap: (from: number, to: number) => string;
  now?: string;
}

export function Timeline({ days, index, onChoose, say, label, highest, none, gap, now }: Props) {
  const { t } = useTranslation();
  const { ref, width } = useWidth();
  const held = useRef(false);
  const ahead = days.end - days.today;
  const coming = ahead > 0 || none ? (width < 600 ? 56 : 110) : 22;
  const past = Math.max(1, width - coming);
  const x = (i: number) => (i <= days.today ? (i / days.today) * past : past + ((i - days.today) / Math.max(1, ahead)) * (coming - 8));
  const y = useCallback((v: number) => BASE - (Math.min(highest, v) / highest) * (BASE - TOP), [highest]);

  // for every point across: the lowest and the highest level of its days
  const shape = useMemo(() => {
    const n = Math.floor(past);
    const v = days.values;
    let [highs, lows] = ['', ''];
    for (let p = 0; p < n; p++) {
      const part = v.slice(Math.floor((p / n) * v.length), Math.max(1, Math.floor(((p + 1) / n) * v.length))).filter((l) => l != null);
      if (part.length === 0) continue;
      highs += `M${p + 0.5} ${BASE}V${y(Math.max(...part)).toFixed(1)}`;
      lows += `M${p + 0.5} ${BASE}V${y(Math.min(...part)).toFixed(1)}`;
    }
    return { highs, lows };
  }, [days, past, y]);
  const holes = useMemo(() => gaps(days), [days]);
  const fan = Array.from({ length: ahead }, (_, k) => days.today + 1 + k);
  const last = days.value(days.today) ?? 0;

  const point = (e: PointerEvent<SVGSVGElement>) => {
    const at = e.clientX - e.currentTarget.getBoundingClientRect().left;
    const i = at <= past ? (at / past) * days.today : days.today + ((at - past) / (coming - 8)) * ahead;
    onChoose(Math.min(days.end, Math.max(0, Math.round(i))));
  };
  const keys = (e: KeyboardEvent) => {
    const to = {
      ArrowLeft: index - 1, ArrowDown: index - 1, ArrowRight: index + 1, ArrowUp: index + 1,
      PageDown: yearsOn(days, index, -1), PageUp: yearsOn(days, index, 1), Home: 0, End: days.end,
    }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onChoose(Math.min(days.end, Math.max(0, to)));
  };
  const years = [];
  for (let year = 1960; year <= days.date(days.today).getUTCFullYear() - 3; year += width < 600 ? 20 : 10) years.push(year);
  const at = x(index);
  return (
    <div ref={ref} className={css.timeline}>
      {width > 0 && (
        <svg
          width={width}
          height={HEIGHT}
          viewBox={`0 0 ${width} ${HEIGHT}`}
          role="slider"
          tabIndex={0}
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={days.end}
          aria-valuenow={index}
          aria-valuetext={say(index)}
          onKeyDown={keys}
          onPointerDown={(e) => {
            held.current = true;
            e.currentTarget.setPointerCapture?.(e.pointerId);
            point(e);
          }}
          onPointerMove={(e) => held.current && point(e)}
          onPointerUp={() => (held.current = false)}
          onPointerCancel={() => (held.current = false)}
        >
          <defs>
            <pattern id="lake-hole" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="2" height="6" fill="var(--line-strong)" />
            </pattern>
          </defs>
          <rect x="0" y={TOP} width={past} height={BASE - TOP} className={css.track} />
          <path d={shape.highs} className={css.highs} />
          <path d={shape.lows} className={css.lows} />
          {holes.map(([a, b]) => (
            <rect key={a} x={x(a)} y={TOP} width={Math.max(2, x(b) - x(a))} height={BASE - TOP} fill="url(#lake-hole)">
              <title>{gap(days.date(a).getUTCFullYear(), days.date(b).getUTCFullYear())}</title>
            </rect>
          ))}
          {years.filter((year) => past - x(days.indexOf(Date.UTC(year, 0, 1))) > (coming < 50 ? 90 : 44)).map((year) => (
            <g key={year}>
              <path d={`M${x(days.indexOf(Date.UTC(year, 0, 1)))} ${BASE}v5`} className={css.tick} />
              <text x={x(days.indexOf(Date.UTC(year, 0, 1)))} y={BASE + 18} textAnchor="middle">
                {year}
              </text>
            </g>
          ))}
          {(ahead > 0 || none) && <rect x={past} y={TOP} width={coming} height={BASE - TOP} className={css.coming} />}
          {fan.length > 0 ? (
            <>
              <path
                className={css.fan}
                d={`M${past} ${y(last)}${fan.map((i) => `L${x(i)} ${y(days.between(i)![1])}`).join('')}${[...fan].reverse().map((i) => `L${x(i)} ${y(days.between(i)![0])}`).join('')}Z`}
              />
              <path className={css.middle} d={`M${past} ${y(last)}${fan.map((i) => `L${x(i)} ${y(days.value(i)!)}`).join('')}`} />
            </>
          ) : (
            <text x={past + coming / 2} y={(TOP + BASE) / 2 + 4} textAnchor="middle" className={css.none}>
              {none}
            </text>
          )}
          <path d={`M${past} ${TOP - 4}V${BASE + 6}`} className={css.now} />
          <text x={coming < 50 ? width : past} y={BASE + 18} textAnchor={coming < 50 ? 'end' : 'middle'} className={css.nowText}>
            {now ?? t('lake.preset.today')}
          </text>
          {fan.length > 0 && width >= 600 && (
            <text x={width - 2} y={BASE + 18} textAnchor="end">
              {t('lake.daysOn', { n: ahead })}
            </text>
          )}
          <g className={css.handle} transform={`translate(${at} 0)`}>
            <path d={`M0 ${TOP - 6}V${BASE + 2}`} />
            <circle cy={TOP - 6} r="7" />
          </g>
        </svg>
      )}
    </div>
  );
}
