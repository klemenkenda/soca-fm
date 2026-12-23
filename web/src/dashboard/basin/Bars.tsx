// Mean dust in bars, each with the number of its days: a bar of few days says little.
import { useWords } from '../radiation/words';
import css from './basin.module.css';
import type { Group } from './data';

export interface Row {
  name: string;
  with: Group | null;
  without: Group | null;
}
const FEW = 5;

export function Bars({ rows }: { rows: readonly Row[] }) {
  const { t, num } = useWords();
  const most = Math.max(1, ...rows.flatMap((r) => [r.with?.mean ?? 0, r.without?.mean ?? 0]));
  const bar = (kind: 'with' | 'without', g: Group | null) =>
    g && (
      <span className={css.value} data-kind={kind}>
        <i style={{ width: `${(62 * (g.mean ?? 0)) / most}%` }} data-few={g.n < FEW || undefined} />
        {g.mean === null ? t('basin.noDays') : <span>{t('basin.barSays', { v: num(g.mean), count: g.n, n: num(g.n) })}</span>}
      </span>
    );
  return (
    <>
      <p className={css.key}>
        <i data-kind="with" /> {t('basin.with')} <i data-kind="without" /> {t('basin.without')}
      </p>
      <dl className={css.bars}>
        {rows.map((r) => (
          <div key={r.name}>
            <dt>{r.name}</dt>
            <dd>
              {bar('with', r.with)}
              {bar('without', r.without)}
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}
