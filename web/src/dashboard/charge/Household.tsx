// The network charge of a home, under the old rules and in each year of the new ones.
import { useState } from 'react';

import { Answer } from '../../components/states';
import { useWords } from '../radiation/words';
import css from './charge.module.css';
import { before, bill, CAR, HOMES, perKw, useCharge, type Charge, type Home } from './data';
import { Pick } from './Pick';

export function Household() {
  const query = useCharge();
  return <Answer query={query}>{(d) => <Homes charge={d} />}</Answer>;
}

const NAMES = Object.keys(HOMES) as (keyof typeof HOMES)[];
const all = (b: { power: number; energy: number }) => b.power + b.energy;

function Homes({ charge }: { charge: Charge }) {
  const { t, num } = useWords();
  const [name, setName] = useState<keyof typeof HOMES | null>('house');
  const [home, setHome] = useState<Home>(HOMES.house);
  const change = (part: Partial<Home>) => {
    setHome({ ...home, ...part });
    setName(null);
  };
  const old = before(charge, home);
  const rows = [{ key: 'old', label: t('networkCharge.old'), ...old }, ...charge.billed.map(({ year }) => ({ key: String(year), label: String(year), ...bill(charge, year, home) }))];
  const most = Math.max(...rows.map(all));
  const last = charge.billed.at(-1)!.year;
  const more = Math.round(all(rows.at(-1)!)) - Math.round(all(old));
  const at = (hour: number) => all(bill(charge, last, { ...home, car: hour }));
  const kwh = charge.billed.at(-1)!.months[0]!.prices;
  const slider = (label: string, value: number, text: string, range: [number, number, number], set: (v: number) => void) => (
    <label>
      {label} <b>{text}</b>
      <input type="range" min={range[0]} max={range[1]} step={range[2]} value={value} aria-valuetext={text} onChange={(e) => set(Number(e.target.value))} />
    </label>
  );
  return (
    <>
      <Pick
        label={t('networkCharge.home')} value={name} options={NAMES.map((n) => [n, t(`networkCharge.homes.${n}`)] as const)}
        onPick={(n) => {
          setName(n);
          setHome(HOMES[n]);
        }}
      />
      <p className={css.result} aria-live="polite">{t(more > 0 ? 'networkCharge.paysMore' : more < 0 ? 'networkCharge.paysLess' : 'networkCharge.paysSame', { year: last, v: num(Math.abs(more)) })}</p>
      <dl className={css.bills}>
        {rows.map((r) => (
          <div key={r.key}>
            <dt>{r.label}</dt>
            <dd>
              <span className={css.bar} aria-hidden="true">
                <i style={{ width: `${(82 * r.power) / most}%` }} />
                <i style={{ width: `${(82 * r.energy) / most}%` }} />
              </span>
              <strong>{t('networkCharge.eur', { v: num(all(r)) })}</strong>
            </dd>
          </div>
        ))}
      </dl>
      <ul className={css.key}>
        <li><i className={css.kw} />{t('networkCharge.forPower')}</li>
        <li><i className={css.kwh} />{t('networkCharge.forEnergy')}</li>
      </ul>
      <p className={css.note}>{t('networkCharge.only')}</p>
      <p className={css.note}>{t('networkCharge.cheap2025')}</p>
      <div className={css.sliders}>
        {slider(t('networkCharge.kwhYear'), home.base, t('networkCharge.kwh', { v: num(home.base) }), [500, 12000, 100], (base) => change({ base }))}
        {slider(t('networkCharge.heatYear'), home.heat, t('networkCharge.kwh', { v: num(home.heat) }), [0, 12000, 100], (heat) => change({ heat }))}
        {slider(t('networkCharge.peak'), home.power, t('networkCharge.kw', { v: num(home.power, 1) }), [2, 17, 0.1], (power) => change({ power }))}
        {slider(t('networkCharge.fuse'), home.fuse, t('networkCharge.kw', { v: num(home.fuse) }), [3, 17, 1], (fuse) => change({ fuse }))}
        {home.car !== null && slider(t('networkCharge.carAt'), home.car, t('networkCharge.fromTo', { a: home.car, b: (home.car + CAR.hours) % 24 }), [0, 23, 1], (car) => change({ car }))}
      </div>
      <div className={css.checks}>
        <label><input type="checkbox" checked={home.sun} onChange={(e) => change({ sun: e.target.checked })} /> {t('networkCharge.hasSun')}</label>
        <label><input type="checkbox" checked={home.car !== null} onChange={(e) => change({ car: e.target.checked ? 17 : null })} /> {t('networkCharge.hasCar')}</label>
      </div>
      {home.car !== null && <p>{t('networkCharge.carTip', { year: last, evening: num(at(17)), night: num(at(0)) })}</p>}
      <p>{t('networkCharge.lever', { year: last, kw: num(perKw(charge, last)), kwh: num(1000 * (kwh[0]!.kwh - kwh[2]!.kwh)) })}</p>
      <details className={css.more}>
        <summary>{t('networkCharge.assumed')}</summary>
        <ul>{(['shape', 'heating', 'sun', 'car', 'power', 'fuse', 'over', 'days', 'known'] as const).map((k) => <li key={k}>{t(`networkCharge.assume.${k}`)}</li>)}</ul>
      </details>
    </>
  ); // prettier-ignore
}
