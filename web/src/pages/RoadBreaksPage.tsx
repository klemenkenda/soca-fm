// The state roads on which one break does the most (D-196): a map and a list of the same places, and what a break of the
// chosen one does. A result of our model, never a warning; what it does not say is always in sight.
import { lazy, Suspense, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link } from '../components/Link';
import { ApiError } from '../api/client';
import { useMapBase } from '../api/queries';
import { useRoadBreaks, type RoadBreak, type RoadBreaks } from '../api/scenarios';
import { Attribution } from '../components/Attribution';
import { FACILITIES, lessInWinter, LISTS, READINGS, same, viewOf, worstOf, type Effect, type Reading, type View } from '../components/scenarios/breaks';
import own from '../components/scenarios/breaks.module.css';
import shared from '../components/scenarios/scenarios.module.css';
import { Answer, Loading } from '../components/states';
import { formatNumber, formatTime } from '../format';
import css from './page.module.css';

const BreakMap = lazy(() => import('../components/scenarios/BreakMap'));
const FIRST = 10;

function Picks({ view, readings, go }: { view: View; readings: string[] | undefined; go: (change: Partial<View>) => void }) {
  const { t } = useTranslation();
  const row = (name: 'reading' | 'facility' | 'list', of: [string, string][], off?: (x: string) => boolean) => (
    <div role="group" aria-label={t(`roadBreaks.pick.${name}`)}>
      {of.map(([x, label]) => (
        <button key={x} type="button" aria-pressed={view[name] === x} disabled={off?.(x)} onClick={() => go({ [name]: x })}>
          {label}
        </button>
      ))}
    </div>
  );
  return (
    <div className={own.picks}>
      {row('reading', READINGS.map((x) => [x, t(`roadBreaks.reading.${x}`)]), (r) => readings !== undefined && !readings.includes(r))}
      {row('facility', FACILITIES.map((x) => [x, t(`roadBreaks.facility.${x}`)]))}
      {row('list', LISTS.map((x) => [x, t(`roadBreaks.list.${x}`)]))}
    </div>
  );
}

/** What the same break does in the other reading, in a few words. */
function useOther(reading: Reading) {
  const { t, i18n } = useTranslation();
  const other: Reading = reading === 'winter' ? 'summer' : 'winter';
  return (place: RoadBreak): string => {
    const there = place.other[other];
    const when = t(`roadBreaks.in.${other}`);
    if (!there) return t('roadBreaks.other.closed', { when });
    if (same(there, place.here)) return t('roadBreaks.other.same', { when });
    const worst = worstOf(there);
    const n = formatNumber((worst === 'none' ? there.none : there.longer) ?? 0, i18n.language, 0);
    return t(`roadBreaks.other.${worst}`, { when, n });
  };
}

function List({ data, view, go }: { data: RoadBreaks; view: View; go: (change: Partial<View>) => void }) {
  const { t, i18n } = useTranslation();
  const [all, setAll] = useState(false);
  const say = useOther(view.reading);
  const places = data[view.list];
  const open = all || view.place > FIRST;
  const most = Math.max(...places.map((p) => p.people), 1);
  return (
    <section className={css.card}>
      <h2>{t(`roadBreaks.head.${view.list}`, { min: data.limit_min })}</h2>
      <p className={css.hint}>{t(`roadBreaks.to.${view.facility}`)}</p>
      {places.length === 0 && <p className={css.hint}>{t('roadBreaks.empty')}</p>}
      <ol className={own.list}>
        {(open ? places : places.slice(0, FIRST)).map((p) => (
          <li key={p.rank}>
            <button type="button" aria-pressed={p.rank === view.place} onClick={() => go({ place: p.rank })}>
              <span className={own.rank}>{p.rank}</span>
              <b>
                {p.name}
                {p.shaky && <span className={own.shaky}>{t('roadBreaks.shaky')}</span>}
              </b>
              <span className={own.number}>{formatNumber(p.people, i18n.language, 0)}</span>
              <span className={own.bar} aria-hidden="true">
                <i style={{ width: `${(100 * p.people) / most}%` }} />
              </span>
              <small>{[...(data.readings.length > 1 ? [say(p)] : []), ...p.perhaps.map((w) => t(`roadBreaks.maybe.${w}`))].join(' · ')}</small>
            </button>
          </li>
        ))}
      </ol>
      {!open && places.length > FIRST && (
        <button type="button" className={`${css.button} ${css.more}`} onClick={() => setAll(true)}>
          {t('roadBreaks.all', { n: places.length })}
        </button>
      )}
    </section>
  );
}

