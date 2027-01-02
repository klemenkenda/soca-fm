// The board of the municipality with its neighbours, over the whole window, for a wall: how it is now in one sentence and ARSO's warnings above, the map with the
// values at their places, and at the side what comes, what was in the last days, and whether the sensors work.
import { useMemo, useRef, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import { useEventsBetween, useForecastSeries, type Alert, type EventItem } from '../api/queries';
import { Link } from '../components/Link';
import { SEVERITY_COLOUR, type Official } from '../components/board/official';
import { OfficialIcon } from '../components/board/OfficialIcon';
import { AlertIcon } from '../components/alerts/AlertIcon';
import { glyphOf, measuredIn } from '../components/alerts/kinds';
import { gather } from '../components/alerts/useOfficial';
import { Bands, type Part } from '../components/board/bands/Bands';
import { useLive, type BoardData } from '../components/board/live';
import { centreOf, within } from '../components/board/marks';
import { useEventNames } from '../components/overview/eventNames';
import { formatClock, formatNumber, formatSoon, formatUnit } from '../format';
import { useNarrow, useNow } from '../hooks';
import { groupOfImportant, IMPORTANT, inWeek } from '../important';
import { placeName } from '../placeName';
import { AreaMap } from './area/AreaMap';
import css from './area/area.module.css';
import { usePlaces, useWaters, waterColour, type Place, type Water } from './area/data';
import { Besides, Sign, useItems } from './area/items';
import { areaAt, besideOf, nearby, useOrg, type Area, type Org } from './context';
import { eventPath, searchPath } from './eventPath';
import { useCutsGap } from './useCutsGap';
import './words';

const HOUR = 3_600_000;
/** Gauges whose forecast is told, and kinds of events: all of the side has to be seen at once, for a wall does not scroll. */
const MOST = 3;
const DAY = 24 * HOUR;
const WEEK = 7 * DAY;

/** A warning is for a region: that of the municipality, for a worse one next door would read as one for here. */
const regionOf = (org: Org) => {
  const middle = centreOf(org.municipality.geometry);
  return (o: Official) => middle !== null && o.geometry !== null && within(middle[0], middle[1], o.geometry);
};

/** What the running bands tell in a portal, and where it leads: pages of the portal. */
export const partOf = (org: Org): Part => ({
  municipalities: org.ids,
  here: (at) => areaAt(org, at) !== null,
  region: regionOf(org),
  alertPage: (a) => (a.entity_id != null ? `/entities/${a.entity_id}` : '/alerts'),
  warningPage: '/alerts',
  eventPage: (events) => eventPath(events, org.neighbours.length > 0),
});

/** Of what the board of the country knows, that of the municipality and of those neighbours that are shown. */
export function cutTo(data: Pick<BoardData, 'alerts' | 'expected' | 'official' | 'power' | 'road'>, org: Org) {
  const here = (at: { lon?: number | null; lat?: number | null }) => areaAt(org, at) !== null;
  return {
    alerts: data.alerts.filter((a) => here(a.alert)),
    expected: data.expected.filter((a) => here(a.alert)),
    official: data.official.filter(regionOf(org)),
    cuts: data.power?.cuts.filter(here) ?? [],
    road: data.road?.filter(here) ?? [],
  };
}

/** One warning of each hazard, the worst of it: a wall has room for a few words. */
export function worstOf(official: Official[]): Official[] {
  const by = new Map<string, Official>();
  for (const [o] of gather(official)) {
    const have = by.get(o!.hazard);
    if (!have || (o!.severity > have.severity && have.announced === o!.announced)) by.set(o!.hazard, o!);
  }
  return [...by.values()].slice(0, 3);
}

/** The open alerts for measured gusts: those in the municipality first, then the neighbours', each in the order it came. */
export const gustsOf = (alerts: { alert: Alert }[], org: Org): { item: Alert; area: Area }[] =>
  nearby(org, alerts.map((a) => a.alert).filter((a) => glyphOf(a) === 'wind'));

/** From this share of its first high-water mark on, rising water is news. */
const NEAR = 0.5;

/** What the rivers do, by the worst of them. `none`: no gauge there sends anything now. `highest`: what is forecast, by series.
 * Water that rises far below its first mark is a calm river; where there is no mark, rising is all that can be told. */
export function riversNow(places: Place[], waters: Map<number, Water>, highest: Map<number, number> = new Map()): { state: 'none' | 'high' | 'coming' | 'rising' | 'calm' | 'unknown'; places: Place[] } {
  const gauges = places.filter((p) => p.kind === 'gauge' && !p.silent && p.own);
  if (gauges.length === 0) return { state: 'none', places: [] };
  const high = gauges.filter((p) => (waters.get(p.id)?.passed ?? 0) > 0);
  if (high.length > 0) return { state: 'high', places: high };
  const firstOf = (p: Place) => waters.get(p.id)?.first ?? null;
  const coming = gauges.filter((p) => {
    const first = firstOf(p);
    return first !== null && (highest.get(first.series_id) ?? -Infinity) >= first.value;
  });
  if (coming.length > 0) return { state: 'coming', places: coming };
  const rising = gauges.filter((p) => {
    const first = firstOf(p);
    return waters.get(p.id)?.way === 'up' && (first === null || (p.values.find((v) => v.series_id === first.series_id)?.value ?? 0) >= NEAR * first.value);
  });
  if (rising.length > 0) return { state: 'rising', places: rising };
  return { state: gauges.some((p) => waters.get(p.id)?.passed === 0) ? 'calm' : 'unknown', places: [] };
}

export function OrgSituation() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const now = useNow();
  const board = useRef<HTMLDivElement>(null);
  const narrow = useNarrow();
  const part = useMemo(() => partOf(org), [org]);
  const live = useLive(lang, org.ids);
  const shown = useMemo(() => cutTo(live, org), [live, org]);
  const { places, sensors, travel } = usePlaces();
  const waters = useWaters(places);
  const hour = Math.floor(now / HOUR) * HOUR;
  const groups = useMemo(() => [{ types: IMPORTANT }], []);
  const week = useEventsBetween(groups, new Date(hour + HOUR - WEEK).toISOString(), new Date(hour + HOUR).toISOString(), org.ids);
  const past = useMemo(
    () => inWeek(week.items).filter((e) => Date.parse(e.t_start) <= now && !e.type.includes('warning') && e.type !== 'threshold_exceedance'),
    [week.items, now],
  );
  const { events } = live;
  // what began in the last day, and the weather on the roads now; the cuts come by themselves
  const day = useMemo(
    () => [...events.filter((e) => areaAt(org, e)).map((e): EventItem => ({ ...e.event, lon: e.lon, lat: e.lat })), ...shown.road.map((r) => r.e)],
    [events, shown.road, org],
  );
  // a cut that is planned for next week is not the state of now
  const cuts = useMemo(() => shown.cuts.filter(({ e }) => Date.parse(e.t_start) <= hour + DAY), [shown.cuts, hour]);
  const gusts = useMemo(() => gustsOf(shown.alerts, org), [shown.alerts, org]);
  const items = useItems({ places, waters, events: day, cuts, gusts });
  const clock = formatClock(now, lang);
  const failed = live.failed || sensors.isError || week.isError;
  const missing = failed || travel.isError;
  return (
    <main ref={board} className={css.board}>
      <div className={css.fit}>
          <div className={css.strip}>
            <span className={css.back}>
              <Link to="/" className={css.arrowBack} aria-label={t('org.board.back')} title={t('org.board.back')}>
                ←
              </Link>
              {org.emblem && <img className={css.emblem} src={org.emblem.url} alt={org.emblem.alt} />}
              <h1>{org.name}</h1>
            </span>
            <p className={css.say} role="status">
              <Say places={places} waters={waters} cuts={cuts.length} pending={sensors.isPending || live.loading} />
            </p>
            {worstOf(shown.official).map((o) => (
              <Warning key={o.id} o={o} />
            ))}
            <span className={css.clock}>{clock.time.slice(0, 5)}</span>
            {typeof document !== 'undefined' && document.fullscreenEnabled && (
              <button type="button" className={css.full} onClick={() => void board.current?.requestFullscreen()} aria-label={t('org.board.full')} title={t('org.board.full')}>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" />
                </svg>
              </button>
            )}
          </div>
          <AreaMap items={items} label={t('org.board.map', { name: org.name })} />
          <div className={css.side} data-gusts={gusts.length > 0 || undefined}>
            {missing && <p role="alert">{t('org.overview.partMissing')}</p>}
            {gusts.length > 0 && <Gusts list={gusts} />}
            <Ahead waters={waters} expected={nearby(org, shown.expected.map((e) => ({ ...e, lon: e.alert.lon, lat: e.alert.lat }))).map(({ item: e }) => ({ id: e.alert.alert_id, title: e.alert.title, from: e.alert.expected!.from }))} />
            <Besides places={places} stations={sensors.data?.stations ?? []} own={org.municipality.entity_id} gusts={gusts} />
            <LastDays since={new Date(hour + HOUR - WEEK).toISOString()} events={past} pending={week.isPending} failed={week.isError} />
            <Working stations={(sensors.data?.stations ?? []).filter((s) => s.state !== 'off')} pending={sensors.isPending} />
          </div>
        <div className={css.credits}>
          <Link to="/licences">{t('licences.title')}</Link>
        </div>
        <div className={css.bands}>
          <Bands one={narrow} part={part} />
        </div>
      </div>
    </main>
  );
}

