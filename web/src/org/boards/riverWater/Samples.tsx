// What ARSO found in samples of the rivers here over the years: a few on some days of a year, and none of now.
import { useQueries } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import { Answer } from '../../../components/states';
import { formatLocalDay } from '../../../format';
import { placeName } from '../../../placeName';
import org from '../../org.module.css';
import floods from '../floods/floods.module.css';
import { entityQuery, riverOf, seriesOf, useSamples, type Entity, type Values } from './data';
import css from './riverWater.module.css';
import { said } from './useNow';

/** What the samples are looked through for, the most telling first. */
const LOOKED_FOR = ['river_nitrate', 'water_ammonium', 'water_orthophosphate', 'water_bod5', 'water_oxygen', 'water_ph', 'electrical_conductivity', 'sediment_concentration'];
const YEAR = 365.25 * 86_400_000;

export function Samples({ ids, river }: { ids: number[]; river: string | null }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [place, setPlace] = useState<number | null>(null);
  const [what, setWhat] = useState<string>(LOOKED_FOR[0]!);
  // the places on the same river first
  const all = useQueries({
    queries: ids.map((id) => ({ ...entityQuery(id), staleTime: Infinity, refetchInterval: false as const })),
    combine: (found) => found.flatMap((x) => (x.data ? [x.data] : [])),
  });
  const places = [...all].sort((a: Entity, b: Entity) => Number(riverOf(b) === river) - Number(riverOf(a) === river));
  const entity = places.find((e) => e.entity_id === place) ?? places[0];
  const there = entity ? LOOKED_FOR.flatMap((q) => seriesOf(entity, q) ?? []) : [];
  const series = there.find((s) => s.quantity === what) ?? there[0];
  const samples = useSamples(series?.series_id ?? null);
  if (!entity || !series) return null;
  return (
    <section className={org.card} aria-label={t('riverWater.samples.title')}>
      <h2>{t('riverWater.samples.title')}</h2>
      <p className={floods.lead}>{t('riverWater.samples.lead')}</p>
      <div className={css.choose}>
        <label>
          {t('riverWater.samples.place')}{' '}
          <select value={entity.entity_id} onChange={(e) => setPlace(Number(e.target.value))}>
            {places.map((e) => <option key={e.entity_id} value={e.entity_id}>{placeName(e.name, t)}</option>)}
          </select>
        </label>
        <label>
          {t('riverWater.samples.what')}{' '}
          <select value={series.quantity ?? ''} onChange={(e) => setWhat(e.target.value)}>
            {there.map((s) => <option key={s.series_id} value={s.quantity ?? ''}>{t(`riverWater.substance.${s.quantity}`)}</option>)}
          </select>
        </label>
      </div>
      <p className={org.quiet}>{t(`riverWater.found.${series.quantity}`)}</p>
      <Answer query={samples} isEmpty={(d) => d.ts.length === 0}>{(d) => <Dots data={d} unit={series.unit} />}</Answer>
      <p className={org.quiet}>
        {t('riverWater.samples.note')} <Link to={`/series/${series.series_id}`}>{t('riverWater.samples.more')}</Link>
      </p>
      <Attribution credits={entity.attribution} />
    </section>
  ); // prettier-ignore
}

function Dots({ data, unit }: { data: Values; unit: string | null | undefined }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const below = new Set(data.remarks?.below_detection ?? []);
  const points = data.ts.flatMap((ts, i) => (data.value[i] == null ? [] : [{ ts, t: Date.parse(ts), value: data.value[i]!, below: below.has(i) }]));
  if (points.length === 0) return null;
  const [first, last] = [new Date(points[0]!.t).getUTCFullYear(), new Date(points.at(-1)!.t).getUTCFullYear() + 1];
  const start = Date.UTC(first, 0, 1);
  const x = (at: number) => ((at - start) / (Date.UTC(last, 0, 1) - start)) * 100;
  const top = Math.max(...points.map((p) => p.value)) * 1.08 || 1;
  const newest = points.at(-1)!;
  const years = Array.from({ length: last - first }, (_, i) => first + i);
  const say = (p: (typeof points)[number]) => `${p.below ? t('riverWater.samples.below', { value: said(p.value, unit, 3, lang) }) : said(p.value, unit, 3, lang)}, ${formatLocalDay(p.ts, lang)}`;
  return (
    <figure className={css.samples}>
      <div className={css.dots} role="img" aria-label={t('riverWater.samples.of', { count: points.length, from: first, to: last - 1 })}>
        {years.map((year) => <span key={year} className={css.year} style={{ left: `${((Date.UTC(year, 0, 1) - start) / YEAR / (last - first)) * 100}%` }} />)}
        <small>{said(top, unit, 2, lang)}</small>
        {points.map((p) => <i key={p.ts} title={say(p)} data-below={p.below || undefined} style={{ left: `${x(p.t)}%`, bottom: `${(p.value / top) * 100}%` }} />)}
      </div>
      <div className={css.years} aria-hidden="true">{years.map((year) => <span key={year}>{year}</span>)}</div>
      <figcaption>
        {t('riverWater.samples.last')} {say(newest)}. {points.some((p) => p.below) && t('riverWater.samples.hollow')}
      </figcaption>
    </figure>
  ); // prettier-ignore
}