function Told({ effect, min }: { effect: Effect | undefined; min: number }) {
  const { t, i18n } = useTranslation();
  if (!effect) return <p>{t('roadBreaks.closedAlready')}</p>;
  const n = (value: number) => formatNumber(value, i18n.language, 0);
  const worst = worstOf(effect);
  if (worst === 'few' || worst === 'nobody') return <p>{t(`roadBreaks.${worst}`)}</p>;
  return (
    <>
      {!!effect.none && (
        <p>
          <strong>{n(effect.none)}</strong> {t('roadBreaks.without')}
        </p>
      )}
      {!!effect.longer && (
        <p>
          <strong>{n(effect.longer)}</strong> {t('roadBreaks.further', { min })}
          {effect.minutes != null && ` ${t('roadBreaks.half', { minutes: n(effect.minutes) })}`}
        </p>
      )}
    </>
  );
}

function Chosen({ data, view, place }: { data: RoadBreaks; view: View; place: RoadBreak }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const n = (value: number | null | undefined) => (value == null ? t('roadBreaks.underTen') : formatNumber(value, lang, 0));
  const there = place.other[view.reading === 'winter' ? 'summer' : 'winter'];
  const differs = there !== undefined && !same(there, place.here);
  const less = differs && (view.reading === 'winter' ? lessInWinter(place.here, there) : lessInWinter(there, place.here));
  const roads = new Map(data.winter_roads.map((r) => [r.section, r.name]));
  const at = Object.entries<number | null | undefined>({ ...place.here.at, [data.limit_min]: place.here.longer }).sort(([a], [b]) => Number(a) - Number(b));
  return (
    <section className={css.card} aria-labelledby="chosen-road" aria-live="polite">
      <h2 id="chosen-road">
        {place.rank} · {place.name}
        {place.shaky && <span className={own.shaky}>{t('roadBreaks.shaky')}</span>}
      </h2>
      <p className={css.hint}>{t('roadBreaks.oneBreak', { km: formatNumber(place.km, lang, 2) })}</p>
      <div className={own.pair}>
        {READINGS.filter((r) => data.readings.includes(r)).map((r) => (
          <div key={r} data-on={r === view.reading || undefined}>
            <h3>{t(`roadBreaks.reading.${r}`)}</h3>
            <Told effect={r === view.reading ? place.here : place.other[r]} min={data.limit_min} />
          </div>
        ))}
      </div>
      <dl className={css.facts}>
        {(place.because.length > 0 || differs) && (
          <>
            <dt>{t('roadBreaks.why')}</dt>
            <dd>{place.because.length > 0 ? t('roadBreaks.because', { roads: place.because.map((s) => roads.get(s) ?? s).join(', ') }) : t(less ? 'roadBreaks.lessInWinter' : 'roadBreaks.noneAlone')}</dd>
          </>
        )}
        {view.list === 'longer' && (
          <>
            <dt>{t('roadBreaks.firm')}</dt>
            <dd>
              <ul className={own.firm}>
                {at.map(([min, people]) => (
                  <li key={min}>{t('roadBreaks.atLeast', { min: formatNumber(Number(min), lang, 0), n: n(people) })}</li>
                ))}
              </ul>
              {place.shaky && <p className={css.hint}>{t('roadBreaks.shakyWhy')}</p>}
            </dd>
          </>
        )}
        {place.settlements.length > 0 && (
          <>
            <dt>{t('roadBreaks.settlements')}</dt>
            <dd>
              {place.settlements.map((s, i) => (
                <span key={s.entity_id}>
                  {i > 0 && ', '}
                  <Link to={`/entities/${s.entity_id}`}>{s.name}</Link> {n(s.people)}
                </span>
              ))}
            </dd>
          </>
        )}
        {place.perhaps.length > 0 && (
          <>
            <dt>{t('roadBreaks.way')}</dt>
            <dd>{place.perhaps.map((w) => t(`roadBreaks.perhaps.${w}`)).join(' ')}</dd>
          </>
        )}
        {place.facilities_apart.length > 0 && (
          <>
            <dt>{t('roadBreaks.apart')}</dt>
            <dd>{place.facilities_apart.join(', ')}</dd>
          </>
        )}
      </dl>
    </section>
  );
}

