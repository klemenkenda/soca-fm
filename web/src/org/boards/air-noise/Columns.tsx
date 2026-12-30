// Columns under a common scale, each with its value to be read by the pointer, by touch and by a screen reader, and the
// lines of the limits across them. Of one measure only, so of one colour; what stands above the line is marked.
import css from './air.module.css';

export interface Column {
  key: string | number;
  /** What it says in full: the day or hour, and the value. */
  label: string;
  value: number | null | undefined;
}

export function Columns({ columns, top, lines = [], above = Infinity, label }: { columns: Column[]; top: number; lines?: number[]; above?: number; label: string }) {
  return (
    <div className={css.plot}>
      {lines.filter((l) => l <= top).map((l) => <i key={l} className={css.line} style={{ bottom: `${(100 * l) / top}%` }} />)}
      <ul className={css.columns} aria-label={label}>
        {columns.map((c) => (
          <li key={c.key} title={c.label} data-above={(c.value ?? 0) > above || undefined}>
            <span className={css.hidden}>{c.label}</span>
            {c.value != null && <b style={{ height: `${(100 * Math.min(c.value, top)) / top}%` }} />}
          </li>
        ))}
      </ul>
    </div>
  ); // prettier-ignore
}
