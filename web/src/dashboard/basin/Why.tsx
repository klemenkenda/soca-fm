// Why there is more dust under an inversion, with like compared to like. Every number is counted from the days themselves.
import { useMemo } from 'react';

import { Answer } from '../../components/states';
import { formatShown } from '../../format';
import { useWords } from '../radiation/words';
import css from './basin.module.css';
import { Bars } from './Bars';
import { byDifference, CALM, daysOf, DRY, kinds, useWinters, type Winters } from './data';

export function Why() {
  return <Answer query={useWinters()}>{(d) => <Kinds all={d} />}</Answer>;
}

function Kinds({ all }: { all: Winters }) {
  const { t, lang, num } = useWords();
  const days = useMemo(() => all.winters.flatMap(daysOf), [all]);
  const k = useMemo(() => kinds(days), [days]);
  const steps = useMemo(() => byDifference(days), [days]);
  const { with: lid, without } = k.calm;
  return (
    <div className={css.why}>
      <section>
        <h4>{t('basin.why.like')}</h4>
        {lid.mean !== null && without.mean !== null && <p>{t('basin.why.likeSays', { a: num(lid.mean), b: num(without.mean), n: lid.n, m: without.n })}</p>}
        <Bars
          rows={[
            { name: t('basin.why.calm'), ...k.calm },
            { name: t('basin.why.wind'), ...k.wind },
            { name: t('basin.why.rain'), ...k.rain },
          ]}
        />
        <p className={css.small}>{t('basin.why.limits', { calm: formatShown(CALM, 'm/s', lang), dry: num(DRY) })}</p>
      </section>
      <section>
        <h4>{t('basin.why.stronger')}</h4>
        <p>{t('basin.why.strongerSays')}</p>
        <Bars rows={steps.map((s) => ({ name: t('basin.why.step', { from: num(s.from), to: num(s.from + 3) }), ...(s.from >= 0 ? { with: s, without: null } : { with: null, without: s }) }))} />
        <p className={css.small}>{t('basin.why.cause')}</p>
      </section>
    </div>
  );
}
