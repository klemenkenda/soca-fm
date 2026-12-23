// The day in two pictures below each other: the power, and the price. One line of time goes through both; it is moved
// by mouse, finger and keys.
import { useMemo, useRef, type KeyboardEvent, type PointerEvent } from 'react';

import { line, useWidth } from '../buoy/parts';
import { useWords } from '../radiation/words';
import { steps, type Day, type Values } from './data';
import css from './sun.module.css';

const [LEFT, RIGHT, TOP, HIGH, PRICE, FOOT] = [50, 10, 26, 214, 262, 372];

export function Course({ day, time, onTime, marks, say }: { day: Day; time: number; onTime: (v: number) => void; marks: { at: number; text: string }[]; say: string }) {
  const { t, num } = useWords();
  const { ref, width } = useWidth();
  const held = useRef(false);
  const n = day.load.length;
  const inner = Math.max(1, width - LEFT - RIGHT);
  const x = (i: number) => LEFT + ((i + 0.5) / n) * inner;
  const still = useMemo(() => {
    const own = [
      { key: 'load', values: day.load },
      { key: 'hydro', values: day.kinds.hydro ?? [] },
      { key: 'imports', values: day.imports },
    ] as { key: string; values: Values }[];
    const solar: Values = day.kinds.solar ?? [];
    const all = [...own.flatMap((l) => l.values), ...solar].filter((v): v is number => v !== null);
    const [low, high] = [Math.min(0, ...all) * 1.05, Math.max(500, ...all) * 1.05];
    const y = (v: number) => TOP + ((high - v) / (high - low)) * (HIGH - TOP);
    const known = day.price.filter((v): v is number => v !== null);
    const [least, most] = [Math.min(0, ...known) * 1.05, Math.max(50, ...known) * 1.05];
    const z = (v: number) => PRICE + ((most - v) / (most - least)) * (FOOT - PRICE);
    const path = (values: Values) => line(values.map((v, i) => (v === null ? null : [x(i), y(v)])));
    const light = solar.map((v, i) => [x(i), y(Math.max(0, v ?? 0))] as const);
    return (
      <>
        <text x={LEFT} y={12} className={css.panel}>
          {t('sunPrice.powerTitle')}
        </text>
        {steps(low, high).map((v) => (
          <g key={v}>
            <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} data-zero={v === 0 || undefined} />
            <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
              {num(v)}
            </text>
          </g>
        ))}
        {light.length > 1 && <path d={`M${x(0)} ${y(0)}L${light.map((p) => p.map((c) => c.toFixed(1)).join(' ')).join('L')}L${x(n - 1)} ${y(0)}Z`} className={css.light} />}
        {own.map((l) => (
          <path key={l.key} d={path(l.values)} className={css.line} data-kind={l.key} />
        ))}
        <path d={path(solar)} className={css.line} data-kind="solar" />
        {known.length > 0 && (
          <>
            <text x={LEFT} y={PRICE - 14} className={css.panel}>
              {t('sunPrice.priceTitle')}
            </text>
            {steps(least, most, 4).map((v) => (
              <g key={v}>
                <path d={`M${LEFT} ${z(v)}H${width - RIGHT}`} className={css.rule} data-zero={v === 0 || undefined} />
                <text x={LEFT - 6} y={z(v) + 4} textAnchor="end">
                  {num(v)}
                </text>
              </g>
            ))}
            {day.price.map((v, i) => v !== null && <rect key={i} x={x(i) - inner / n / 2 + 1} width={Math.max(1, inner / n - 2)} y={z(Math.max(0, v))} height={Math.max(1, Math.abs(z(v) - z(0)))} className={css.bar} data-below={v < 0 || undefined} />)}
          </>
        )}
        {marks
          .filter((_, i) => i % Math.max(1, Math.ceil(52 / (inner / Math.max(1, marks.length)))) === 0)
          .map((m) => (
            <text key={m.at} x={LEFT + (m.at / n) * inner} y={FOOT + 18} textAnchor={m.at < 1 ? 'start' : m.at > n - 1 ? 'end' : 'middle'}>
              {m.text}
            </text>
          ))}
      </>
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- x follows from what is listed
  }, [day, width, n, marks, t, num]);
  const point = (e: PointerEvent<SVGSVGElement>) => onTime(((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / inner) * n - 0.5);
  const keys = (e: KeyboardEvent) => {
    const now = Math.round(time);
    const to = { ArrowLeft: now - 1, ArrowDown: now - 1, ArrowRight: now + 1, ArrowUp: now + 1, PageDown: now - 6, PageUp: now + 6, Home: 0, End: n - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onTime(to);
  };
  return (
    <div ref={ref} className={css.course}>
      {width > 0 && (
        <svg
          width={width}
          height={FOOT + 26}
          role="slider"
          tabIndex={0}
          aria-label={t('sunPrice.time')}
          aria-valuemin={0}
          aria-valuemax={n - 1}
          aria-valuenow={Math.round(time)}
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
          <g className={css.now} transform={`translate(${x(time).toFixed(1)} 0)`}>
            <path d={`M0 ${TOP - 4}V${FOOT}`} />
            <circle cy={TOP - 6} r="6" />
          </g>
        </svg>
      )}
    </div>
  );
}
