// The reader's battery on the left, what it brings on the right: always a range, since nobody knows the prices to come.
import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { choose, CODES, dearest, FIELD, QUOTE, result, settings, SPEAKS_FOR, START, useChoice, without, type Battery, type Code, type Quote, type Result } from './data';
import { Field } from './Field';
import { Known } from './Known';
import { Cash, First } from './Results';
import { tenths } from './tenths';

export const Money = () => <Known>{(b) => <Calculator battery={b} />}</Known>;

const FIRST: readonly Code[] = ['size', 'battery_price', 'connection', 'future_income'];
const STEP: Record<Code, number> = { size: 10, battery_price: 1, connection: 1, subsidy: 5, lifetime: 1, maintenance: 0.5, fixed_costs: 100, fees: 1, capacity_loss: 0.5, future_income: 5 };

function Calculator({ battery }: { battery: Battery }) {
  const { t, num, lang } = useWords();
  const choice = useChoice();
  const { hours, grid, own, quote } = choice;
  const s = settings(battery.defaults, choice);
  const future = battery.defaults.find((d) => d.code === 'future_income')!;
  const [low, mid, high] = [future.low, s.future_income, future.high].map((income) => result(battery.cases, choice, s, income)) as [Result, Result, Result];
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  const back = (r: Result) => (r.payback === null ? t('gridBattery.never') : t('gridBattery.years', { v: tenths(r.payback, lang) }));
  // the first sentence is at the reader's own value, never the best end of the range
  const verdict = high.payback === null ? 'verdictNever' : mid.payback === null ? 'verdictNot' : 'verdict';
  const prices = [future.low, s.future_income, future.high].map((income) => dearest(battery.cases, choice, { ...s, future_income: income }));
  const each = (v: number | null) => (v === null ? t('gridBattery.none') : eur(v));
  const rate = (r: Result) => (r.rate === null ? t('gridBattery.none') : t('gridBattery.percent', { v: num(r.rate, 1) }));
  const tiles = [
    ['firstYear', eur(low.years[0]!.net), eur(high.years[0]!.net), eur(mid.years[0]!.net)],
    ['payback', back(low), back(high), back(mid)],
    ['profit', eur(low.profit), eur(high.profit), eur(mid.profit)],
    ['rate', rate(low), rate(high), rate(mid)],
    ['dearest', each(prices[0]!), each(prices[2]!), each(prices[1]!)],
  ] as const;
  const set = (code: Code, v: number) => {
    const said = SPEAKS_FOR[code];
    choose({ own: { ...own, [code]: v }, quote: said ? without(quote, said) : quote });
  };
  const field = (code: Code) => {
    const d = battery.defaults.find((x) => x.code === code)!;
    return (
      <Field
        key={code} label={t(`gridBattery.input.${code}`)} unit={t(`gridBattery.unit.${code}`)} value={s[code]} step={STEP[code]} slider={[d.low, d.high]} field={FIELD[code]}
        estimate={d.estimate && !(SPEAKS_FOR[code] && quote[SPEAKS_FOR[code]] !== undefined)} note={lang === 'sl' ? d.basis_sl : d.basis_en} onChange={(v) => set(code, v)}
      />
    ); // prettier-ignore
  };
  const hoursOf = [...new Set(battery.cases.map((c) => c.hours))].sort((a, b) => a - b);
  const grids = [...new Set(battery.cases.map((c) => c.grid))];
  const changed = Object.keys(own).length + Object.keys(quote).length > 0 || hours !== START.hours || grid !== START.grid;
  return (
    <div className={css.money}>
      <form className={css.form} onSubmit={(e) => e.preventDefault()}>
        {FIRST.map(field)}
        <label className={css.select}>
          {t('gridBattery.power')}
          <select value={hours} onChange={(e) => choose({ hours: Number(e.target.value) })}>
            {hoursOf.map((h) => <option key={h} value={h}>{t('gridBattery.powerOf', { h, kw: num(s.size / h) })}</option>)}
          </select>
        </label>
        <label className={css.select}>
          {t('gridBattery.grid')}
          <select value={grid} onChange={(e) => choose({ grid: grids.find((g) => g === e.target.value)! })}>
            {grids.map((g) => <option key={g} value={g}>{t(`gridBattery.grids.${g}`)}</option>)}
          </select>
          <small>{t(`gridBattery.gridNote.${grid}`)}{s.size > 1000 && ` ${t('gridBattery.operator')}`}</small>
        </label>
        <details>
          <summary>{t('gridBattery.more')}</summary>
          {CODES.filter((c) => !FIRST.includes(c)).map(field)}
        </details>
        <details>
          <summary>{t('gridBattery.quote')}</summary>
          <p className={css.note}>{t('gridBattery.quoteNote', { kwh: num(s.size) })}</p>
          {QUOTE.map((key) => <QuoteField key={key} name={key} label={t(`gridBattery.quoted.${key}`)} quote={quote} />)}
        </details>
        <button type="button" className={css.reset} disabled={!changed} onClick={() => choose(START)}>{t('gridBattery.reset')}</button>
      </form>
      <div>
        <p className={css.verdict} aria-live="polite">
          {t(`gridBattery.${verdict}`, { kwh: num(s.size), v: back(mid), income: num(s.future_income) })}{' '}
          {high.payback !== null && t('gridBattery.verdictRange', { best: back(high), worst: back(low), low: future.low, high: future.high })}
        </p>
        <dl className={css.tiles}>
          {tiles.map(([key, from, to, at]) => (
            <div key={key}>
              <dt>{t(`gridBattery.tile.${key}`)}</dt>
              <dd>
                <strong>{from === to ? from : key === 'payback' ? t(low.payback === null ? 'gridBattery.orNever' : 'gridBattery.fromTo', { from: to, to: from }) : t('gridBattery.fromTo', { from, to })}</strong>
                <small>{t('gridBattery.at', { v: num(s.future_income), at })}</small>
              </dd>
            </div>
          ))}
        </dl>
        <p className={css.note}>{t('gridBattery.range', { low: future.low, high: future.high })} <b>{t('gridBattery.noAdvice')}</b></p>
        <Cash low={low} mid={mid} high={high} income={[future.low, s.future_income, future.high]} />
        <First year={mid.years[0]!} investment={mid.investment} income={s.future_income} />
      </div>
    </div>
  ); // prettier-ignore
}

function QuoteField({ name, label, quote }: { name: keyof Quote; label: string; quote: Quote }) {
  return (
    <label className={css.quoted}>
      {label}
      <input
        type="number" min={0} max={name === 'share' ? 100 : undefined} step="any" inputMode="decimal" value={quote[name] ?? ''}
        onChange={(e) => {
          const rest = without(quote, name);
          const v = e.target.valueAsNumber;
          choose({ quote: Number.isFinite(v) && v >= 0 && !(name === 'share' && v > 100) ? { ...rest, [name]: v } : rest });
        }}
      />
    </label>
  ); // prettier-ignore
}
