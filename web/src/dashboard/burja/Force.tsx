// How hard the wind pushes: calculated by one formula, not measured, and said so.
import { useState } from 'react';

import { KMH } from '../../format';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import css from './burja.module.css';
import { gustsOf, useStorms } from './data';
import { asWeight, force, kmh, lean, THINGS, WEIGHT, type Thing } from './wind';

export function Force() {
  const { t, num } = useWords();
  const [v, setV] = useState(90);
  const ms = v / KMH;
  const gusts = gustsOf(useStorms().data?.storms ?? []);
  const marks = [{ key: 'usual', v: 50 }, ...(gusts ? [{ key: 'storm', v: Math.round(kmh(gusts.middle)) }, { key: 'strongest', v: Math.round(kmh(gusts.most)) }] : [])];
  return (
    <>
      <p className={shared.lead}>{t('burja.force.lead')}</p>
      <label className={shared.slider}>
        <span>{t('burja.force.wind')}</span>
        <output>{t('burja.kmh', { v: num(v) })}</output>
        <input type="range" min={0} max={160} step={1} value={v} onChange={(e) => setV(Number(e.target.value))} aria-label={t('burja.force.wind')} aria-valuetext={t('burja.kmh', { v: num(v) })} />
      </label>
      <div className={shared.chips} style={{ marginTop: 10 }}>
        {marks.map((m) => (
          <button key={m.key} type="button" aria-pressed={v === m.v} onClick={() => setV(m.v)}>
            {t(`burja.force.${m.key}`, { v: num(m.v) })}
          </button>
        ))}
      </div>
      <div className={css.try}>
        {(['person', 'umbrella', 'lorry'] as const).map((k) => {
          const push = force(k, ms);
          const kg = asWeight(push);
          const step = push > 1000 ? 100 : 10;
          return (
            <section key={k} className={css.thing}>
              <Drawing thing={k} ms={ms} />
              <h4>{t(`burja.force.${k}`)}</h4>
              <strong>{t('burja.force.kg', { v: num(kg < 10 ? kg : Math.round(kg / (kg > 200 ? 10 : 1)) * (kg > 200 ? 10 : 1), kg < 10 ? 1 : 0) })}</strong>
              <p>{t(`burja.force.${k}Text`, { n: num(Math.round(push / step) * step), lean: num(lean(ms)), weight: num(WEIGHT), area: num(THINGS[k].area, 1) })}</p>
            </section>
          );
        })}
      </div>
      <div className={shared.notes}>
        <p>
          <strong>{t('burja.force.calculated')}</strong> {t('burja.force.how')}
        </p>
        <details>
          <summary>{t('burja.more')}</summary>
          <p>{t('burja.force.values', { person: num(THINGS.person.area, 1), umbrella: num(THINGS.umbrella.area, 1), lorry: num(THINGS.lorry.area) })}</p>
          <p>{t('burja.force.limits')}</p>
        </details>
      </div>
    </>
  );
}

function Drawing({ thing, ms }: { thing: Thing; ms: number }) {
  // the arrow is as long as the force, each thing on its own scale: full at 160 km/h
  const long = 86 * (force(thing, ms) / force(thing, 160 / KMH));
  const tilt = lean(ms);
  return (
    <svg viewBox="0 0 260 170" aria-hidden="true">
      <path d="M8 160H252" className={css.ground} />
      {long > 1 && <path className={css.arrow} transform="translate(250 84)" d={`M0 -6H${-long}V-14L${-long - 14} 0L${-long} 14V6H0Z`} />}
      {thing === 'lorry' ? (
        <g>
          <rect x="14" y="62" width="104" height="76" className={css.body} />
          <path d="M22 138h88M66 62v76" className={css.ground} />
          <circle cx="32" cy="148" r="12" className={css.head} />
          <circle cx="100" cy="148" r="12" className={css.head} />
        </g>
      ) : (
        <g transform={thing === 'person' ? `rotate(${Math.min(60, tilt)} 78 158)` : 'translate(40 0)'}>
          <circle cx="78" cy="58" r="12" className={css.head} />
          <path d={`M78 78V118M78 118L66 156M78 118L90 156${thing === 'person' ? 'M78 86L64 108M78 86L94 106' : 'M78 86L64 84L54 76'}`} className={css.ink} />
          {thing === 'umbrella' && (
            <g>
              <path d="M54 76H2" className={css.ground} />
              <path d="M10 32A42 44 0 0 0 10 120Z" className={css.cloth} />
            </g>
          )}
        </g>
      )}
    </svg>
  );
}
