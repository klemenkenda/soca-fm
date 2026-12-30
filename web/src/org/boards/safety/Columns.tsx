// Counts by year or by month. The one under the pointer, or chosen with the arrow keys or a touch, is said above the columns.
import { useState, type KeyboardEvent } from 'react';

import css from './safety.module.css';

export interface Column {
  key: string | number;
  label: string;
  value: number;
  /** Written under it; not every one has room for it. */
  mark?: string;
  /** The usual value, a line across the column. */
  usual?: number;
  /** Not whole yet. */
  part?: boolean;
}

export function Columns({ columns, label }: { columns: Column[]; label: string }) {
  const [at, setAt] = useState<number | null>(null);
  const top = Math.max(1, ...columns.flatMap((c) => [c.value, c.usual ?? 0]));
  const last = columns.length - 1;
  const onKeyDown = (e: KeyboardEvent) => {
    const keys: Record<string, number | undefined> = { ArrowLeft: (at ?? last + 1) - 1, ArrowRight: (at ?? last) + 1, Home: 0, End: last };
    const to = keys[e.key];
    if (to === undefined) return;
    e.preventDefault();
    setAt(Math.min(last, Math.max(0, to)));
  };
  return (
    <>
      {/* the list has all of it for a screen reader */}
      <p className={css.said} aria-hidden="true">{at === null ? '' : columns[at]?.label}</p>
      <ul className={css.columns} aria-label={label} tabIndex={0} onKeyDown={onKeyDown} onFocus={() => setAt((v) => v ?? last)} onBlur={() => setAt(null)} onPointerLeave={() => setAt(null)}>
        {columns.map((c, i) => (
          <li key={c.key} data-part={c.part || undefined} data-at={i === at || undefined} onPointerEnter={() => setAt(i)} onPointerDown={() => setAt(i)}>
            <span className={css.hidden}>{c.label}</span>
            <b style={{ height: `${(100 * c.value) / top}%` }} />
            {c.usual !== undefined && <i style={{ bottom: `${(100 * c.usual) / top}%` }} />}
          </li>
        ))}
      </ul>
      <p className={css.marks} aria-hidden="true">
        {columns.map((c) => <span key={c.key}>{c.mark && <small>{c.mark}</small>}</span>)}
      </p>
    </>
  ); // prettier-ignore
}
