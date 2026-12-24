// The proposed data by field: how many series, which years, how many values, under which licence, and the files.
import { useState, type CSSProperties } from 'react';

import { Attribution } from '../../components/Attribution';
import { colourOf } from '../../components/catalogue/fields';
import { formatBytes } from '../../format';
import { Length, Years } from './Controls';
import { allInside, choose, fileOf, splitOf, TAKEN, taken, turnTo, useChosen, type Plan } from './data';
import { Axis, Parts, useAxis } from './Strip';
import css from './training.module.css';
import { useWords } from './words';

/** How many of the taken series have values in each year; every field on its own scale, with its highest count said. */
function Heights({ plan, years, label }: { plan: Plan; years: readonly number[]; label: string }) {
  const { from, end } = useAxis(plan);
  const shown = years.slice(from - plan.first_year, end - plan.first_year);
  const most = Math.max(1, ...years);
  return (
    <div className={css.heights} role="img" aria-label={label}>
      <Parts plan={plan} />
      <svg viewBox={`0 0 ${end - from} 100`} preserveAspectRatio="none" aria-hidden="true">
        {shown.map((n, i) => n > 0 && <rect key={i} x={i + 0.06} width={0.88} y={100 - Math.max(3, (94 * n) / most)} height={Math.max(3, (94 * n) / most)} />)}
      </svg>
    </div>
  );
}

function Files({ plan }: { plan: Plan }) {
  const { t, lang, many, num } = useWords();
  const c = useChosen();
  const [copied, setCopied] = useState(false);
  const [ticked, setInside] = useState(false);
  const only = allInside(plan); // else both files would be empty
  const inside = only || ticked;
  const closed = plan.export.inside_series;
  const command = (inside && plan.export.inside_command) || plan.export.command;
  return (
    <div className={css.files}>
      <h3>{t('training.files.title')}</h3>
      <p>{t(only ? 'training.files.leadInside' : 'training.files.lead')}</p>
      {closed > 0 && !only && (
        <p>
          <label>
            <input type="checkbox" checked={inside} onChange={(e) => { setInside(e.target.checked); setCopied(false); }} /> {t('training.files.inside', { n: num(closed) })}
          </label>
        </p>
      )}
      <p className={css.links}>
        <a className={css.go} href={fileOf('list.csv', c, inside, lang)} download>{t('training.files.list')}</a>
        <a className={css.go} href={fileOf('card.md', c, inside, lang)} download>{t('training.files.card')}</a>
      </p>
      {command && (
        <>
          <p>{only ? t('training.files.valuesInside', { values: many(plan.totals.values) }) : t('training.files.values', { values: many(plan.export.values), size: formatBytes(plan.export.bytes, lang) })}</p>
          <p className={css.command}>
            <code>{command}</code>
            <button type="button" className={css.link} onClick={() => void navigator.clipboard?.writeText(command).then(() => setCopied(true))}>{t(copied ? 'training.files.copied' : 'training.files.copy')}</button>
          </p>
        </>
      )}
    </div>
  );
}