/** What the lists do not say, and what they were made from: never folded away. */
function Limits({ data }: { data: RoadBreaks }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const names = (roads: { name: string }[]) => roads.map((r) => r.name).join(', ');
  const chains = data.winter_roads.filter((r) => r.chains);
  const speeds = Object.entries(data.speeds_kmh).map(([road, v]) => `${t(`scenario.road.${road}`, { defaultValue: road })} ${v}`);
  return (
    <>
      <aside className={`${shared.limits} ${own.limits}`}>
        <h3>{t('roadBreaks.limits')}</h3>
        <ul>
          <li>{t('roadBreaks.limit.likely')}</li>
          <li>{t('roadBreaks.limit.minutes')}</li>
          <li>{t('roadBreaks.limit.register')}</li>
          {data.winter_roads.length > 0 && <li>{t('roadBreaks.limit.winter')}</li>}
          {!data.readings.includes('winter') && <li>{t('roadBreaks.limit.noWinter')}</li>}
          {data.no_way_before != null && <li>{t('roadBreaks.limit.before', { n: formatNumber(data.no_way_before, lang, 0) })}</li>}
          {data.places_left_out > 0 && <li>{t('roadBreaks.limit.leftOut', { n: data.places_left_out })}</li>}
        </ul>
      </aside>
      <section className={`${css.card} ${own.about}`}>
        <dl className={css.facts}>
          {data.winter_roads.length > 0 && (
            <>
              <dt>{t('roadBreaks.winterRoads')}</dt>
              <dd>{names(data.winter_roads)}</dd>
            </>
          )}
          {chains.length > 0 && (
            <>
              <dt>{t('roadBreaks.chains')}</dt>
              <dd>{names(chains)}</dd>
            </>
          )}
          {data.winter_unmatched.length > 0 && (
            <>
              <dt>{t('roadBreaks.unmatched')}</dt>
              <dd>{data.winter_unmatched.join(', ')}</dd>
            </>
          )}
          <dt>{t('roadBreaks.computed')}</dt>
          <dd>{t('roadBreaks.computedAt', { time: formatTime(data.computed_at, lang), n: formatNumber(data.places, lang, 0) })}</dd>
          <dt>{t('roadBreaks.speeds')}</dt>
          <dd>{speeds.join(', ')}</dd>
        </dl>
      </section>
    </>
  );
}

function Found({ data, view, go }: { data: RoadBreaks; view: View; go: (change: Partial<View>) => void }) {
  const { t, i18n } = useTranslation();
  const base = useMapBase().data;
  const [near, setNear] = useState(false);
  const places = data[view.list];
  const place = places.find((p) => p.rank === view.place) ?? places[0];
  return (
    <>
      <div className={own.two}>
        <div>
          <div className={own.mapCard}>
            <Suspense fallback={<div className={own.map}><Loading /></div>}>
              <BreakMap
                base={base}
                places={places}
                chosen={place?.rank ?? 0}
                near={near}
                nameOf={(p) => t('roadBreaks.mark', { rank: p.rank, name: p.name, n: formatNumber(p.people, i18n.language, 0) })}
                onPick={(rank) => go({ place: rank })}
                label={t('roadBreaks.map')}
              />
            </Suspense>
            {place?.geometry && (
              <button type="button" className={own.nearer} aria-pressed={near} onClick={() => setNear((was) => !was)}>
                {t(near ? 'roadBreaks.whole' : 'roadBreaks.nearer', { rank: place.rank })}
              </button>
            )}
          </div>
          {place && <Chosen data={data} view={view} place={place} />}
        </div>
        <List key={`${view.reading}-${view.facility}-${view.list}`} data={data} view={{ ...view, place: place?.rank ?? 0 }} go={go} />
      </div>
      <Limits data={data} />
      <Attribution credits={data.attribution} />
    </>
  );
}

export function RoadBreaksPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const [now] = useState(() => new Date());
  const asked = viewOf(params, now);
  // without winter closures in the road events there is no winter reading: then the summer one
  const first = useRoadBreaks(asked.reading, asked.facility);
  const missing = first.data !== undefined && !first.data.readings.includes(asked.reading);
  const view: View = missing ? { ...asked, reading: 'summer' } : asked;
  const query = useRoadBreaks(view.reading, view.facility);
  const go = (change: Partial<View>) => {
    const next = { ...view, place: 1, ...change };
    setParams({ reading: next.reading, facility: next.facility, list: next.list, place: String(next.place) }, { replace: true });
  };
  const unknown = query.error instanceof ApiError && query.error.status === 404;
  return (
    <>
      <p className={css.crumbs}>
        <Link to="/scenarios">{t('scenario.title')}</Link>
      </p>
      <h1>{t('roadBreaks.title')}</h1>
      <p className={css.lead}>{t('roadBreaks.lead')}</p>
      {unknown ? (
        <p className={css.hint}>{t('roadBreaks.notThere')}</p>
      ) : (
        <>
          <Picks view={view} readings={query.data?.readings} go={go} />
          {missing && <p className={css.hint}>{t('roadBreaks.limit.noWinter')}</p>}
          <Answer query={query}>{(data) => <Found data={data} view={view} go={go} />}</Answer>
        </>
      )}
    </>
  );
}
