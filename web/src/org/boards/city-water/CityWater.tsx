// "Is the water under us high or low for this time of the year?": the wells beside the years of their archive, and the
// rivers and the rain that feed them. Levels only: nothing here is about drinking water.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import type { Dot } from '../../../components/map/Leaflet';
import { Answer } from '../../../components/states';
import { formatLocalDay, formatNumber, formatTime, formatUnit } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { PlacesMap } from '../PlacesMap';
import { Name, Part } from '../traffic/Traffic';
import frame from '../traffic/traffic.module.css';
import { CLASSES, classOf, pathOf, useCityWater, type Class, type WaterPlace, type Well } from './data';
import { useMetres } from './useMetres';
import css from './water.module.css';
import './words';
import { Year } from './Year';

const COLOUR: Record<Class, string> = { muchLower: 'var(--heat-5)', lower: 'var(--heat-3)', usual: 'var(--emerald)', higher: 'var(--seq-3)', muchHigher: 'var(--seq-6)', unknown: 'var(--dim)' };

export function CityWater() {
  const { slug, neighbours } = useOrg();
  const answer = useCityWater(slug, neighbours.length > 0 ? 'around' : 'own');
  return (
    <Answer query={answer}>
      {(data) => (
        <div className={frame.page}>
          <Wells wells={data.wells} />
          <Year wells={data.wells} />
          <Feeds rivers={data.rivers} rain={data.rain} />
          <Attribution credits={data.attribution} />
        </div>
      )}
    </Answer>
  );
}

function useDepth() {
  const { t } = useTranslation();
  const metres = useMetres();
  return (cm: number) => (cm > 0 ? t('cityWater.above', { m: metres(-cm) }) : t('cityWater.depth', { m: metres(cm) }));
}

function Wells({ wells }: { wells: Well[] }) {
  const { t, i18n } = useTranslation();
  const depth = useDepth();
  const dots = useMemo(() => wells.map((w): Dot => ({ id: w.entity_id, lon: w.lon, lat: w.lat, colour: COLOUR[classOf(w)], tip: [placeName(w.name, t), t(`cityWater.class.${classOf(w)}`)] })), [wells, t]);
  if (wells.length === 0) return null;
  const there = new Set(wells.map(classOf));
  return (
    <Part title={t('cityWater.wells.title')} lead={t('cityWater.wells.lead')}>
      <ul className={css.wells}>
        {wells.map((w) => (
          <li key={w.entity_id}>
            <Name place={w} more={w.water} />
            <span>
              <Link to={`/series/${w.series_id}`}>
                <b>{depth(w.value)}</b>
              </Link>
              <small>{formatTime(w.ts, i18n.language)}</small>
            </span>
            {w.usual ? <Strip well={w} /> : <small>{t(w.surface_known ? 'cityWater.wells.short' : 'cityWater.wells.noHeight')}</small>}
          </li>
        ))}
      </ul>
      <PlacesMap dots={dots} label={t('cityWater.map')} legend={([...CLASSES, 'unknown'] as const).filter((c) => there.has(c)).map((c) => ({ colour: COLOUR[c], words: t(`cityWater.class.${c}`) }))} />
      <p className={org.quiet}>{t('cityWater.wells.note')}</p>
    </Part>
  );
}

/** Where the level stands between the lowest and the highest tenth of the years; beyond them the mark is at the end. */
function Strip({ well }: { well: Well }) {
  const { t } = useTranslation();
  const metres = useMetres();
  const { levels, lower, years } = well.usual!;
  const [p10, p25, , p75, p90] = levels as [number, number, number, number, number];
  const at = (v: number) => Math.min(100, Math.max(0, (100 * (v - p10)) / Math.max(1, p90 - p10)));
  const state = t(`cityWater.class.${classOf(well)}`);
  return (
    <span>
      <b>{state}</b>
      <span className={css.strip} role="img" aria-label={t('cityWater.wells.strip', { name: placeName(well.name, t), state, from: metres(p75), to: metres(p25) })}>
        <i style={{ left: `${at(p25)}%`, right: `${100 - at(p75)}%` }} />
        <b style={{ left: `${at(well.value)}%` }} />
      </span>
      <small>{t('cityWater.wells.rank', { lower, years })}</small>
    </span>
  );
}

const SHOWN = 30;
const DAY = 86_400_000;

function Feeds({ rivers, rain }: { rivers: WaterPlace[]; rain: WaterPlace[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  if (rivers.length + rain.length === 0) return null;
  const n = (v: number, digits: number) => formatNumber(v, lang, digits);
  const unit = formatUnit('m3/s');
  // how many days before the newest day of all, so that the pictures stand below each other
  const newest = Math.max(...[...rivers, ...rain].flatMap((p) => p.days.map((d) => Date.parse(d.day))));
  const x = (day: string) => SHOWN - (newest - Date.parse(day)) / DAY;
  return (
    <Part title={t('cityWater.feeds.title')} lead={t('cityWater.feeds.lead')}>
      <ul className={css.feeds}>
        {rivers.map((p) => {
          const values = p.days.map((d) => d.value);
          const [low, high] = [Math.min(...values), Math.max(...values)];
          return (
            <li key={p.entity_id}>
              <Name place={p} more={p.water} />
              <span>
                <b>
                  {n(p.value, p.value < 10 ? 2 : 1)} {unit}
                </b>{' '}
                <small>{formatTime(p.ts, lang)}</small>
              </span>
              {values.length > 1 && (
                <svg viewBox={`0 0 ${SHOWN + 1} 50`} preserveAspectRatio="none" role="img" aria-label={t('cityWater.feeds.flow', { name: placeName(p.name, t), from: n(low, 1), to: n(high, 1), unit })}>
                  <path d={pathOf(p.days.map((d) => ({ x: x(d.day), y: 48 - (46 * d.value) / Math.max(high, 0.001) })), 1)} />
                </svg>
              )}
            </li>
          );
        })}
        {rain.map((p) => {
          const sum = n(p.days.reduce((a, d) => a + d.value, 0), 0);
          const top = Math.max(1, ...p.days.map((d) => d.value));
          const last = p.days.at(-1);
          return (
            <li key={p.entity_id}>
              <Name place={p} />
              <span>
                <b>{t('cityWater.feeds.sum', { sum })}</b> {last && <small>{t('cityWater.feeds.day', { day: formatLocalDay(last.day, lang) })}</small>}
              </span>
              <svg viewBox={`0 0 ${SHOWN + 1} 50`} preserveAspectRatio="none" role="img" aria-label={t('cityWater.feeds.rain', { name: placeName(p.name, t), sum })}>
                {p.days.map((d) => (
                  <rect key={d.day} x={x(d.day) + 0.1} width={0.8} y={50 - (48 * d.value) / top} height={(48 * d.value) / top} />
                ))}
              </svg>
            </li>
          );
        })}
      </ul>
    </Part>
  );
}
