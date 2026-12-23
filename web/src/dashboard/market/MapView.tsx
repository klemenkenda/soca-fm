// Slovenia by municipality: what flats or houses were sold for, or what an amount buys there.
import { useEffect, useMemo, useState } from 'react';

import { useMapBase } from '../../api/queries';
import { HEIGHT, pathOf, WIDTH } from '../../components/overview/geo';
import board from '../dashboard.module.css';
import { AREAS, areaFor, choose, classOf, EDGES, indexOf, isRough, pricesOf, salesOf, useChoice, whyNone, type Kind, type Property } from './data';
import css from './market.module.css';
import { useWords } from './words';

const colour = (i: number) => `var(--seq-${i + 1})`;
const START = 150_000;

export function KindSwitch({ kind }: { kind: Kind }) {
  const { t } = useWords();
  return (
    <div className={board.segment} role="group" aria-label={t('market.kind')}>
      {(['flat', 'house'] as const).map((k) => (
        <button key={k} type="button" aria-pressed={kind === k} onClick={() => choose({ kind: k })}>
          {t(`market.${k}s`)}
        </button>
      ))}
    </div>
  );
}

function YearSlider({ property, index }: { property: Property; index: number }) {
  const { t } = useWords();
  const [playing, setPlaying] = useState(false);
  const { years } = property;
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      if (index + 1 < years.length) choose({ year: years[index + 1]! });
      if (index + 2 >= years.length) setPlaying(false);
    }, 900);
    return () => clearTimeout(timer);
  }, [playing, index, years]);
  if (years.length < 2) return null;
  const play = () => {
    if (!playing && index === years.length - 1) choose({ year: years[0]! });
    setPlaying(!playing);
  };
  return (
    <div className={css.years}>
      <button type="button" className={css.play} onClick={play}>
        {t(playing ? 'market.pause' : 'market.play')}
      </button>
      <span>{years[0]}</span>
      <input
        type="range" min={0} max={years.length - 1} value={index} aria-label={t('market.year')} aria-valuetext={String(years[index])}
        onChange={(e) => {
          setPlaying(false);
          choose({ year: years[Number(e.target.value)]! });
        }}
      />
      <span>{years.at(-1)}</span>
    </div>
  ); // prettier-ignore
}

