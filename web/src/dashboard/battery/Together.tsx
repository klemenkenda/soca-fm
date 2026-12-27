// A battery with a solar plant (D-230): the answer first, the four steps side by side, what works, and the sliders.
import { ApiError } from '../../api/client';
import { Answer } from '../../components/states';
import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { Connection } from './Connection';
import { choose, FIELD, START, useChoice, type Code } from './data';
import { Drawn } from './Drawn';
import { Field } from './Field';
import { Mixes } from './Mixes';
import { LEAST_KWH, MOST_KWH, reckon, solarSettings, STEPS, useSolar, type Reckoned, type Solar, type SolarCode, type SolarInputs, type Step, type Sum } from './solar';
import { near, tenths } from './tenths';

export function Switch() {
  const { t } = useWords();
  const { solar } = useChoice();
  return (
    <div role="group" aria-label={t('gridBattery.solar.switch')} className={`${css.days} ${css.switch}`}>
      {[false, true].map((on) => <button key={String(on)} type="button" aria-pressed={solar === on} onClick={() => choose({ solar: on })}>{t(on ? 'gridBattery.solar.with' : 'gridBattery.solar.without')}</button>)}
    </div>
  ); // prettier-ignore
}

export function Together() {
  const { t, num } = useWords();
  const query = useSolar();
  if (query.error instanceof ApiError && query.error.status === 404) return <p>{t('gridBattery.solar.notYet')}</p>;
  return <Answer query={query}>{(a) => (a.whole_year && a.cases.length > 0 ? <Page answer={a} /> : <p>{t('gridBattery.solar.noYear', { n: num(a.missing.length) })}</p>)}</Answer>;
}

function Page({ answer }: { answer: Solar }) {
  const choice = useChoice();
  const s = solarSettings(answer.defaults, choice.sun);
  const money = reckon(answer, choice, s);
  return (
    <div className={css.together}>
      <Steps answer={answer} money={money} s={s} />
      <div className={css.mixing}>
        <Mixes money={money} s={s} />
        <Sliders answer={answer} s={s} />
      </div>
    </div>
  );
}

const BOTH = 'one' satisfies Step;

function Steps({ answer, money, s }: { answer: Solar; money: Reckoned; s: SolarInputs }) {
  const { t, num, lang } = useWords();
  const choice = useChoice();
  const all = money.steps(s.size, s.solar_size);
  const shown = STEPS.filter((k) => s.solar_size > 0 || k === 'battery');
  const eur = (v: number, to?: number) => t('gridBattery.eur', { v: num(near(v, to)) });
  const back = (r: Sum) => (r.payback === null ? t('gridBattery.never') : t('gridBattery.years', { v: tenths(r.payback, lang) }));
  const name = (k: Step) => t(`gridBattery.solar.step.${k}`);
  const n = all.one.nets.length;
  const paid = shown.filter((k) => all[k].payback !== null);
  const soonest = paid.length > 0 ? paid.reduce((a, k) => (all[k].payback! < all[a].payback! ? k : a)) : null;
  const most = shown.reduce((a, k) => (all[k].left > all[a].left ? k : a));
  const one = all[BOTH];

  const added = one.left - all.battery.left;
  // the difference of the two numbers as they are written, so that a reader who subtracts gets the same
  const later = one.payback === null || all.battery.payback === null ? null : (Math.round(one.payback * 10) - Math.round(all.battery.payback * 10)) / 10;
  const pace = later === null ? 'unknown' : Math.abs(later) < 0.05 ? 'same' : later > 0 ? 'later' : 'sooner';
  const gain = one.nets[0]! - all.own.nets[0]!;
  const life = Math.max(1, Math.round(s.lifetime));
  const again = one.payback !== null && one.sums.some((v, y) => y >= one.payback! && v < 0);

  const [battery, sun] = (['future_income', 'solar_future_income'] as const).map((code) => answer.defaults.find((d) => d.code === code)!) as [Solar['defaults'][number], Solar['defaults'][number]];
  const [low, high] = (['low', 'high'] as const).map((end) => reckon(answer, choice, { ...s, future_income: battery[end], solar_future_income: sun[end] }).one(s.size, s.solar_size)) as [Sum, Sum];
  const last = { n, most: name(most), left: eur(all[most].left) };
  return (
    <>
      <p className={css.verdict} aria-live="polite">
        {soonest === null
          ? t('gridBattery.solar.noneBack', { n })
          : soonest === most
            ? t('gridBattery.solar.sameBest', { ...last, v: back(all[soonest]) })
            : t('gridBattery.solar.best', { ...last, soonest: name(soonest), v: back(all[soonest]) })}{' '}
        {s.solar_size > 0
          ? `${t(added >= 0 ? 'gridBattery.solar.addsMore' : 'gridBattery.solar.addsLess', { kw: num(s.solar_size), v: eur(Math.abs(added)) })}${t(`gridBattery.solar.pace.${pace}`, { v: tenths(Math.abs(later ?? 0), lang) })}`
          : t('gridBattery.solar.noPanels')}
      </p>
      <p className={css.note}>
        {t('gridBattery.solar.rests')}{' '}
        {s.solar_size > 0 && choice.sun.solar_price === undefined && `${t('gridBattery.solar.ourPrice', { v: num(s.solar_price) })} `}
        <b>{t('gridBattery.noAdvice')}</b>
      </p>
      <h3>{t('gridBattery.solar.steps', { kwh: num(s.size), kw: num(s.solar_size) })}</h3>
      <ol className={css.four}>
        {shown.map((k) => (
          <li key={k} data-both={k === BOTH || undefined}>
            <Drawn step={k} />
            <h4>{name(k)}</h4>
            <p className={css.badges}>
              {k === soonest && <b>{t('gridBattery.solar.soonest')}</b>}
              {k === most && <b data-most>{t('gridBattery.solar.most')}</b>}
            </p>
            <dl>
              <div><dt>{t('gridBattery.solar.row.payback')}</dt><dd>{back(all[k])}</dd></div>
              <div><dt>{t('gridBattery.solar.row.left', { n })}</dt><dd>{eur(all[k].left)}</dd></div>
              <div><dt>{t('gridBattery.solar.row.investment')}</dt><dd>{eur(all[k].investment)}</dd></div>
              <div><dt>{t('gridBattery.solar.row.rate')}</dt><dd>{all[k].rate === null ? t('gridBattery.none') : t('gridBattery.percent', { v: tenths(all[k].rate!, lang) })}</dd></div>
            </dl>
          </li>
        ))}
      </ol>
      <p className={css.note}>
        {s.solar_size > 0 && gain >= 50 && `${t('gridBattery.solar.gain', { v: eur(gain, 100) })} `}
        {n > life && `${t('gridBattery.solar.second', { life, v: eur(s.size * s.battery_price) })} `}
        {again && t('gridBattery.solar.again')}
      </p>
      <p className={css.note}>
        {t('gridBattery.solar.range', { a: battery.low, b: battery.high, c: sun.low, d: sun.high, best: back(high), worst: back(low), most: eur(high.left), least: eur(low.left) })}
      </p>
    </>
  ); // prettier-ignore
}