export function Proposal({ plan }: { plan: Plan }) {
  const { t, many, num, day, domain, step, span } = useWords();
  const c = useChosen();
  const { totals, rule } = plan;
  const split = splitOf(plan);
  const all = Math.max(1, taken(totals));
  return (
    <div className={css.root}>
      {plan.origins.length > 1 && (
        <div className={css.groups} role="group" aria-label={t('training.originName')}>
          {plan.origins.map((o) => (
            <button key={o.code} type="button" data-group={o.code} aria-pressed={c.origin === o.code} onClick={() => turnTo(o.code)}>
              <b>{num(o.series)}</b> <span>{t(`training.origin.${o.code}`)}</span>
              <small>{t(`training.originMeans.${o.code}`)}</small>
            </button>
          ))}
        </div>
      )}
      {allInside(plan) && <p className={css.note}>{t('training.allInside')}</p>}
      <dl className={css.numbers}>
        <div data-main><dt>{t('training.taken')}</dt><dd>{num(taken(totals))}</dd></div>
        <div><dt>{t('training.values')}</dt><dd>{many(totals.values)}</dd></div>
        <div><dt>{t('training.context')}</dt><dd>{num(totals.context)}</dd></div>
        <div><dt>{t('training.left')}</dt><dd>{num(totals.left)}</dd></div>
      </dl>
      <div className={css.groups}>
        {TAKEN.map((s) => (
          <button key={s} type="button" data-group={s} aria-pressed={c.state === s} onClick={() => choose({ state: c.state === s ? 'taken' : s, reason: null })}>
            <i style={{ width: `${(100 * totals[s]) / all}%` }} />
            <b>{num(totals[s])}</b> <span>{t(`training.state.${s}`)}</span>
            <small>{t(`training.stateMeans.${s}`)}</small>
          </button>
        ))}
      </div>
      <Length plan={plan} />
      <ul className={css.three}>
        <li><i data-part="train" /><span><b>{t('training.part.train')}</b> {t('training.means.train', { day: day(split.train_until) })}</span></li>
        <li><i data-part="validation" /><span><b>{t('training.part.validation')}</b> {t('training.means.validation', { from: day(split.train_until), day: day(split.validation_until) })}</span></li>
        <li><i data-part="test" /><span><b>{t('training.part.test')}</b> {t('training.means.test', { from: day(split.validation_until), day: day(split.test_until) })}</span></li>
      </ul>
      <p className={css.note}>
        {c.origin === 'measured'
          ? t('training.rule', { share: num(rule.share), days: num(rule.max_gap_days), daysD: num(rule.max_gap_days_d), hourly: num(rule.enough.train_h, 1), daily: num(rule.enough.train_d, 1), validation: num(rule.enough.validation, 1), test: num(rule.enough.test, 1) })
          : t('training.ruleWeekly', { share: num(rule.share_w), days: num(rule.max_gap_days_w), train: num(rule.enough.train_w, 1), validation: num(rule.enough.validation_w, 1), test: num(rule.enough.test_w, 1) })}
      </p>
      <div className={css.bar}><Years plan={plan} /></div>
      <div className={css.domains}>
        <div className={css.domain} data-head aria-hidden="true"><span /><Axis plan={plan} /><span /></div>
        {plan.domains.map((d) => (
          <button
            key={d.domain}
            type="button"
            className={css.domain}
            aria-pressed={c.domain === d.domain}
            style={{ '--c': colourOf(d.domain) } as CSSProperties}
            onClick={() => choose({ domain: c.domain === d.domain ? null : d.domain, quantity: null })}
          >
            <span className={css.what}>
              <b>{domain(d.domain)}</b>
              <span>{t('training.nFound', { count: taken(d), n: num(taken(d)) })}</span>
              <small>{d.steps.filter((s) => s.series).map((s) => t('training.perStep', { step: step(s.step_s), n: num(s.series) })).join(' · ')}</small>
              {d.soon.map((s) => <small key={s.step_s}>{t('training.soon', { step: step(s.step_s), n: num(s.series), day: day(s.by) })}</small>)}
            </span>
            <Heights plan={plan} years={d.years} label={t('training.heights', { name: domain(d.domain), n: num(Math.max(0, ...d.years)) })} />
            <span className={css.facts}>
              <b>{t('training.nValues', { n: many(d.values) })}</b>
              <span>{span(d)}</span>
              <small>{d.licences.map((l) => `${t(`training.terms.${l.code}`)}: ${num(l.series)}`).join(' · ')}</small>
            </span>
          </button>
        ))}
      </div>
      <p className={css.note}>{t('training.heightsNote')}</p>
      {!!plan.reasons.length && (
        <div>
          <h3>{t('training.whyLeft')}</h3>
          <div className={css.reasons}>
            {plan.reasons.map((r) => (
              <button key={r.code} type="button" aria-pressed={c.reason === r.code} onClick={() => choose(c.reason === r.code ? { reason: null, state: 'taken' } : { reason: r.code, state: 'left' })}>
                {t(`training.reasonName.${r.code}`, { defaultValue: r.code })} <b>{num(r.series)}</b>
              </button>
            ))}
          </div>
        </div>
      )}
      <Files plan={plan} />
      <Attribution credits={plan.attribution} />
    </div>
  );
}
