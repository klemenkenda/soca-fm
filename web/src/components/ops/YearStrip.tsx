// The parts of a download by year: a field per year, filled by what is here; what is missing stands out.
// One stop for the keyboard: the arrows go through the years, and each is told in words.
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../format';
import css from './history.module.css';

export interface Year { year: number; total: number; here: number; missing: number; open: number; empty: number }

/** The years with missing parts as spans: "1991–2014, 2023"; from the fourth span on only how many more. */
export function missingSpans(years: Year[]): { text: string; more: number } {
  const spans: [number, number][] = [];
  for (const y of years) {
    if (y.missing === 0) continue;
    const last = spans.at(-1);
    if (last && last[1] === y.year - 1) last[1] = y.year;
    else spans.push([y.year, y.year]);
  }
  const text = spans.slice(0, 3).map(([a, b]) => (a === b ? String(a) : `${a}–${b}`)).join(', ');
  return { text, more: Math.max(0, spans.length - 3) };
}

export function YearStrip({ years, label }: { years: Year[]; label: string }) {
  const { t, i18n } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<number>();
  const n = (value: number) => formatNumber(value, i18n.language, 0);
  const say = (y: Year) =>
    [
      t('ops.history.year', { year: y.year, here: n(y.here), total: n(y.total) }),
      y.missing > 0 && t('ops.history.yearMissing', { n: n(y.missing) }),
      y.open > 0 && t('ops.history.yearOpen', { n: n(y.open) }),
      y.empty > 0 && t('ops.history.yearEmpty', { n: n(y.empty) }),
    ]
      .filter(Boolean)
      .join(', ');
  const shown = at == null ? undefined : years[at];
  const gaps = missingSpans(years);

  const move = (event: PointerEvent<HTMLDivElement>) => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return;
    setAt(Math.max(0, Math.min(years.length - 1, Math.floor(((event.clientX - rect.left) / rect.width) * years.length))));
  };
  const key = (event: KeyboardEvent) => {
    const now = at ?? 0;
    const to = { ArrowRight: now + 1, ArrowUp: now + 1, ArrowLeft: now - 1, ArrowDown: now - 1, Home: 0, End: years.length - 1 }[event.key];
    if (to == null) return;
    event.preventDefault();
    setAt(Math.max(0, Math.min(years.length - 1, to)));
  };

  const first = years[0]!;
  return (
    <div className={css.strip}>
      <div
        ref={box}
        className={css.years}
        role="slider"
        tabIndex={0}
        aria-label={t('ops.history.stripOf', { name: label })}
        aria-valuemin={first.year}
        aria-valuemax={years.at(-1)!.year}
        aria-valuenow={(shown ?? first).year}
        aria-valuetext={say(shown ?? first)}
        onPointerMove={move}
        onPointerDown={move}
        onPointerLeave={() => setAt(undefined)}
        onFocus={() => setAt((i) => i ?? 0)}
        onBlur={() => setAt(undefined)}
        onKeyDown={key}
      >
        {years.map((y, i) => (
          <i key={y.year} data-lit={i === at || undefined}>
            {(['missing', 'open', 'empty', 'here'] as const).map(
              (kind) => y[kind] > 0 && <b key={kind} data-kind={kind} style={{ flexGrow: y[kind] }} />,
            )}
          </i>
        ))}
      </div>
      <div className={css.told}>
        <span>{first.year}</span>
        <span>
          {shown
            ? say(shown)
            : gaps.text && t(gaps.more > 0 ? 'ops.history.missingInMore' : 'ops.history.missingIn', { years: gaps.text, count: gaps.more })}
        </span>
        <span>{years.length > 1 && years.at(-1)!.year}</span>
      </div>
    </div>
  );
}
