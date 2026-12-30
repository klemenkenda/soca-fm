// "How is the traffic, is that usual, and where is a bicycle?": the road counters, the bicycle stations, roadworks and the
// weather on the roads.
import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { api, unwrap, type Schemas } from '../../../api/client';
import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import { Answer } from '../../../components/states';
import status from '../../../components/status/status.module.css';
import { lineOf as eventLine, tell } from '../../../eventLine';
import { formatNumber, formatTime, formatUnit } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { sharedTime, spanOf } from '../hours';
import { Course } from './Course';
import { isSlow, useTraffic, type Counter, type Direction, type RoadsBikes, type Station } from './data';
import css from './traffic.module.css';
import './words';

export function Traffic() {
  const { slug, neighbours } = useOrg();
  const answer = useTraffic(slug, neighbours.length > 0 ? 'around' : 'own');
  return (
    <Answer query={answer}>
      {(data) => (
        <div className={css.page}>
          <Roads counters={data.counters} />
          <Days data={data} />
          <Bikes stations={data.bikes} />
          <Works />
          <Weather stations={data.weather} />
          <Attribution credits={data.attribution} />
        </div>
      )}
    </Answer>
  );
}

function Part({ title, lead, children }: { title: string; lead?: string; children: ReactNode }) {
  return (
    <section className={org.card} aria-label={title}>
      <h2>{title}</h2>
      {lead && <p className={css.lead}>{lead}</p>}
      {children}
    </section>
  );
}

function Name({ place, more }: { place: { entity_id: number; name: string; own: boolean }; more?: string | null }) {
  const { t } = useTranslation();
  const small = [more, !place.own && t('orgTraffic.beside')].filter(Boolean).join(', ');
  return (
    <span className={css.name}>
      <Link to={`/entities/${place.entity_id}`}>{placeName(place.name, t)}</Link>
      {small && <small>{small}</small>}
    </span>
  );
}

const useTowards = () => {
  const { t } = useTranslation();
  return (d: Direction) => (d.name ? t('orgTraffic.towards', { name: d.name }) : t('orgTraffic.both'));
};