/** How it is, in one sentence. Calm is said only of water below the marks of high water; the warnings stand beside it. */
function Say({ places, waters, cuts, pending }: { places: Place[]; waters: Map<number, Water>; cuts: number; pending: boolean }) {
  const { t } = useTranslation();
  const forecast = useForecastSeries('rivers', useOrg().ids);
  const highest = new Map((forecast.data?.items ?? []).flatMap((s) => (s.highest == null ? [] : [[s.series_id, s.highest] as const])));
  const rivers = riversNow(places, waters, highest);
  if (pending) return t('state.loading');
  const parts = [t(`org.board.rivers.${rivers.state}`, { places: [...new Set(rivers.places.map((p) => placeName(p.name, t)))].join(', ') })];
  if (cuts > 0) parts.push(t('org.board.cuts', { count: cuts }));
  return `${parts.join(', ')}.`;
}

function Warning({ o }: { o: Official }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  return (
    <span className={css.warning} data-announced={o.announced || undefined} style={{ '--tone': SEVERITY_COLOUR[o.severity] } as CSSProperties}>
      <span className={css.sign} aria-hidden="true">
        <OfficialIcon hazard={o.hazard} severity={o.severity} announced={o.announced} />
      </span>
      <span>
        <b>{t('org.board.official', { hazard: t(`arso.kind.${o.hazard}`), severity: t(`arso.severity.${o.severity}`) })}</b>
        <small>
          {formatSoon(o.start, lang)}
          {o.end && ` – ${formatSoon(o.end, lang)}`}
        </small>
      </span>
    </span>
  );
}

