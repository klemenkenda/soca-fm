// The choice, the same for all parts of the dashboard: what is shown is also what the files hold.
import { choose, costOf, DAILY, HOURLY, splitOf, turnTo, useChosen, WEEKLY, type Plan } from './data';
import css from './training.module.css';
import { useWords } from './words';

export function Buttons<T extends string | number>({ label, value, options, onPick }: {
  label: string; value: T | null; options: readonly (readonly [T | null, string])[]; onPick: (v: T | null) => void;
}) {
  return (
    <div role="group" aria-label={label} className={css.pick}>
      {options.map(([v, name]) => (
        <button key={String(v)} type="button" aria-pressed={v === value} onClick={() => onPick(v)}>{name}</button>
      ))}
    </div>
  );
}

/** Measured or from satellites, each with its own count; nothing where there is only one of them. */
export function Origins({ plan }: { plan: Plan }) {
  const { t, num } = useWords();
  const c = useChosen();
  if (plan.origins.length < 2) return null;
  return (
    <Buttons label={t('training.originName')} value={c.origin} options={plan.origins.map((o) => [o.code, t('training.withCount', { name: t(`training.origin.${o.code}`), n: num(o.series) })] as const)} onPick={(o) => o && turnTo(o)} />
  );
}

function Select({ label, value, options, onPick }: { label: string; value: string | null; options: readonly (readonly [string, string])[]; onPick: (v: string | null) => void }) {
  const { t } = useWords();
  return (
    <label className={css.select}>
      {label}
      <select value={value ?? ''} onChange={(e) => onPick(e.target.value || null)}>
        <option value="">{t('training.all')}</option>
        {options.map(([v, name]) => <option key={v} value={v}>{name}</option>)}
      </select>
    </label>
  );
}

export function Years({ plan }: { plan: Plan }) {
  const { t } = useWords();
  const c = useChosen();
  const starts = [1961, 2000, 2015].filter((y) => y > plan.first_year && y < plan.last_year);
  return (
    <Buttons label={t('training.years')} value={c.from} options={[[null, t('training.allYears')], ...starts.map((y) => [y, t('training.since', { year: y })] as const)]} onPick={(from) => choose({ from })} />
  );
}

/** The years that a part covers when it begins the day after `before`: "2024", or "2025–2026". */
function yearsOf(before: string, until: string): string {
  const [a, b] = [new Date(Date.parse(before) + 86_400_000).getUTCFullYear(), until.slice(0, 4)];
  return String(a) === b ? b : `${a}–${b}`;
}

/** How long a series has to be, and where the three parts in time lie. Everything on the page follows. */
export function Length({ plan }: { plan: Plan }) {
  const { t, num, domain, step } = useWords();
  const c = useChosen();
  const cost = costOf(plan);
  const name = (s: Plan['splits'][number]) => t('training.splitName', { a: yearsOf(s.train_until, s.validation_until), b: yearsOf(s.validation_until, s.test_until) });
  const { rule } = plan;
  const long = (years: number) => (years < 1 ? t('training.months', { count: Math.round(years * 12), n: num(Math.round(years * 12)) }) : t('training.nYears', { count: years, n: num(years, 1) }));
  const lengths = (floor: number, more: number[]) => [[null, long(floor)] as const, ...more.filter((y) => y > floor).map((y) => [y, long(y)] as const)];
  return (
    <div className={css.length}>
      {c.origin === 'measured' ? (
        <>
          <div><h3>{t('training.lengthHourly')}</h3><Buttons label={t('training.lengthHourly')} value={c.min_h} options={lengths(rule.floor_h, HOURLY)} onPick={(min_h) => choose({ min_h })} /></div>
          <div><h3>{t('training.lengthDaily')}</h3><Buttons label={t('training.lengthDaily')} value={c.min_d} options={lengths(rule.floor_d, DAILY)} onPick={(min_d) => choose({ min_d })} /></div>
        </>
      ) : (
        <div><h3>{t('training.lengthWeekly')}</h3><Buttons label={t('training.lengthWeekly')} value={c.min_w} options={lengths(rule.floor_w, WEEKLY)} onPick={(min_w) => choose({ min_w })} /></div>
      )}
      {plan.splits.length > 1 && (
        <div><h3>{t('training.split')}</h3><Buttons label={t('training.split')} value={splitOf(plan).id} options={plan.splits.map((s) => [s.id, name(s)] as const)} onPick={(split) => choose({ split })} />
          {cost && (
            <p className={css.note}>
              {t('training.cost', { domain: domain(cost.domain), step: step(cost.step_s), whole: num(cost.whole), all: num(cost.series), split: name(cost.split), better: num(cost.better) })}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

export function Filters({ plan, states }: { plan: Plan; states?: boolean }) {
  const { t, lang, num, domain, quantity, step } = useWords();
  const c = useChosen();
  const steps = [...new Set(plan.domains.flatMap((d) => d.steps.map((s) => s.step_s)))].sort((a, b) => a - b);
  const licences = [...new Map(plan.domains.flatMap((d) => d.licences.map((l) => [l.code, t(`training.terms.${l.code}`)] as const)))];
  const quantities = plan.quantities.map((q) => [q.code, quantity(q.code)] as const).sort((a, b) => a[1].localeCompare(b[1], lang));
  const sources = plan.sources.map((s) => [s.code, t('training.withCount', { name: lang === 'sl' ? s.name_sl : s.name_en, n: num(s.series) })] as const).sort((a, b) => a[1].localeCompare(b[1], lang));
  const set = c.source || c.domain || c.quantity || c.step || c.licence || c.reason || c.q || c.state !== 'taken';
  return (
    <div className={css.filters}>
      <label className={css.select}>
        {t('training.search')}
        <input type="search" value={c.q} onChange={(e) => choose({ q: e.target.value })} />
      </label>
      <Select label={t('training.source')} value={c.source} options={sources} onPick={(v) => choose({ source: v })} />
      <Select label={t('training.domain')} value={c.domain} options={plan.domains.map((d) => [d.domain, domain(d.domain)])} onPick={(v) => choose({ domain: v })} />
      <Select label={t('training.quantity')} value={c.quantity} options={quantities} onPick={(v) => choose({ quantity: v })} />
      <Select label={t('training.stepName')} value={c.step == null ? null : String(c.step)} options={steps.map((s) => [String(s), step(s)])} onPick={(v) => choose({ step: v ? Number(v) : null })} />
      <Select label={t('training.licence')} value={c.licence} options={licences} onPick={(v) => choose({ licence: v })} />
      {states && (c.state === 'left' || c.state === null) && (
        <Select
          label={t('training.reason')}
          value={c.reason}
          options={plan.reasons.map((r) => [r.code, t(`training.reasonName.${r.code}`, { defaultValue: r.code })])}
          onPick={(v) => choose({ reason: v })}
        />
      )}
      {set && <button type="button" className={css.link} onClick={() => choose({ source: null, domain: null, quantity: null, step: null, licence: null, state: 'taken', reason: null, q: '' })}>{t('training.clear')}</button>}
    </div>
  );
}
