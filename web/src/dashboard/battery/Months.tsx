// What trading brought in each month of the last 365 days, and how near that is to the most there was.
import { Table } from '../buoy/parts';
import { useWords } from '../radiation/words';
import { Bars } from './Bars';
import css from './battery.module.css';
import { caseOf, choose, reached, result, settings, useChoice, type Battery } from './data';
import { Known } from './Known';
import { PanelMonths } from './Panels';
import { useSun } from './solar';
import { tenths } from './tenths';

export function Months() {
  const sun = useSun();
  return sun ? <PanelMonths answer={sun} /> : <Known>{(b) => <Year battery={b} />}</Known>;
}

function Year({ battery }: { battery: Battery }) {
  const { t, num, month } = useWords();
  const choice = useChoice();
  const { size } = settings(battery.defaults, choice);
  const published = caseOf(battery.cases, choice.hours, choice.grid)!;
  const best = caseOf(battery.cases, choice.hours, choice.grid, 1, 'max');
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  const values = Array.from({ length: 12 }, (_, i) => (published.months.find((m) => m.month === i + 1)?.income ?? 0) * size);
  const names = values.map((_, i) => month(Date.UTC(2026, i, 15)));
  const whole = (published.sold - published.bought) * size;
  return (
    <>
      <Bars values={values} label={t('gridBattery.monthsLabel')} whole={t('gridBattery.whole', { v: eur(whole), kwh: num(size) })} />
      <p className={css.note}>{t('gridBattery.monthsNote')}</p>
      {best && <p>{t('gridBattery.ofBest', { v: num(reached(published, best, battery.battery.fee), 1) })}</p>}
      <p className={css.note}>{t('gridBattery.work', { mwh: num((published.charged_kwh * size) / 1000), cycles: num(published.cycles) })}</p>
      <Connections battery={battery} />
      <Table head={[t('gridBattery.month'), t('gridBattery.trade')]} rows={values.map((v, i) => [names[i]!, eur(v)])} />
    </>
  ); // prettier-ignore
}

/** After the price, the connection changes the result most: all of them for the same battery, each to be chosen. */
function Connections({ battery }: { battery: Battery }) {
  const { t, num, lang } = useWords();
  const choice = useChoice();
  const s = settings(battery.defaults, choice);
  const rows = [...new Set(battery.cases.map((c) => c.grid))].map((grid) => ({ grid, ...result(battery.cases, { hours: choice.hours, grid }, s) }));
  const most = Math.max(1, ...rows.map((r) => Math.abs(r.years[0]!.net)));
  return (
    <>
      <h3 className={css.h3}>{t('gridBattery.each')}</h3>
      <div role="group" aria-label={t('gridBattery.each')} className={css.each}>
        {rows.map(({ grid, years, payback }) => (
          <button key={grid} type="button" aria-pressed={grid === choice.grid} onClick={() => choose({ grid })}>
            <span>{t(`gridBattery.grids.${grid}`)}</span>
            <strong>{t('gridBattery.eur', { v: num(years[0]!.net) })}</strong>
            <i aria-hidden="true" data-loss={years[0]!.net < 0 || undefined} style={{ width: `${(100 * Math.abs(years[0]!.net)) / most}%` }} />
            <small>{payback === null ? t('gridBattery.eachNever') : t('gridBattery.eachBack', { v: t('gridBattery.years', { v: tenths(payback, lang) }) })}</small>
          </button>
        ))}
      </div>
      <p className={css.note}>{t('gridBattery.eachNote', { v: num(s.future_income) })}</p>
    </>
  ); // prettier-ignore
}
