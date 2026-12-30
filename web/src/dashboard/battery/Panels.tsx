// With panels: their income by month, and what the numbers stand on.
import { Attribution } from '../../components/Attribution';
import { locale } from '../../format';
import { Table } from '../buoy/parts';
import { useWords } from '../radiation/words';
import { Bars } from './Bars';
import css from './battery.module.css';
import { RULES, useChoice } from './data';
import { Least } from './Least';
import { solarSettings, type Solar } from './solar';

const mean = ({ panels: p }: Solar) => (1000 * p.sold) / (p.yield_kwh - p.cut_kwh);

export function PanelMonths({ answer }: { answer: Solar }) {
  const { t, num, month } = useWords();
  const { sun } = useChoice();
  const kw = solarSettings(answer.defaults, sun).solar_size;
  const { panels } = answer;
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  const values = Array.from({ length: 12 }, (_, i) => (panels.months.find((m) => m.month === i + 1)?.income ?? 0) * kw);
  return (
    <>
      <Bars values={values} label={t('gridBattery.solar.monthsLabel')} whole={t('gridBattery.solar.whole', { v: eur(panels.sold * kw), kw: num(kw) })} />
      <p className={css.note}>{t('gridBattery.solar.monthsNote')}</p>
      <p>{t('gridBattery.solar.price', { sold: num(mean(answer)), mean: num(panels.mean_price), cut: num((100 * panels.cut_kwh) / panels.yield_kwh) })}</p>
      <Table head={[t('gridBattery.month'), t('gridBattery.solar.sold')]} rows={values.map((v, i) => [month(Date.UTC(2026, i, 15)), eur(v)])} />
    </>
  ); // prettier-ignore
}

export function SolarBasis({ answer: a }: { answer: Solar }) {
  const { t, num, lang } = useWords();
  const format = new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeZone: 'UTC' });
  const day = (text: string) => format.format(Date.parse(text));
  const two = (v: number) => v.toLocaleString(locale(lang), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const { proof } = a;
  return (
    <div className={css.basis}>
      <section>
        <h3>{t('gridBattery.stands')}</h3>
        <ul>
          <li>{t('gridBattery.solar.how.year', { a: day(a.first_day), b: day(a.last_day), n: num(a.days), station: a.station.name })}</li>
          {a.missing.length > 0 && <li>{t('gridBattery.solar.how.missing', { days: a.missing.map(day).join(', ') })}</li>}
          <li>{t('gridBattery.solar.how.panels', { tilt: num(a.assumed.tilt), kept: num(100 * a.assumed.kept), kwh: num(a.panels.yield_kwh) })}</li>
          <li>{t('gridBattery.solar.how.sun')}</li>
          <li>{t('gridBattery.how.battery', { trip: num(100 * a.assumed.round_trip), cycles: num(a.assumed.cycles_a_day) })}</li>
          <li>{t('gridBattery.solar.how.shared')}</li>
          <li>{t('gridBattery.how.rules', { since: day(a.rules_since), year: a.prices_of })} <a href={RULES} target="_blank" rel="noreferrer">{t('gridBattery.how.act')}</a></li>
          <Least first={a.first_year} share={a.assumed.smallest_power} later={a.later} />
          <li>{t('gridBattery.solar.how.line', { between: two(proof.between), direct: two(proof.direct), off: num((100 * Math.abs(proof.between - proof.direct)) / Math.abs(proof.direct), 1) })}</li>
        </ul>
      </section>
      <section>
        <h3>{t('gridBattery.solar.open')}</h3>
        <ul>{a.open.map((o) => <li key={o.code}>{lang === 'sl' ? o.sl : o.en}</li>)}</ul>
      </section>
      <section>
        <h3>{t('gridBattery.without')}</h3>
        <ul>
          {(['noon', 'years', 'own', 'money'] as const).map((k) => <li key={k}>{t(`gridBattery.solar.not.${k}`)}</li>)}
          {(['reduced', 'fees', 'place'] as const).map((k) => <li key={k}>{t(`gridBattery.not.${k}`)}</li>)}
        </ul>
        <p><b>{t('gridBattery.noAdvice')}</b></p>
      </section>
      <Attribution credits={a.attribution} />
    </div>
  ); // prettier-ignore
}
