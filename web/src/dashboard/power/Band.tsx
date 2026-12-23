// The day in one picture: production by kind, one on the other, and the use of electricity as a line. The time is moved
// by mouse, finger and keys.
import { useMemo, useRef, type KeyboardEvent, type PointerEvent } from 'react';

import { line, useWidth } from '../buoy/parts';
import { useWords } from '../radiation/words';
import { given, GROUPS, type Day } from './data';
import css from './power.module.css';

const [LEFT, RIGHT, TOP, HIGH] = [46, 10, 26, 220];

export function Band({ day, step, onStep, marks, say }: { day: Day; step: number; onStep: (v: number) => void; marks: { at: number; text: string }[]; say: string }) {
  const { t, num } = useWords();
  const { ref, width } = useWidth();
  const held = useRef(false);
  const steps = Math.max(1, day.use.length, ...Object.values(day.kinds).map((v) => v.length));
  const inner = Math.max(1, width - LEFT - RIGHT);
  const x = (i: number) => LEFT + (i / (steps - 1)) * inner;
  const drawn = useMemo(() => {
    const layers = GROUPS.map((k) => ({ ...k, low: [] as (number | null)[], high: [] as (number | null)[] }));
    let most = Math.max(100, ...day.use.map((v) => v ?? 0));
    for (let i = 0; i < steps; i++) {
      let sum = 0;
      const any = given(day, Object.keys(day.kinds), i) !== null;
      for (const l of layers) {
        l.low.push(any ? sum : null);
        sum += Math.max(0, given(day, l.of, i) ?? 0);
        l.high.push(any ? sum : null);
      }
      most = Math.max(most, sum);
    }
    return { layers, most: most * 1.05 };
  }, [day, steps]);
  const y = (v: number) => TOP + (1 - v / drawn.most) * (HIGH - TOP);
  const still = useMemo(() => {
    const area = (low: (number | null)[], high: (number | null)[]) => {
      let d = '';
      for (let i = 0; i < steps; i++) {
        if (high[i] == null) continue;
        let j = i;
        while (j + 1 < steps && high[j + 1] != null) j++;
        const up = Array.from({ length: j - i + 1 }, (_, k) => `${x(i + k).toFixed(1)} ${y(high[i + k]!).toFixed(1)}`);
        const down = Array.from({ length: j - i + 1 }, (_, k) => `${x(j - k).toFixed(1)} ${y(low[j - k]!).toFixed(1)}`);
        d += `M${[...up, ...down].join('L')}Z`;
        i = j;
      }
      return d;
    };
    return (
      <>
        {Array.from({ length: Math.floor(drawn.most / 500) + 1 }, (_, k) => k * 500).map((v) => (
          <g key={v}>
            <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
            <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
              {num(v)}
            </text>
          </g>
        ))}
        {drawn.layers.map((l) => (
          <path key={l.key} d={area(l.low, l.high)} fill={l.colour} className={css.layer} />
        ))}
        <path d={line(day.use.map((v, i) => (v === null ? null : [x(i), y(v)])))} className={css.useHalo} />
        <path d={line(day.use.map((v, i) => (v === null ? null : [x(i), y(v)])))} className={css.useLine} />
        <text x={LEFT} y={12} className={css.panel}>
          {t('power.bandTitle')}
        </text>
        {marks
          .filter((_, i) => i % Math.max(1, Math.ceil(52 / (inner / Math.max(1, marks.length)))) === 0)
          .map((m) => (
            <text key={m.at} x={x(m.at)} y={HIGH + 18} textAnchor={x(m.at) < LEFT + 12 ? 'start' : x(m.at) > width - 24 ? 'end' : 'middle'}>
              {m.text}
            </text>
          ))}
      </>
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- x and y follow from what is listed
  }, [drawn, width, steps, marks, day, t, num]);
  const point = (e: PointerEvent<SVGSVGElement>) => onStep(((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / inner) * (steps - 1));
  const keys = (e: KeyboardEvent) => {
    const to = { ArrowLeft: step - 1, ArrowDown: step - 1, ArrowRight: step + 1, ArrowUp: step + 1, PageDown: step - 4, PageUp: step + 4, Home: 0, End: steps - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onStep(to);
  };
  return (
    <div ref={ref} className={css.band}>
      {width > 0 && (
        <svg
          width={width}
          height={HIGH + 26}
          role="slider"
          tabIndex={0}
          aria-label={t('power.time')}
          aria-valuemin={0}
          aria-valuemax={steps - 1}
          aria-valuenow={Math.round(step)}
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
          <g className={css.now} transform={`translate(${x(step).toFixed(1)} 0)`}>
            <path d={`M0 ${TOP - 4}V${HIGH}`} />
            <circle cy={TOP - 6} r="6" />
          </g>
        </svg>
      )}
    </div>
  );
}