export function MapView({ property }: { property: Property }) {
  const { t, price, eur, num, sold, date } = useWords();
  const { kind, place, year, amount } = useChoice();
  const base = useMapBase().data;
  const [over, setOver] = useState<number | null>(null);
  const index = indexOf(property, year);
  const byId = useMemo(() => new Map(property.places.map((p) => [p.entity_id, p])), [property]);
  const outlines = useMemo(() => (base?.municipalities ?? []).map((m) => ({ id: m.entity_id, name: m.name, d: pathOf(m.geometry) })), [base]);

  const fill = (id: number) => {
    const p = byId.get(id);
    if (!p) return 'url(#market-unknown)';
    const v = pricesOf(p, kind)[index];
    const why = whyNone(v, salesOf(p, kind)[index]);
    if (v == null) return why === 'none' ? 'var(--chip)' : `url(#market-${why})`;
    if (amount === null) return colour(classOf(v, EDGES[kind]));
    if (kind === 'flat') return colour(classOf(areaFor(amount, v), AREAS));
    return colour(v <= amount ? 4 : 0);
  };

  const unknown = property.places.some((p) => whyNone(pricesOf(p, kind)[index], salesOf(p, kind)[index]) === 'unknown');
  const here = place === null ? null : byId.get(place);
  const shown = here ?? property.country;
  const value = shown && pricesOf(shown, kind)[index];
  const count = shown && salesOf(shown, kind)[index];
  const whole = property.country && pricesOf(property.country, kind)[index];
  const pointed = over === null ? undefined : byId.get(over);
  const edges = kind === 'flat' && amount !== null ? AREAS : EDGES[kind];
  const label = (e: number) => num(kind === 'house' ? e / 1000 : e);

  return (
    <>
      <div className={css.controls}>
        <KindSwitch kind={kind} />
        <div className={board.segment} role="group" aria-label={t('market.shows')}>
          <button type="button" aria-pressed={amount === null} onClick={() => choose({ amount: null })}>
            {t('market.byPrice')}
          </button>
          <button type="button" aria-pressed={amount !== null} onClick={() => choose({ amount: amount ?? START })}>
            {t('market.byAmount')}
          </button>
        </div>
        <label className={css.pick}>
          <span>{t('market.place')}</span>
          <select value={here ? here.entity_id : ''} onChange={(e) => choose({ place: e.target.value ? Number(e.target.value) : null })}>
            <option value="">{t('market.country')}</option>
            {property.places.map((p) => (
              <option key={p.entity_id} value={p.entity_id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {amount !== null && (
        <label className={css.amount}>
          <span>{t('market.amount')}</span>
          <input type="range" min={30_000} max={600_000} step={10_000} value={amount} aria-valuetext={eur(amount)} onChange={(e) => choose({ amount: Number(e.target.value) })} />
          <strong>{eur(amount)}</strong>
        </label>
      )}
      <div className={css.scene}>
        <div>
          <p className={css.over} aria-hidden="true">
            {pointed ? (
              <>
                <strong>{pointed.name}</strong> {price(pricesOf(pointed, kind)[index], kind)} · {t(`market.${kind}Sales`)}: {sold(salesOf(pointed, kind)[index])}
                {pricesOf(pointed, kind)[index] != null && isRough(salesOf(pointed, kind)[index]) && ` · ${t('market.rough')}`}
              </>
            ) : (
              t('market.point')
            )}
          </p>
          <svg className={css.map} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={t(`market.map.${amount === null ? kind : `${kind}Amount`}`, { year: property.years[index] })} onMouseLeave={() => setOver(null)}>
            <defs>
              <pattern id="market-few" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <rect width="9" height="9" fill="var(--chip)" />
                <rect width="2.6" height="9" fill="var(--line-strong)" />
              </pattern>
              <pattern id="market-unknown" width="8" height="8" patternUnits="userSpaceOnUse">
                <rect width="8" height="8" fill="var(--panel-solid)" />
                <circle cx="4" cy="4" r="1.5" fill="var(--dim)" />
              </pattern>
            </defs>
            {outlines.map((m) => (
              <path key={m.id} d={m.d} data-place={m.name} fill={fill(m.id)} onMouseEnter={() => setOver(m.id)} onClick={() => choose({ place: m.id === place ? null : m.id })} />
            ))}
            {outlines.filter((m) => m.id === place).map((m) => (
              <path key="chosen" d={m.d} className={css.chosen} />
            ))}
          </svg>
          <div className={css.legend}>
            {kind === 'house' && amount !== null ? (
              <>
                <span><i style={{ background: colour(4) }} />{t('market.within')}</span>
                <span><i style={{ background: colour(0) }} />{t('market.beyond')}</span>
              </>
            ) : (
              <div className={css.scale}>
                <p>{t(amount !== null ? 'market.scaleArea' : `market.scale.${kind}`)}</p>
                <div>
                  {[0, ...edges].map((e, i) => (
                    <span key={e}>
                      <i style={{ background: colour(i) }} />
                      {i ? label(e) : ''}
                    </span>
                  ))}
                </div>
              </div>
            )}
            <span><i className={css.hatch} />{t('market.fewSales')}</span>
            <span><i className={css.none} />{t('market.noSales')}</span>
            {unknown && <span><i className={css.unknown} />{t('market.unknown')}</span>}
          </div>
        </div>
        <section className={css.panel} aria-live="polite">
          <h3>{here ? here.name : t('market.country')}</h3>
          <p className={css.big}>{value == null ? t('market.noPrice') : price(value, kind)}</p>
          <p>{t(`market.${kind}Median`, { year: property.years[index] })}</p>
          <p className={css.count}>
            {t(`market.${kind}Sales`)}: <strong>{sold(count ?? undefined)}</strong>
          </p>
          {value != null && isRough(count ?? undefined) && <p className={css.rough}>{t('market.rough')}</p>}
          {value == null && count === '<5' && <p>{t('market.whyFew', { n: property.fewest })}</p>}
          {whyNone(value, count ?? undefined) === 'unknown' && <p>{t('market.whyUnknown')}</p>}
          {here && value != null && whole != null && <p>{t('market.beside', { v: price(whole, kind) })}</p>}
          {amount !== null && value != null && (
            <p className={css.buys}>
              {kind === 'flat'
                ? t('market.buysFlat', { amount: eur(amount), area: num(areaFor(amount, value)) })
                : t(value <= amount ? 'market.buysHouse' : 'market.buysNoHouse', { amount: eur(amount) })}
            </p>
          )}
          <p className={css.means}>{t(`market.means.${kind}`)}</p>
        </section>
      </div>
      <YearSlider property={property} index={index} />
      <p className={css.means}>
        {property.database && t('market.database', { date: date(property.database) })} {t('market.late')} {property.years.length > 1 && t('market.nominal')}
      </p>
      <p className={css.means}>{t('market.counted')}</p>
      <p className={css.means}>{t('market.checked')}</p>
    </>
  );
}