const FIRST: readonly SolarCode[] = ['solar_size', 'solar_price', 'size', 'battery_price', 'solar_future_income', 'future_income'];
const REST: readonly SolarCode[] = ['connection', 'solar_connection', 'subsidy', 'lifetime', 'solar_lifetime', 'capacity_loss', 'solar_loss', 'maintenance', 'solar_maintenance', 'fixed_costs', 'fees'];
const STEP: Record<SolarCode, number> = {
  size: 50, battery_price: 1, connection: 1, subsidy: 5, lifetime: 1, maintenance: 0.5, fixed_costs: 100, fees: 1, capacity_loss: 0.5, future_income: 5,
  solar_size: 10, solar_price: 10, solar_connection: 5, solar_maintenance: 0.5, solar_lifetime: 1, solar_loss: 0.1, solar_future_income: 5,
}; // prettier-ignore
const WIDE: Record<SolarCode, readonly [number, number]> = {
  ...(FIELD satisfies Record<Code, readonly [number, number]>), size: [LEAST_KWH, MOST_KWH],
  solar_size: [0, 10_000], solar_price: [0, 5000], solar_connection: [0, 1000], solar_maintenance: [0, 20], solar_lifetime: [1, 40], solar_loss: [0, 10], solar_future_income: [0, 100],
}; // prettier-ignore

function Sliders({ answer, s }: { answer: Solar; s: SolarInputs }) {
  const { t, lang } = useWords();
  const { sun, hours, grid } = useChoice();
  const field = (code: SolarCode) => {
    const d = answer.defaults.find((x) => x.code === code)!;
    return (
      <Field
        key={code} label={t([`gridBattery.solar.input.${code}`, `gridBattery.input.${code}`])} unit={t([`gridBattery.solar.unit.${code}`, `gridBattery.unit.${code}`])} value={s[code]} step={STEP[code]}
        slider={[d.low, d.high]} field={WIDE[code]} estimate={d.estimate} note={lang === 'sl' ? d.basis_sl : d.basis_en} onChange={(v) => choose({ sun: { ...sun, [code]: v } })}
      />
    ); // prettier-ignore
  };
  const changed = Object.keys(sun).length > 0 || hours !== START.hours || grid !== START.grid;
  return (
    <form className={css.form} onSubmit={(e) => e.preventDefault()}>
      <h3>{t('gridBattery.solar.sliders')}</h3>
      {FIRST.map(field)}
      <details>
        <summary>{t('gridBattery.solar.more')}</summary>
        <Connection cases={answer.cases} size={s.size} />
        {REST.map(field)}
      </details>
      <button type="button" className={css.reset} disabled={!changed} onClick={() => choose({ sun: {}, hours: START.hours, grid: START.grid })}>{t('gridBattery.reset')}</button>
    </form>
  ); // prettier-ignore
}
