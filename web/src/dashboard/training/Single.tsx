// Every series by itself: taken or left out, and why, with a strip of its years.
import { useDeferredValue, type CSSProperties } from 'react';

import { Link } from '../../components/Link';
import { useMe } from '../../api/queries';
import { colourOf } from '../../components/catalogue/fields';
import { Answer } from '../../components/states';
import { Buttons, Filters, Origins, Years } from './Controls';
import { choose, SORTS, TAKEN, turnTo, useChosen, useRows, type Origin, type Plan, type Row } from './data';
import { Axis, Key, Strip } from './Strip';
import css from './training.module.css';
import { useWords } from './words';

/** The place in bold and what is measured there; only the name where there is no place. */
export function Name({ row, plain }: { row: Pick<Row, 'series_id' | 'name' | 'place'>; plain?: boolean }) {
  const words = row.place && row.place !== row.name ? <><b>{row.place}</b> {row.name}</> : <b>{row.name}</b>;
  return row.series_id && !plain ? <Link className={css.name} to={`/series/${row.series_id}`}>{words}</Link> : <span className={css.name}>{words}</span>;
}

/** How many years it has in each part. */
function Three({ row }: { row: Row }) {
  const { t, num } = useWords();
  return (
    <ul className={css.split}>
      {(['train', 'validation', 'test'] as const).map((p) => (
        <li key={p} data-empty={row.parts[p] === 0 || undefined}><i data-part={p} />{t(`training.part.${p}`)} <b>{num(row.parts[p], 1)}</b></li>
      ))}
    </ul>
  );
}

function One({ row, plan }: { row: Row; plan: Plan }) {
  const { t, step, num, many, reason, span, title } = useWords();
  return (
    <li className={css.row} style={{ '--c': colourOf(row.domain) } as CSSProperties}>
      <div className={css.what}>
        <Name row={row} />
        <small>{step(row.step_s)}</small>
        <small>{row.source_title} · {row.licence_title}{!row.export && ` (${t(`training.terms.${row.licence}`)})`}</small>
      </div>
      <Strip plan={plan} years={row.years} name={title(row)} />
      <div className={css.facts}>
        <span>{row.usable_years > 0 && <b>{t('training.usableYears', { n: num(row.usable_years, 1) })} </b>}<small>{span(row)}</small></span>
        {row.state !== 'left' && <Three row={row} />}
        <span><span className={css.state} data-state={row.state}>{t(`training.state.${row.state}`)}</span> {row.reason && reason(row.reason)}</span>
        {row.values > 0 && <small>{t('training.nValues', { n: many(row.values) })} · {t('training.filled', { n: num(row.share) })}</small>}
        {row.context > 0 && (
          <button type="button" className={css.link} onClick={() => { choose({ q: [row.place, row.name].filter(Boolean).join(' ') }); [...document.querySelectorAll('[data-type="training_data"]')].at(-1)?.scrollIntoView({ block: 'start' }); }}>
            {t('training.nBeside', { count: row.context, n: num(row.context) })}
          </button>
        )}
      </div>
    </li>
  );
}

/** Nothing found here: how many the same words find on the other side. */
function Elsewhere({ origin }: { origin: Origin }) {
  const { t, lang, num } = useWords();
  const c = useChosen();
  const found = useRows({ ...c, origin, domain: null, quantity: null, step: null, licence: null, source: null, reason: null, state: 'taken' }, lang).data?.pages[0]?.total;
  if (!found) return null;
  return <p><button type="button" className={css.link} onClick={() => turnTo(origin)}>{t(`training.elsewhere.${origin}`, { count: found, n: num(found) })}</button></p>;
}

export function Single({ plan }: { plan: Plan }) {
  const { t, lang, num } = useWords();
  const c = useChosen();
  const me = useMe();
  const other = plan.origins.find((o) => o.code !== c.origin)?.code;
  const query = useRows(useDeferredValue(c), lang);
  return (
    <div className={css.root}>
      <Origins plan={plan} />
      <div className={css.bar}>
        <Buttons label={t('training.stateName')} value={c.state} options={[['taken', t('training.usable')], ...[...TAKEN, 'left' as const].map((s) => [s, t(`training.state.${s}`)] as const), [null, t('training.all')]]} onPick={(state) => choose({ state, reason: null })} />
        <Years plan={plan} />
      </div>
      <Filters plan={plan} states />
      {me.data?.anonymous && <p className={css.note}>{t('training.moreInside')}</p>}
      <Key />
      <Answer query={query}>
        {(data) => {
          const rows = data.pages.flatMap((p) => p.items);
          return (
            <>
              <div className={css.count}>
                <span role="status">{t('training.nFound', { count: data.pages[0]!.total, n: num(data.pages[0]!.total) })}</span>
                <label className={css.select}>
                  {t('training.sort')}
                  <select value={c.sort} onChange={(e) => choose({ sort: SORTS.find((s) => s === e.target.value) })}>
                    {SORTS.map((s) => <option key={s} value={s}>{t(`training.sortBy.${s}`)}</option>)}
                  </select>
                </label>
              </div>
              {!rows.length && c.q.trim() && other && <Elsewhere origin={other} />}
              {rows.length > 0 && <div className={css.row} data-head aria-hidden="true"><span /><Axis plan={plan} /><span /></div>}
              <ul className={css.list}>{rows.map((r) => <One key={r.id} row={r} plan={plan} />)}</ul>
              {query.hasNextPage && <button type="button" className={css.more} disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>{t('training.more', { n: num(data.pages[0]!.total - rows.length) })}</button>}
            </>
          );
        }}
      </Answer>
    </div>
  );
}
