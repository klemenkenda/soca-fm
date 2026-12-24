// The years of a series on the axis that all strips share: how full each year is, and the three parts in time behind it.
import { useState, type KeyboardEvent, type PointerEvent } from 'react';

import { piecesOf, splitOf, useChosen, yearOf, type Plan } from './data';
import css from './training.module.css';
import { useWords } from './words';

export function useAxis(plan: Plan) {
  const from = Math.max(plan.first_year, useChosen().from ?? plan.first_year);
  const end = plan.last_year + 1;
  return { from, end, place: (year: number) => (100 * (Math.min(end, Math.max(from, year)) - from)) / (end - from) };
}

/** Where training, validation and test lie; colour and, in the key above the list, a word. */
export function Parts({ plan }: { plan: Plan }) {
  const { place } = useAxis(plan);
  const split = splitOf(plan);
  const [a, b, c] = [split.train_until, split.validation_until, split.test_until].map((d) => place(yearOf(d)));
  return (
    <div className={css.parts} aria-hidden="true">
      <i data-part="train" style={{ left: 0, width: `${a}%` }} />
      <i data-part="validation" style={{ left: `${a}%`, width: `${b! - a!}%` }} />
      <i data-part="test" style={{ left: `${b}%`, width: `${c! - b!}%` }} />
    </div>
  );
}

export function Axis({ plan }: { plan: Plan }) {
  const { from, end, place } = useAxis(plan);
  const every = [1, 2, 5, 10, 20].find((n) => (end - from) / n <= 7) ?? 25;
  const ticks = [];
  for (let y = Math.ceil(from / every) * every; y < end; y += every) ticks.push(y);
  return (
    <div className={css.axis} aria-hidden="true">
      {ticks.map((y) => (
        <span key={y} data-end={place(y) > 92 || undefined} style={{ left: `${place(y)}%` }}>{y}</span>
      ))}
    </div>
  );
}

export function Strip({ plan, years, name, common }: {
  plan: Plan; years: readonly (number | null)[]; name: string;
  /** the stretch that all in a group have */
  common?: readonly [string, string][] | null;
}) {
  const { t, num } = useWords();
  const { from, end, place } = useAxis(plan);
  const [at, setAt] = useState<number>();
  const shown = years.slice(from - plan.first_year, end - plan.first_year);
  const n = end - from;
  // one that ended before the axis begins would else be an empty strip without a word
  const lastYear = plan.first_year + years.findLastIndex((v) => v != null && v > 0);
  const clamp = (i: number) => Math.max(0, Math.min(n - 1, i));
  const told = (i: number) => {
    const share = shown[i];
    return `${from + i}: ${share == null ? t('training.noYear') : share === 0 ? t('training.emptyYear') : t('training.yearFull', { n: share > 0 && share < 1 ? '< 1' : num(share) })}`;
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    if (box.width) setAt(clamp(Math.floor(((e.clientX - box.left) / box.width) * n)));
  };
  const key = (e: KeyboardEvent) => {
    const now = at ?? n - 1;
    const to = { ArrowRight: now + 1, ArrowUp: now + 1, ArrowLeft: now - 1, ArrowDown: now - 1, Home: 0, End: n - 1 }[e.key];
    if (to == null) return;
    e.preventDefault();
    setAt(clamp(to));
  };
  return (
    <div
      className={css.strip}
      role="slider"
      tabIndex={0}
      aria-label={t('training.stripOf', { name })}
      aria-valuemin={from}
      aria-valuemax={end - 1}
      aria-valuenow={from + (at ?? n - 1)}
      aria-valuetext={told(at ?? n - 1)}
      onPointerMove={move}
      onPointerDown={move}
      onPointerLeave={() => setAt(undefined)}
      onFocus={() => setAt((i) => i ?? n - 1)}
      onBlur={() => setAt(undefined)}
      onKeyDown={key}
    >
      <Parts plan={plan} />
      {piecesOf(shown).map((p) => (
        <i key={p.at} className={css.piece} data-level={p.level} style={{ left: `${(100 * p.at) / n}%`, width: `${(100 * p.n) / n}%` }} />
      ))}
      {common?.filter(([, b]) => yearOf(b) > from).map(([a, b]) => (
        <i key={a} className={css.common} style={{ left: `${place(yearOf(a))}%`, width: `${Math.max(0.4, place(yearOf(b)) - place(yearOf(a)))}%` }} />
      ))}
      {lastYear >= plan.first_year && lastYear < from && <span className={css.ended}>{t('training.ended', { year: lastYear })}</span>}
      {at != null && (
        <>
          <i className={css.lit} style={{ left: `${(100 * at) / n}%`, width: `${100 / n}%` }} />
          <span className={css.tip} aria-hidden="true" style={at > n / 2 ? { right: `${100 - (100 * (at + 1)) / n}%` } : { left: `${(100 * at) / n}%` }}>{told(at)}</span>
        </>
      )}
    </div>
  );
}

/** What the colours mean. */
export function Key() {
  const { t } = useWords();
  return (
    <ul className={css.key}>
      {(['full', 'most', 'some', 'few', 'none'] as const).map((l) => (
        <li key={l}><i className={css.piece} data-level={l} />{t(`training.level.${l}`)}</li>
      ))}
      {(['train', 'validation', 'test'] as const).map((p) => (
        <li key={p}><i data-part={p} />{t(`training.part.${p}`)}</li>
      ))}
    </ul>
  );
}
