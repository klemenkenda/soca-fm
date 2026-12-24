// A target and what goes beside it, on one axis: only the stretch that all of them have can be used together. Any of
// them can be left out, to see how much longer that stretch becomes.
import { useDeferredValue, useState, type CSSProperties } from 'react';

import { colourOf } from '../../components/catalogue/fields';
import { Answer } from '../../components/states';
import { Filters, Years } from './Controls';
import { common, useChosen, useTargets, type Beside, type Plan, type Target } from './data';
import { Name } from './Single';
import { Axis, Key, Strip } from './Strip';
import css from './training.module.css';
import { useWords } from './words';

function Group({ of, plan }: { of: Target; plan: Plan }) {
  const { t, num, day, quantity, step, span } = useWords();
  const [without, setWithout] = useState<readonly string[]>([]);
  const used = of.beside.filter((b) => !without.includes(b.id));
  const both = common([of.target, ...used]);
  // the forecasts of the weather are kept only for some years: what there is without them is said as well
  const older = used.some((b) => b.why === 'weather_issued') ? common([of.target, ...used.filter((b) => b.why !== 'weather_issued')]) : null;
  const last = both && both.late !== of.target ? both.late : both && both.early !== of.target ? both.early : null;
  const line = (b: Beside) => {
    const off = without.includes(b.id);
    return (
      <li key={b.id} className={css.row} data-off={off || undefined} style={{ '--c': colourOf(b.domain) } as CSSProperties}>
        <label className={css.what}>
          <span><input type="checkbox" checked={!off} onChange={() => setWithout(off ? without.filter((x) => x !== b.id) : [...without, b.id])} /> <b>{b.name}</b></span>
          <small>{[t(`training.beside.${b.why}`), quantity(b.quantity), step(b.step_s)].join(' · ')}</small>
        </label>
        <Strip plan={plan} years={b.years} name={b.name} common={off ? null : both?.pieces} />
        <small className={css.facts}>{span(b)}</small>
      </li>
    );
  };
  const target = of.target;
  return (
    <section className={css.group} aria-label={target.name}>
      <div className={css.row} data-head aria-hidden="true"><span /><Axis plan={plan} /><span /></div>
      <div className={css.row} data-target style={{ '--c': colourOf(target.domain) } as CSSProperties}>
        <div className={css.what}>
          <b><Name row={target} /></b>
          <small>{[target.place !== target.name && target.place, quantity(target.quantity), step(target.step_s)].filter(Boolean).join(' · ')}</small>
        </div>
        <Strip plan={plan} years={target.years} name={target.name} common={both?.pieces} />
        <small className={css.facts}>{span(target)}</small>
      </div>
      {(['past', 'ahead'] as const).map((known) => {
        const lines = of.beside.filter((b) => b.known === known);
        return lines.length > 0 && (
          <div key={known}>
            <h4>{t(`training.known.${known}`)}</h4>
            <ul className={css.list}>{lines.map(line)}</ul>
          </div>
        );
      })}
      <p className={css.together} role="status">
        {both ? t('training.together', { from: day(both.pieces[0]![0]), to: day(both.pieces.at(-1)![1]), years: num(both.years, 1) }) : t('training.never')}{' '}
        {last && t(last === both?.late ? 'training.lateOne' : 'training.earlyOne', { name: last.name })}
        {older && <span>{t('training.withoutWeather', { from: day(older.pieces[0]![0]), to: day(older.pieces.at(-1)![1]), years: num(older.years, 1) })}</span>}
      </p>
    </section>
  );
}

export function Context({ plan }: { plan: Plan }) {
  const { t, lang, num } = useWords();
  const query = useTargets(useDeferredValue(useChosen()), lang);
  return (
    <div className={css.root}>
      <p className={css.note}>{t('training.contextLead')}</p>
      <div className={css.bar}><Years plan={plan} /></div>
      <Filters plan={plan} />
      <Key />
      <Answer query={query}>
        {(data) => {
          const groups = data.pages.flatMap((p) => p.items);
          return (
            <>
              <p className={css.count} role="status">{t('training.nTargets', { count: data.pages[0]!.total, n: num(data.pages[0]!.total) })}</p>
              {groups.map((g) => <Group key={g.target.id} of={g} plan={plan} />)}
              {query.hasNextPage && <button type="button" className={css.more} disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>{t('training.more', { n: num(data.pages[0]!.total - groups.length) })}</button>}
            </>
          );
        }}
      </Answer>
    </div>
  );
}
