// All days at a glance: a line for every year, or every winter, and a colour for every day.
import { useEffect, useRef, useState, type PointerEvent } from 'react';

import { Key, monthName, useWidth } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { slotOf, type Days } from './days';
import { useTranslation } from 'react-i18next';

const [LEFT, RIGHT, ROW] = [44, 10, 5];

interface Props {
  days: Days;
  index: number;
  choose: (i: number) => void;
  /** Names of CSS variables, and which of them a value has. */
  colours: readonly string[];
  step: (value: number) => number;
  names: string[];
  /** What is said while no day is pointed at. */
  says: string;
  say: (i: number) => string;
  label: (from: number, to: number) => string;
  /** The month a line begins with, 0 for January. A line is named by the year in which it begins. */
  begins?: number;
}

export function AllDays({ days, index, choose, colours, step, names, says, say, label, begins = 0 }: Props) {
  const { i18n } = useTranslation();
  const { ref, width } = useWidth();
  const canvas = useRef<HTMLCanvasElement>(null);
  const [over, setOver] = useState<number | null>(null);
  const shift = slotOf(new Date(Date.UTC(2024, begins, 1)));
  const place = (d: Date) => {
    const slot = slotOf(d);
    return { year: d.getUTCFullYear() - (slot < shift ? 1 : 0), at: (slot - shift + 366) % 366 };
  };
  const [firstYear, lastYear] = [place(days.date(0)).year, place(days.date(days.today)).year];
  const rows = lastYear - firstYear + 1;
  const inner = Math.max(1, width - LEFT - RIGHT);
  const height = rows * ROW;
  const draw = useRef(() => {});
  useEffect(() => {
    draw.current = () => {
      const el = canvas.current;
      const ctx = el?.getContext('2d');
      if (!el || !ctx) return;
      const style = getComputedStyle(el);
      const paints = colours.map((c) => style.getPropertyValue(c).trim());
      ctx.clearRect(0, 0, 366, rows);
      days.values.forEach((v, i) => {
        if (v == null) return;
        const d = days.date(i);
        const { year, at } = place(d);
        ctx.fillStyle = paints[step(v)]!;
        // a year without 29 February: the day before is drawn twice as wide, so that no line stands empty
        const wide = slotOf(d) === 58 && days.date(i + 1).getUTCMonth() === 2 ? 2 : 1;
        ctx.fillRect(at, year - firstYear, wide, 1);
      });
    };
  });
  useEffect(() => draw.current(), [days, width]);
  useEffect(() => {
    // the colours change with the theme
    if (typeof MutationObserver === 'undefined') return;
    const theme = new MutationObserver(() => draw.current());
    theme.observe(document.documentElement, { attributes: true });
    return () => theme.disconnect();
  }, []);
  const dayAt = (e: PointerEvent) => {
    const box = e.currentTarget.getBoundingClientRect();
    const at = Math.min(365, Math.max(0, Math.floor(((e.clientX - box.left) / box.width) * 366)));
    const row = Math.min(rows - 1, Math.max(0, Math.floor(((e.clientY - box.top) / box.height) * rows)));
    const slot = (at + shift) % 366;
    const d = new Date(Date.UTC(2024, 0, 1 + slot));
    const i = days.indexOf(Date.UTC(firstYear + row + (slot < shift ? 1 : 0), d.getUTCMonth(), d.getUTCDate()));
    return i < 0 || i > days.today ? null : i;
  };
  const here = place(days.date(Math.min(index, days.today)));
  return (
    <div ref={ref} className={css.all}>
      <p className={css.read} aria-live="polite">{over === null ? says : say(over)}</p>
      {width > 0 && (
        <div className={css.barcode} style={{ paddingLeft: LEFT, paddingRight: RIGHT }}>
          <canvas
            ref={canvas}
            width={366}
            height={rows}
            style={{ width: inner, height }}
            role="img"
            aria-label={label(firstYear, lastYear)}
            onPointerMove={(e) => setOver(dayAt(e))}
            onPointerLeave={() => setOver(null)}
            onClick={(e) => {
              const i = dayAt(e as unknown as PointerEvent);
              if (i !== null) choose(i);
            }}
          />
          <svg className={css.over} width={width} height={height + 24} aria-hidden="true">
            {Array.from({ length: rows }, (_, k) => firstYear + k).filter((v) => v % 10 === 0).map((v) => (
              <text key={v} x={LEFT - 6} y={(v - firstYear + 0.5) * ROW + 4} textAnchor="end">
                {v}
              </text>
            ))}
            {Array.from({ length: 12 }, (_, m) => (m % (width < 460 ? 2 : 1) === 0 ? (
              <text key={m} x={LEFT + (place(new Date(Date.UTC(2024, m, 15))).at / 366) * inner} y={height + 17} textAnchor="middle">
                {monthName(m, i18n.language)}
              </text>
            ) : null))}
            <rect className={css.here} x={LEFT + (here.at / 366) * inner - 4} y={(here.year - firstYear) * ROW - 2} width="8" height={ROW + 4} rx="2" />
          </svg>
        </div>
      )}
      <Key items={names.map((name, k) => ({ name, colour: `var(${colours[k]})` }))} />
    </div>
  );
}
