// The winters beside each other: the mean dust of the days with an inversion and of those without.
import { useMemo } from 'react';

import { Answer } from '../../components/states';
import { useWords } from '../radiation/words';
import css from './basin.module.css';
import { Bars } from './Bars';
import { compare, daysOf, usable, useWinters, type Winters } from './data';

export function Days() {
  return <Answer query={useWinters()}>{(d) => <All all={d} />}</Answer>;
}

function All({ all }: { all: Winters }) {
  const { t } = useWords();
  const rows = useMemo(() => usable(all.winters).map((w) => ({ year: w.year, ...compare(daysOf(w)) })), [all]);
  return (
    <div className={css.winters}>
      <p>{t('basin.wintersSay')}</p>
      <Bars rows={rows.map((r) => ({ name: t('basin.winter', { a: r.year, b: String(r.year + 1).slice(2) }), with: r.with, without: r.without }))} />
    </div>
  );
}
