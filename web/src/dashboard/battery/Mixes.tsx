// What works: each size of the panels against each size of the battery, by the payback or by what is left.
import { useRef, useState, type KeyboardEvent } from 'react';

import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { choose, useChoice } from './data';
import { axis, sameMoney, type Mix, type Reckoned, type SolarInputs } from './solar';
import { near, tenths } from './tenths';

const KWH = [250, 500, 1000, 2000, 3000, 5000];
const KW = [0, 100, 500, 1000, 2000, 3000];

export function Mixes({ money, s }: { money: Reckoned; s: SolarInputs }) {
  const { t, num, lang } = useWords();
  const { sun, hours } = useChoice();
  const [by, setBy] = useState<'payback' | 'left'>('payback');
  const table = useRef<HTMLTableElement>(null);
  const [across, up] = [axis(KWH, s.size), axis(KW, s.solar_size).reverse()];
  const cells = up.map((kw) => across.map((kwh): Mix => ({ kwh, kw, sum: money.one(kwh, kw) })));
  const all = cells.flat();
  // the stronger the colour, the better, in both; what is left differs so much with the size that its root is shown
  const worth = ({ sum }: Mix) => (by === 'payback' ? (sum.payback === null ? null : -sum.payback) : sum.left < 0 ? null : Math.sqrt(sum.left));
  const known = all.map(worth).filter((v) => v !== null);
  const [least, most] = [Math.min(...known), Math.max(...known)];
  const shade = (v: number) => 6 + (most > least ? (v - least) / (most - least) : 1) * 46;

  const eur = (v: number) => t('gridBattery.eur', { v: num(near(v)) });
  const back = ({ sum }: Mix) => (sum.payback === null ? t('gridBattery.eachNever') : t('gridBattery.eachBack', { v: t('gridBattery.years', { v: tenths(sum.payback, lang) }) }));
  // the same inside a sentence, after its subject
  const pays = ({ sum }: Mix) => (sum.payback === null ? t('gridBattery.solar.paysNever') : t('gridBattery.solar.pays', { v: t('gridBattery.years', { v: tenths(sum.payback, lang) }) }));
  const named = ({ kwh, kw }: Mix) => t(kw < 5 ? 'gridBattery.solar.onlyKwh' : kwh < 5 ? 'gridBattery.solar.onlyKw' : 'gridBattery.solar.mix', { kwh: num(near(kwh, 10)), kw: num(near(kw, 10)) });
  const chosen = all.find((m) => m.kwh === s.size && m.kw === s.solar_size)!;
  const other = sameMoney(money, s);
  const better = other && other.sum.left > chosen.sum.left + 0.01 * chosen.sum.investment ? other : null;
  const quickest = all.filter((m) => m.sum.payback !== null).reduce<Mix | null>((a, m) => (!a || m.sum.payback! < a.sum.payback! ? m : a), null);

  const take = ({ kwh, kw }: Mix) => choose({ sun: { ...sun, size: kwh, solar_size: kw } });
  // one stop of the tab key for the whole map, the arrows inside it
  const move = (e: KeyboardEvent, r: number, c: number) => {
    const by = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
    if (!by) return;
    e.preventDefault();
    table.current?.querySelectorAll('tbody tr')[r + by[0]!]?.querySelectorAll('button')[c + by[1]!]?.focus();
  };
  return (
    <section className={css.mixes}>
      <h3>{t('gridBattery.solar.works')}</h3>
      <div role="group" aria-label={t('gridBattery.solar.show')} className={css.days}>
        {(['payback', 'left'] as const).map((k) => <button key={k} type="button" aria-pressed={by === k} onClick={() => setBy(k)}>{t(`gridBattery.solar.by.${k}`, { n: chosen.sum.nets.length })}</button>)}
      </div>
      <table ref={table}>
        <caption>{t(`gridBattery.solar.caption.${by}`)}</caption>
        <thead>
          <tr>
            <th scope="col">{t('gridBattery.solar.corner')}</th>
            {across.map((kwh) => <th key={kwh} scope="col" data-on={kwh === s.size || undefined}>{num(kwh)}</th>)}
          </tr>
        </thead>
        <tbody>
          {cells.map((row, r) => (
            <tr key={up[r]}>
              <th scope="row" data-on={up[r] === s.solar_size || undefined}>{num(up[r]!)}</th>
              {row.map((m, c) => {
                const v = worth(m);
                return (
                  <td key={m.kwh}>
                    <button
                      type="button" aria-pressed={m === chosen} tabIndex={m === chosen ? 0 : -1} aria-label={`${named(m)}: ${back(m)}, ${t('gridBattery.solar.leaves', { v: eur(m.sum.left) })}`} data-loss={v === null || undefined}
                      style={v === null ? undefined : { background: `color-mix(in srgb, var(--accent) ${shade(v)}%, var(--panel-solid))` }} onClick={() => take(m)} onKeyDown={(e) => move(e, r, c)}
                    >
                      {by === 'left' ? num(m.sum.left / 1000) : m.sum.payback === null ? '–' : tenths(m.sum.payback, lang)}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <ul className={css.key}>
        <li><i className={css.scale} />{t('gridBattery.solar.stronger')}</li>
        <li><i className={css.here} />{t('gridBattery.solar.here')}</li>
        {all.some((m) => worth(m) === null) && <li><i className={css.lossKey} />{t(`gridBattery.solar.lossKey.${by}`)}</li>}
      </ul>
      <p className={css.other} aria-live="polite">
        {better
          ? t('gridBattery.solar.better', { money: eur(chosen.sum.investment), mix: named(better), more: eur(better.sum.left - chosen.sum.left), pays: pays(better) })
          : t('gridBattery.solar.noBetter', { money: eur(chosen.sum.investment) })}
        {better && better.kwh > s.size * 1.02 && ` ${t('gridBattery.solar.bigger', { kw: num(near(better.kwh / hours, 10)) })}`}
      </p>
      <p className={css.note}>
        {quickest && `${t('gridBattery.solar.quickest', { mix: named(quickest), back: back(quickest) })} `}
        {t('gridBattery.solar.grows')}
      </p>
    </section>
  ); // prettier-ignore
}
