import css from './charge.module.css';

/** One of a few, as a row of buttons. */
export function Pick<T extends string>({ label, value, options, onPick }: { label: string; value: T | null; options: readonly (readonly [T, string])[]; onPick: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className={css.pick}>
      {options.map(([v, name]) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onPick(v)}>
          {name}
        </button>
      ))}
    </div>
  );
}
