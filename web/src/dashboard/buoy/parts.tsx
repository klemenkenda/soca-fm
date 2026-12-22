// What the pictures of the buoy share: a chart as wide as its place, and a cursor for mouse, finger and keys.
import { useCallback, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { locale } from '../../format';
import css from './buoy.module.css';

/** The width of an element, so that a chart is drawn point for point and its words keep their size on a telephone. */
export function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth || 800);
    if (typeof ResizeObserver === 'undefined') return;
    const size = new ResizeObserver(() => setWidth(el.clientWidth || 800));
    size.observe(el);
    return () => size.disconnect();
  }, []);
  return { ref, width };
}

/** A chart drawn once its width is known, with a cursor over `n` steps between `left` and `right`. */
export function Plot({ height, n, left, right, label, children, read }: {
  height: number;
  n: number;
  left: number;
  right: number;
  label: string;
  /** Draws the chart; `at` is the step under the cursor. */
  children: (width: number, at: number | null) => ReactNode;
  /** What stands above the chart: about the step under the cursor, or about the whole. */
  read: (at: number | null) => ReactNode;
}) {
  const { ref, width } = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const inner = Math.max(1, width - left - right);
  const point = useCallback(
    (e: PointerEvent<SVGSVGElement>) => {
      const x = e.clientX - e.currentTarget.getBoundingClientRect().left - left;
      setAt(x < -8 || x > inner + 8 ? null : Math.min(n - 1, Math.max(0, Math.floor((x / inner) * n))));
    },
    [inner, left, n],
  );
  const keys = (e: KeyboardEvent) => {
    const big = Math.max(1, Math.round(n / 12));
    const by = { ArrowLeft: -1, ArrowRight: 1, PageUp: -big, PageDown: big }[e.key];
    if (e.key === 'Escape') setAt(null);
    else if (by) setAt((now) => Math.min(n - 1, Math.max(0, now === null ? n - 1 : now + by)));
    else return;
    e.preventDefault();
  };
  return (
    <div>
      <div className={css.read} aria-live="polite">
        {read(at)}
      </div>
      <div ref={ref}>
        {width > 0 && (
          <svg
            className={css.plot}
            width={width}
            height={height}
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label={label}
            tabIndex={0}
            onPointerMove={point}
            onPointerDown={point}
            onPointerLeave={() => setAt(null)}
            onBlur={() => setAt(null)}
            onKeyDown={keys}
          >
            {children(width, at)}
          </svg>
        )}
      </div>
    </div>
  );
}

/** The values of a picture as a table, for whoever does not see it. */
export function Table({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  const { t } = useTranslation();
  return (
    <details className={css.table}>
      <summary>{t('buoy.asTable')}</summary>
      <div tabIndex={0} role="group" aria-label={t('buoy.asTable')}>
        <table>
          <thead>
            <tr>
              {head.map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r[0]}>
                {r.map((cell, i) => (i ? <td key={i}>{cell}</td> : <th key={i} scope="row">{cell}</th>))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export function Key({ items }: { items: { name: string; colour: string; kind?: 'line' | 'box' }[] }) {
  return (
    <ul className={css.key}>
      {items.map((i) => (
        <li key={i.name}>
          <span data-kind={i.kind ?? 'box'} style={{ background: i.colour }} />
          {i.name}
        </li>
      ))}
    </ul>
  );
}

/** "Jan", "feb.": the names of the months along a year. */
export const monthName = (month: number, lang: string) =>
  new Intl.DateTimeFormat(locale(lang), { month: 'short', timeZone: 'UTC' }).format(Date.UTC(2024, month, 15));
/** "29 June": a date that every year has. */
export const dateName = (slot: number, lang: string) =>
  new Intl.DateTimeFormat(locale(lang), { day: 'numeric', month: 'long', timeZone: 'UTC' }).format(Date.UTC(2024, 0, 1 + slot));

/** A line through what is there: it breaks where values are missing. */
export function line(points: ([number, number] | null)[]): string {
  let d = '';
  let pen = false;
  for (const p of points) {
    if (p) d += `${pen ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
    pen = p !== null;
  }
  return d;
}

/** Round steps over a range: at most `most` of them. */
export function ticks(low: number, high: number, most = 6): number[] {
  const step = [0.5, 1, 2, 5, 10, 20, 50].find((s) => (high - low) / s <= most) ?? 100;
  const out = [];
  for (let v = Math.ceil(low / step) * step; v <= high + 1e-9; v += step) out.push(v);
  return out;
}
