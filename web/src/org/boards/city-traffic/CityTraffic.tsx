// "Where can I park, where is a bicycle, and where is it slow?": the car parks, the bicycle stations and the road counters.
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import type { Dot } from '../../../components/map/Leaflet';
import { Answer } from '../../../components/states';
import board from '../../../dashboard/dashboard.module.css';
import { formatLocalDay, formatNumber, formatTime } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { sharedTime } from '../hours';
import { PlacesMap } from '../PlacesMap';
import { useTraffic } from '../traffic/data';
import { Days, Name, Part, Roads, Weather, Works } from '../traffic/Traffic';
import frame from '../traffic/traffic.module.css';
import css from './city.module.css';
import { bikesOf, byFullness, docksOf, freeShare, isTight, sortOut, useCity, type City, type Park, type Station } from './data';
import './words';

export function CityTraffic() {
  const { slug, neighbours } = useOrg();
  const area = neighbours.length > 0 ? 'around' : 'own';
  const city = useCity(slug, area);
  const roads = useTraffic(slug, area);
  return (
    <div className={frame.page}>
      <Answer query={city}>
        {(data) => (
          <>
            <Parks parks={data.parks} />
            <Bikes stations={data.bikes} />
            <CityMap data={data} />
            <Attribution credits={data.attribution} />
          </>
        )}
      </Answer>
      <Answer query={roads}>
        {(data) => (
          <>
            <Roads counters={data.counters} />
            <Days data={data} />
            <Works />
            <Weather stations={data.weather} />
            <Attribution credits={data.attribution} />
          </>
        )}
      </Answer>
    </div>
  );
}

function Parks({ parks }: { parks: Park[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  if (parks.length === 0) return null;
  const n = (v: number) => formatNumber(v, lang, 0);
  const time = sharedTime(parks.flatMap((p) => (p.free != null ? [p.ts] : [])));
  const begun = parks.filter((p) => p.usual == null).map((p) => p.since).sort((a, b) => Date.parse(a) - Date.parse(b))[0]; // prettier-ignore
  return (
    <Part title={t('cityTraffic.parks.title')} lead={t('cityTraffic.parks.lead')}>
      {time && <p className={frame.when}>{t('cityTraffic.parks.at', { time: formatTime(time, lang) })}</p>}
      <ul className={css.parks}>
        {byFullness(parks).map((p) => {
          const share = freeShare(p);
          return (
            <li key={p.entity_id} data-tight={isTight(p) || undefined}>
              <Name place={p} />
              {p.free == null ? (
                <small>{t('cityTraffic.parks.out')}</small>
              ) : (
                <span>
                  <b>{t('cityTraffic.parks.free', { n: n(p.free) })}</b> <small>{[p.capacity != null && t('cityTraffic.parks.of', { all: n(p.capacity) }), p.ts !== time && formatTime(p.ts, lang)].filter(Boolean).join(', ')}</small>
                </span>
              )}
              {share !== null && (
                <span className={css.bar} role="img" aria-label={t('cityTraffic.parks.share', { name: placeName(p.name, t), share: n(100 * share) })}>
                  <i style={{ width: `${100 * share}%` }} />
                </span>
              )}
              {p.usual != null && <small>{t('cityTraffic.parks.usual', { count: p.days, n: n(p.usual) })}</small>}
            </li>
          );
        })}
      </ul>
      {begun && <p className={org.quiet}>{t('cityTraffic.parks.notYet', { day: formatLocalDay(begun, lang) })}</p>}
    </Part>
  );
}

function Bikes({ stations }: { stations: Station[] }) {
  const { t } = useTranslation();
  if (stations.length === 0) return null;
  const { empty, full, out, rest } = sortOut(stations);
  const lists = [['empty', empty], ['full', full]] as const; // prettier-ignore
  return (
    <Part title={t('cityTraffic.bikes.title')} lead={t('cityTraffic.bikes.lead')}>
      {lists.map(([kind, list]) => (
        <div key={kind}>
          <h3>{t(`cityTraffic.bikes.${kind}`, { n: list.length })}</h3>
          {list.length === 0 ? (
            <p className={org.quiet}>{t('cityTraffic.bikes.none')}</p>
          ) : (
            <ul className={css.stations}>
              {list.map((s) => (
                <li key={s.entity_id}>
                  <Name place={s} />
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      <p className={org.quiet}>{[t('cityTraffic.bikes.rest', { n: rest }), out.length > 0 && t('cityTraffic.bikes.out', { n: out.length })].filter(Boolean).join(' ')}</p>
    </Part>
  );
}

const [GOOD, POOR, UNKNOWN] = ['var(--emerald)', 'var(--state-warning)', 'var(--dim)'];

function CityMap({ data }: { data: City }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const kinds = (['parks', 'bikes'] as const).filter((k) => data[k].length > 0);
  const [chosen, setChosen] = useState<'parks' | 'bikes'>('parks');
  const kind = kinds.includes(chosen) ? chosen : kinds[0];
  const dots = useMemo((): Dot[] => {
    const n = (v: number) => formatNumber(v, lang, 0);
    const at = (p: Park | Station) => ({ id: p.entity_id, lon: p.lon, lat: p.lat });
    if (kind === 'parks') return data.parks.map((p) => ({ ...at(p), colour: p.free == null ? UNKNOWN : isTight(p) ? POOR : GOOD, tip: [placeName(p.name, t), p.free == null ? t('cityTraffic.parks.out') : [t('cityTraffic.parks.free', { n: n(p.free) }), p.capacity != null && t('cityTraffic.parks.of', { all: n(p.capacity) })].filter(Boolean).join(' ')] })); // prettier-ignore
    return data.bikes.map((s) => {
      const [bikes, docks] = [bikesOf(s), docksOf(s)];
      const words = bikes === null ? [t('cityTraffic.map.unknown')] : [t('cityTraffic.map.bikesFree', { n: n(bikes) }), ...(docks === null ? [] : [t('cityTraffic.map.docksFree', { n: n(docks) })])];
      return { ...at(s), colour: bikes === null ? UNKNOWN : bikes === 0 || docks === 0 ? POOR : GOOD, tip: [placeName(s.name, t), ...words] };
    });
  }, [kind, data, t, lang]);
  if (!kind) return null;
  const legend = [
    { colour: GOOD, words: t(`cityTraffic.map.${kind === 'parks' ? 'enough' : 'both'}`) },
    { colour: POOR, words: t(`cityTraffic.map.${kind === 'parks' ? 'tight' : 'one'}`) },
    { colour: UNKNOWN, words: t('cityTraffic.map.unknown') },
  ];
  return (
    <Part title={t('cityTraffic.map.title')}>
      {kinds.length > 1 && (
        <div className={board.segment} role="group" aria-label={t('cityTraffic.map.choose')}>
          {kinds.map((k) => (
            <button key={k} type="button" aria-pressed={k === kind} onClick={() => setChosen(k)}>
              {t(`cityTraffic.map.${k}`)}
            </button>
          ))}
        </div>
      )}
      <PlacesMap dots={dots} label={t('cityTraffic.map.label', { what: t(`cityTraffic.map.${kind}`) })} legend={legend} />
    </Part>
  );
}
