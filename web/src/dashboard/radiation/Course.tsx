// The course of the level, and of the weather under it, over one time. The time can be moved by mouse, finger and keys.
// Two scales are two pictures below each other, never one with two axes.
import { useMemo, useRef, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';

import { line, ticks, useWidth } from '../buoy/parts';
import type { Usual } from './data';
import css from './radiation.module.css';

type Pt = readonly [x: number, y: number | null];
export interface Line {
  id: string;
  points: readonly Pt[];
  kind: 'level' | 'rule' | 'faint';
}
interface Props {
  /** The length of the time, and the place in it. */
  end: number;
  time: number;
  onTime: (v: number) => void;
  /** How far one key goes. */
  step: number;
  label: string;
  say: string;
  marks: { at: number; text: string }[];
  usual?: Usual | null;
  usualText?: string;
  lines: readonly Line[];
  band?: readonly { x: number; low: number; high: number }[];
  /** Nothing is drawn of the level after this: the reader guesses first. */
  until?: number;
  guess?: { y: number; text: string } | null;
  /** At least this high. */
  top?: number;
  low?: number;
  /** The weather, in bars: from, to, how much. */
  bars?: { data: readonly { from: number; to: number; v: number }[]; most: number; kind: 'rain' | 'snow' | 'wind'; title: string };
  title: string;
  behind?: (x: (v: number) => number, height: number) => ReactNode;
}
const [LEFT, RIGHT, TOP] = [40, 10, 34];

export function Course({ end, time, onTime, step, label, say, marks, usual, usualText, lines, band, until = Infinity, guess, top = 0, low = 0, bars, title, behind }: Props) {
  const { ref, width } = useWidth();
  const held = useRef(false);
  const high = width < 600 ? 170 : 210;
  const under = bars ? 84 : 0;
  const inner = Math.max(1, width - LEFT - RIGHT);
  const x = (v: number) => LEFT + (v / end) * inner;
  const most = Math.max(top, usual?.high ?? 0, ...lines.flatMap((l) => l.points.map((p) => (p[1] ?? 0) * 1.06)), ...(band ?? []).map((b) => b.high * 1.03));
  const y = (v: number) => TOP + (1 - (v - low) / (most - low)) * (high - TOP);
  // the words stand on the side of the usual level where the curve does not end
  const last = lines.at(-1)?.points.at(-1)?.[1];
  const below = !!usual && last != null && last < usual.low;
  // on a narrow page only as many times as have room
  const some = marks.filter((_, i) => i % Math.max(1, Math.ceil(58 / (inner / Math.max(1, marks.length - 1)))) === 0);
  const still = useMemo(
    () => (
      <>
        {behind?.(x, high + under)}
        {ticks(low, most, 5).map((v) => (
          <g key={v}>
            <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
            <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
              {v}
            </text>
          </g>
        ))}
        {usual && <rect x={LEFT} width={inner} y={y(usual.high)} height={y(usual.low) - y(usual.high)} className={css.usualBand} />}
        {usual && <path d={`M${LEFT} ${y(usual.middle)}h${inner}`} className={css.usualLine} />}
        {band && band.length > 0 && (
          <path className={css.band} d={`M${band.map((b) => `${x(b.x)} ${y(b.high)}`).join('L')}L${[...band].reverse().map((b) => `${x(b.x)} ${y(b.low)}`).join('L')}Z`} />
        )}
        {lines.map((l) => (
          <path key={l.id} className={css.line} data-kind={l.kind} d={line(l.points.filter((p) => p[0] <= until).map((p) => (p[1] === null ? null : [x(p[0]), y(p[1])])))} />
        ))}
        {usual && usualText && (
          <text x={width - RIGHT - 4} y={below ? y(usual.high) - 6 : y(usual.low) + 14} textAnchor="end" className={css.halo}>
            {usualText}
          </text>
        )}
        <text x={LEFT} y={12} className={css.panel}>
          {title}
        </text>
        {bars && (
          <g>
            <text x={LEFT} y={high + 22} className={css.panel}>
              {bars.title}
            </text>
            <path d={`M${LEFT} ${high + under}H${width - RIGHT}`} className={css.rule} data-zero="" />
            {bars.data.map((b) => {
              const h = Math.min(1, b.v / bars.most) * (under - 32);
              return b.v > 0 && <rect key={b.from} x={x(b.from) + 0.5} width={Math.max(1, x(b.to) - x(b.from) - 1)} y={high + under - h} height={h} className={css.bar} data-kind={bars.kind} />;
            })}
          </g>
        )}
        {some.map((m) => (
          <g key={m.at}>
            <path d={`M${x(m.at)} ${high + under}v5`} className={css.tick} />
            <text x={x(m.at)} y={high + under + 18} textAnchor={x(m.at) > width - 24 ? 'end' : x(m.at) < LEFT + 12 ? 'start' : 'middle'}>
              {m.text}
            </text>
          </g>
        ))}
      </>
    ),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- x and y follow from what is listed
    [width, high, under, most, low, end, usual, usualText, lines, band, until, bars, title, marks, behind],
  );
  const point = (e: PointerEvent<SVGSVGElement>) => onTime(Math.min(end, Math.max(0, ((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / inner) * end)));
  const keys = (e: KeyboardEvent) => {
    const to = { ArrowLeft: time - step, ArrowDown: time - step, ArrowRight: time + step, ArrowUp: time + step, PageDown: time - 6 * step, PageUp: time + 6 * step, Home: 0, End: end }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onTime(to);
  };
  return (
    <div ref={ref} className={css.course}>
      {width > 0 && (
        <svg
          width={width}
          height={high + under + 24}
          viewBox={`0 0 ${width} ${high + under + 24}`}
          role="slider"
          tabIndex={0}
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={end}
          aria-valuenow={Math.round(time * 100) / 100}
          aria-valuetext={say}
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
          {still}
          {guess && (
            <g className={css.guessed}>
              <path d={`M${LEFT} ${y(guess.y)}H${width - RIGHT}`} />
              <text x={width - RIGHT - 4} y={y(guess.y) - 5} textAnchor="end">
                {guess.text}
              </text>
            </g>
          )}
          <g className={css.now} transform={`translate(${x(time).toFixed(1)} 0)`}>
            <path d={`M0 ${TOP - 6}V${high + under}`} />
            <circle cy={TOP - 10} r="7" />
          </g>
        </svg>
      )}
    </div>
  );
}