function Roads({ counters }: { counters: Counter[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const towards = useTowards();
  if (counters.length === 0) return null;
  const n = (v: number) => formatNumber(v, lang, 0);
  const hour = sharedTime(counters.flatMap((c) => c.directions.flatMap((d) => d.hour?.ts ?? [])));
  return (
    <Part title={t('orgTraffic.roads.title')} lead={t('orgTraffic.roads.lead')}>
      {hour && <p className={css.when}>{t('orgTraffic.roads.hour', { hour: spanOf(hour) })}</p>}
      <ul className={css.rows}>
        {counters.map((c) => (
          <li key={c.entity_id}>
            <Name place={c} more={c.road} />
            <ul className={css.directions}>
              {c.directions.map((d) => (
                <li key={d.name} data-slow={isSlow(d) || undefined}>
                  <Link to={`/series/${d.series_id}`}>{towards(d)}</Link>
                  <span>
                    <b>{d.hour ? t('orgTraffic.roads.vehicles', { n: n(d.hour.vehicles) }) : t('orgTraffic.roads.none')}</b>
                    {d.hour && (
                      <small>
                        {d.hour.ts !== hour && `${spanOf(d.hour.ts)}, `}
                        {d.hour.usual != null ? t('orgTraffic.roads.usual', { count: d.hour.days, n: n(d.hour.usual) }) : t('orgTraffic.roads.unknown')}
                      </small>
                    )}
                  </span>
                  <span>
                    {d.now?.speed != null && <b>{t('orgTraffic.roads.speed', { v: n(d.now.speed) })}</b>}
                    <small>
                      {d.now?.speed != null && d.now.usual_speed != null ? t('orgTraffic.roads.usualSpeed', { v: n(d.now.usual_speed) }) : t('orgTraffic.roads.empty')}
                      {isSlow(d) && <strong>, {t('orgTraffic.roads.slow')}</strong>}
                    </small>
                  </span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </Part>
  );
}

/** One counter at a time, its directions beside each other on one scale. */
function Days({ data }: { data: RoadsBikes }) {
  const { t } = useTranslation();
  const towards = useTowards();
  const [chosen, setChosen] = useState<number | null>(null);
  const known = data.counters.filter((c) => c.directions.some((d) => d.usual.work ?? d.usual.off ?? d.today.some((v) => v != null)));
  const counter = known.find((c) => c.entity_id === chosen) ?? known[0];
  if (!counter) return null;
  const top = Math.max(10, ...counter.directions.flatMap((d) => [...d.today, ...(d.usual.work?.means ?? []), ...(d.usual.off?.means ?? [])].map((v) => v ?? 0)));
  const longest = Math.max(...known.flatMap((c) => c.directions.map((d) => (d.usual.work?.days ?? 0) + (d.usual.off?.days ?? 0))));
  return (
    <Part title={t('orgTraffic.course.title')} lead={t('orgTraffic.course.lead')}>
      {known.length > 1 && (
        <div className={status.choice} role="group" aria-label={t('orgTraffic.course.pick')}>
          {known.map((c) => (
            <button key={c.entity_id} type="button" aria-pressed={c === counter} onClick={() => setChosen(c.entity_id)}>
              {placeName(c.name, t)}
            </button>
          ))}
        </div>
      )}
      <div className={css.each}>
        {counter.directions.map((d) => (
          <figure key={d.name}>
            <figcaption>{towards(d)}</figcaption>
            <Course direction={d} top={top} label={`${placeName(counter.name, t)}, ${towards(d)}`} />
          </figure>
        ))}
      </div>
      {longest < 21 && <p className={org.quiet}>{t('orgTraffic.course.short')}</p>}
    </Part>
  );
}

function Bikes({ stations }: { stations: Station[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  if (stations.length === 0) return null;
  const time = sharedTime(stations.flatMap((s) => (s.values.bikes_available?.value != null ? [s.values.bikes_available.ts] : [])));
  return (
    <Part title={t('orgTraffic.bikes.title')} lead={t('orgTraffic.bikes.lead')}>
      {time && <p className={css.when}>{t('orgTraffic.bikes.at', { time: formatTime(time, lang) })}</p>}
      <ul className={css.stations}>
        {stations.map((s) => {
          const [bikes, docks] = [s.values.bikes_available, s.values.docks_free];
          const free = bikes?.value;
          return (
            <li key={s.entity_id} data-empty={free === 0 || undefined}>
              <Name place={s} />
              {free == null ? (
                <small>{t('orgTraffic.bikes.out')}</small>
              ) : (
                <span>
                  <b>{t('orgTraffic.bikes.free', { count: free, n: formatNumber(free, lang, 0) })}</b>
                  <small>
                    {[docks?.value != null && t('orgTraffic.bikes.docks', { count: docks.value, n: formatNumber(docks.value, lang, 0) }), bikes!.ts !== time && formatTime(bikes!.ts, lang)].filter(Boolean).join(', ')}
                  </small>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <p className={org.quiet}>{t('orgTraffic.bikes.winter')}</p>
    </Part>
  );
}

function useWorks(phase: 'now' | 'coming') {
  const { ids } = useOrg();
  return useQuery({
    queryKey: ['org-roadworks', phase, ids],
    queryFn: () => unwrap(api.GET('/api/v1/events', { params: { query: { type: ['roadworks'], phase, municipality: ids, limit: 100 } } })) as Promise<Schemas['EventPage']>,
    refetchInterval: 600_000,
  });
}

function Works() {
  const { t, i18n } = useTranslation();
  const [now, coming] = [useWorks('now'), useWorks('coming')];
  if (!now.data || !coming.data) return null;
  const reader = { t, lang: i18n.language, now: now.dataUpdatedAt, nameOf: () => t('orgTraffic.works.title') };
  const lists = [['now', now.data], ['coming', coming.data]] as const; // prettier-ignore
  return (
    <Part title={t('orgTraffic.works.title')}>
      {lists.every(([, page]) => page.items.length === 0) && <p className={org.quiet}>{t('orgTraffic.works.none')}</p>}
      {lists.map(([phase, page]) =>
        page.items.length === 0 ? null : (
          <div key={phase}>
            <h3>{t(`orgTraffic.works.${phase}`)}</h3>
            <ul className={css.works}>
              {page.items.map((e) => <li key={e.event_id}><Link to={`/events/${e.event_id}`}>{eventLine(tell(e, reader))}</Link></li>)}
            </ul>
          </div>
        ),
      )}
      <Attribution credits={[...(now.data.attribution ?? []), ...(coming.data.attribution ?? [])].filter((c, i, all) => all.findIndex((x) => x.source === c.source) === i)} />
    </Part>
  ); // prettier-ignore
}

const READ = ['road_surface_temperature', 'water_film_thickness', 'visibility', 'air_temperature', 'wind_speed'] as const;

function Weather({ stations }: { stations: Station[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  if (stations.length === 0) return null;
  const newestOf = (s: Station) => Object.values(s.values).map((v) => v.ts).sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1); // prettier-ignore
  const time = sharedTime(stations.flatMap((s) => newestOf(s) ?? []));
  return (
    <Part title={t('orgTraffic.weather.title')}>
      {time && <p className={css.when}>{t('orgTraffic.weather.at', { time: formatTime(time, lang) })}</p>}
      <ul className={css.stations}>
        {stations.map((s) => {
          const road = s.values.road_surface_temperature?.value;
          const newest = newestOf(s);
          return (
            <li key={s.entity_id}>
              <Name place={s} />
              <span>
                {road != null && road <= 0 && <strong>{t('orgTraffic.weather.freezing')}</strong>}
                {READ.flatMap((q) => {
                  const v = s.values[q];
                  return v?.value != null ? [<span key={q}>{t(`orgTraffic.weather.${q}`)} <b>{formatNumber(v.value, lang, q === 'water_film_thickness' ? 4 : 1)} {formatUnit(v.unit)}</b></span>] : []; // prettier-ignore
                })}
                {newest && newest !== time && <small>{formatTime(newest, lang)}</small>}
              </span>
            </li>
          );
        })}
      </ul>
    </Part>
  );
}
