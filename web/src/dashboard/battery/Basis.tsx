// What the numbers stand on, and what they leave out.
import { Attribution } from '../../components/Attribution';
import { locale } from '../../format';
import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { caseOf, RULES, settings, useChoice, type Battery } from './data';
import { Known } from './Known';
import { Least } from './Least';
import { SolarBasis } from './Panels';
import { useSun } from './solar';

export function Basis() {
  const sun = useSun();
  return sun ? <SolarBasis answer={sun} /> : <Known>{(b) => <How battery={b} />}</Known>;
}

function How({ battery: b }: { battery: Battery }) {
  const { t, num, lang } = useWords();
  const choice = useChoice();
  const { size } = settings(b.defaults, choice);
  // the short month: a whole one would need its case in Slovenian
  const format = new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeZone: 'UTC' });
  const day = (text: string) => format.format(Date.parse(text));
  const later = caseOf(b.cases, choice.hours, choice.grid, 4)!;
  const limits = caseOf(b.cases, choice.hours, choice.grid)!.limits ?? later.limits;
  return (
    <div className={css.basis}>
      <section>
        <h3>{t('gridBattery.stands')}</h3>
        <ul>
          <li>{t('gridBattery.how.prices', { a: day(b.first_day), b: day(b.last_day), n: num(b.days) })}</li>
          {b.missing.length > 0 && <li>{t('gridBattery.how.missing', { days: b.missing.map(day).join(', ') })}</li>}
          <li>{t('gridBattery.how.rules', { since: day(b.rules_since), year: b.prices_of })} <a href={RULES} target="_blank" rel="noreferrer">{t('gridBattery.how.act')}</a></li>
          <li>{t('gridBattery.how.plan')}</li>
          <li>{t('gridBattery.how.battery', { trip: num(100 * b.battery.round_trip), cycles: num(b.battery.cycles_a_day) })}</li>
          {limits && <li>{t('gridBattery.how.limits', { kw: limits.map((v) => num((v * size) / choice.hours)).join(', ') })}</li>}
          <Least first={b.first_year} share={b.battery.smallest_power} later={b.later} />
          <li>{t('gridBattery.how.group')}</li>
          <li>{t('gridBattery.how.free')}</li>
        </ul>
      </section>
      <section>
        <h3>{t('gridBattery.without')}</h3>
        <ul>{(['years', 'reduced', 'fees', 'money', 'market', 'place'] as const).map((k) => <li key={k}>{t(`gridBattery.not.${k}`)}</li>)}</ul>
        <p><b>{t('gridBattery.noAdvice')}</b></p>
      </section>
      <Attribution credits={b.attribution} />
    </div>
  ); // prettier-ignore
}