/** Gusts that were measured above a limit of the project. ARSO's warning, which is for a region and ahead, stands at the top. */
function Gusts({ list }: { list: { item: Alert; area: Area }[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const more = list.length - MOST;
  return (
    <section className={css.part} aria-label={t('org.board.gusts')}>
      <h2>
        {t('org.board.gusts')}{' '}
        {more > 0 && (
          <small>
            <Link to="/alerts">{t('org.board.moreGusts', { n: more })}</Link>
          </small>
        )}
      </h2>
      <ul className={css.rows}>
        {list.slice(0, MOST).map(({ item: a, area }) => {
          const say = measuredIn(a, lang);
          const name = placeName(a.place ?? a.title, t);
          const beside = besideOf(org, area, name);
          return (
            <li key={a.alert_id} data-level={a.level}>
              <span className={css.named}>
                <span className={css.gust}>
                  <AlertIcon shape="hazard" glyph="wind" level={a.level} />
                </span>
                {a.entity_id != null ? <Link to={`/entities/${a.entity_id}`}>{name}</Link> : name}
                {beside && <small>{beside}</small>}
              </span>
              <span>
                {a.peak_value != null && <b>{t('board.gusts', { value: say(a.peak_value) })}</b>}{' '}
                <small>{t('org.board.gustLimit', { value: a.threshold != null ? say(a.threshold) : '', from: formatSoon(a.opened_at, lang) })}</small>
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Those that come nearest to their first mark of high water come first, for there is room for a few; then those without a mark, the most water first. */
export function nearestFirst<T extends { series_id: number; highest?: number | null }>(items: T[], marks: Map<number, number>): T[] {
  const share = (s: T) => (marks.has(s.series_id) ? (s.highest ?? 0) / marks.get(s.series_id)! : -1);
  return [...items].sort((a, b) => share(b) - share(a) || (b.highest ?? 0) - (a.highest ?? 0));
}

/** The highest flow that is forecast at each gauge, beside its first mark of high water; and what is expected to be passed. */
function Ahead({ waters, expected }: { waters: Map<number, Water>; expected: { id: number; title: string; from: string }[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const query = useForecastSeries('rivers', org.ids);
  const marks = new Map([...waters.values()].flatMap((w) => (w.first ? [[w.first.series_id, w.first.value] as const] : [])));
  // its own first, then as many of the neighbours as there is room for
  const all = nearby(org, nearestFirst((query.data?.items ?? []).filter((s) => s.quantity === 'discharge' && s.highest != null && s.highest_at), marks));
  const rows = all.slice(0, MOST);
  const more = all.slice(MOST).filter((x) => x.area === org.municipality).length; // of its own; the neighbours have dozens
  return (
    <section className={css.part} aria-label={t('org.board.ahead')}>
      <h2>
        {t('org.board.ahead')}{' '}
        {more > 0 && (
          <small>
            <Link to="/forecasts">{t('org.board.more', { n: more })}</Link>
          </small>
        )}
      </h2>
      <ul className={`${css.rows} ${css.coming}`}>
        {expected.map((e) => (
          <li key={e.id}>
            <span>{e.title}</span> <b>{formatSoon(e.from, lang)}</b>
          </li>
        ))}
        {rows.map(({ item: s, area }) => {
          const mark = marks.get(s.series_id);
          const share = mark ? Math.min(1, s.highest! / mark) : null;
          const tone = waterColour({ way: null, first: null, passed: share == null ? null : share >= 1 ? 1 : 0 });
          return (
            <li key={s.series_id}>
              <span>
                {placeName(s.place ?? '', t)} {area !== org.municipality && <small>{area.name}</small>}
              </span>
              <span>
                {s.measured != null && <small>{formatNumber(s.measured, lang, s.measured < 10 ? 1 : 0)} → </small>}
                <b>{`${formatNumber(s.highest!, lang, s.highest! < 10 ? 1 : 0)} ${formatUnit(s.unit)}`}</b> <small>{formatSoon(s.highest_at!, lang)}</small>
              </span>
              {share != null && (
                <span className={css.meter} role="img" aria-label={t('org.board.ofMark', { share: formatNumber(share * 100, lang, 0) })} title={t('org.board.ofMark', { share: formatNumber(share * 100, lang, 0) })}>
                  <span style={{ width: `${share * 100}%`, '--tone': tone } as CSSProperties} />
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {query.isPending ? <p>{t('state.loading')}</p> : rows.length + expected.length === 0 && <p>{t(query.isError ? 'org.overview.partMissing' : 'org.forecasts.none')}</p>}
      {rows.length > 0 && (
        <small>
          {t('org.board.flowNote')} {marks.size > 0 && t('org.board.barNote')}
        </small>
      )}
    </section>
  );
}

/** Said where a number is of the neighbours too. */
function Around() {
  const { t } = useTranslation();
  return useOrg().neighbours.length > 0 && <small>{t('org.board.around')}</small>;
}

function LastDays({ since, events, pending, failed }: { since: string; events: EventItem[]; pending: boolean; failed: boolean }) {
  const { t, i18n } = useTranslation();
  const { nameOf } = useEventNames(i18n.language);
  const org = useOrg();
  const around = org.neighbours.length > 0; // counted with them
  const [here, all] = [useCutsGap([org.municipality.entity_id]).text, useCutsGap(org.ids).text];
  const gap = here ?? all; // the municipality's own in few words
  const by = new Map<string, EventItem[]>();
  for (const e of events) {
    const group = groupOfImportant(e.type) ?? e.type;
    by.set(group, [...(by.get(group) ?? []), e]);
  }
  const rows = [...by].map(([group, list]) => ({ group, n: list.length, last: list.reduce((a, b) => (Date.parse(b.t_start) > Date.parse(a.t_start) ? b : a)) }));
  rows.sort((a, b) => Date.parse(b.last.t_start) - Date.parse(a.last.t_start));
  return (
    <section className={css.part} aria-label={t('org.board.week')}>
      <h2>
        {t('org.board.week')} <Around />
      </h2>
      <ul className={`${css.rows} ${css.week}`}>
        {rows.slice(0, MOST).map(({ group, n, last }) => (
          <li key={group}>
            <span className={css.kind}>
              <Sign e={last} />
              <span className={css.cut}>
                <Link to={searchPath({ types: [group], from: since, around })}>
                  <b>{n}×</b> {nameOf(group)}
                </Link>
              </span>
            </span>
            <small title={t('org.board.last', { time: formatSoon(last.t_start, i18n.language) })}>{formatSoon(last.t_start, i18n.language)}</small>
          </li>
        ))}
      </ul>
      {pending ? <p>{t('state.loading')}</p> : rows.length === 0 && !failed && <p>{t('org.board.nothing')}</p>}
      {gap && <small>{gap}</small>}
    </section>
  );
}

function Working({ stations, pending }: { stations: { entity_id: number; name: string; state: string }[]; pending: boolean }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const silent = stations.filter((s) => s.state === 'silent');
  const well = stations.length - silent.length;
  const names = silent.slice(0, 2).map((s) => placeName(s.name, t)).join(', '); // prettier-ignore
  if (pending || stations.length === 0) return null;
  return (
    <section className={css.part} aria-label={t('org.board.sensors')}>
      <h2>
        {t('org.board.sensors')} <Around />
      </h2>
      <p>
        <span className={css.big}>{formatNumber(well, lang)}</span> {t('org.board.sending', { count: stations.length })}
      </p>
      <span className={css.meter} style={{ display: 'block', background: silent.length > 0 ? 'var(--state-warning)' : undefined }} aria-hidden="true">
        <span style={{ width: `${(well / stations.length) * 100}%`, '--tone': 'var(--emerald)' } as CSSProperties} />
      </span>
      {silent.length > 0 && <small>{t('org.board.silent', { names, more: silent.length > 2 ? ` +${silent.length - 2}` : '' })}</small>}
    </section>
  );
}
