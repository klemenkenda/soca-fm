// What is going on: the one reading that the situation board and its dashboard share, so that they never disagree.
// `useLive` asks for it, `useBoard` judges it. The demonstration (D-165) gives `useBoard` a day of the past instead.
import { useMemo } from 'react';

import {
  useAlerts,
  useBoardEvents,
  useExpected,
  useExposures,
  useMapBase,
  useOfficialWarnings,
  type Alert,
  type EventItem,
  type OfficialPage,
  type MapBase,
  type Within,
} from '../../api/queries';
import { useNow } from '../../hooks';
import { glyphOf } from '../alerts/kinds';
import { useCuts } from '../cuts/useCuts';
import { START } from '../exposure/choice';
import { inBox } from '../overview/geo';
import { useRoadWeather, type RoadPoint } from '../roadWeather/useRoadWeather';
import { loadOf } from './load';
import { centreOf, kindOf, SHOWN_TYPES, within, type Kind } from './marks';
import { officialOf } from './official';
import { EXTENT, mostAtRisk, RISKS, risksNow, strengths, type RowsOf } from './risks';

const HOUR = 3_600_000;
/** What began, or was first told, less than this ago is new. */
const NEW = HOUR;

export type Municipality = MapBase['municipalities'][number];

export interface LiveAlert {
  alert: Alert;
  /** radiation above a warning level: before everything else, for as long as it lasts */
  urgent: boolean;
  fresh: boolean;
}
export interface LiveEvent {
  event: EventItem;
  kind: Kind;
  lon: number;
  lat: number;
  fresh: boolean;
  /** the source says that it has ended */
  over: boolean;
}

export const isUrgent = (a: Alert) => a.class === 'hazard' && a.level !== 'info' && glyphOf(a) === 'radiation';

/** Radiation first, then alarms, then what is newest. */
export function byUrgency(a: Alert, b: Alert): number {
  const rank = (x: Alert) => (isUrgent(x) ? 2 : 0) + (x.level === 'alarm' ? 1 : 0);
  return rank(b) - rank(a) || Date.parse(b.opened_at) - Date.parse(a.opened_at);
}

/** Kilometres between two places, near enough within a country. */
export function kmBetween(a: { lon: number; lat: number }, b: { lon: number; lat: number }): number {
  const k = Math.cos((((a.lat + b.lat) / 2) * Math.PI) / 180);
  return 111.2 * Math.hypot(a.lat - b.lat, (a.lon - b.lon) * k);
}

/** What the board is made of. Every list keeps its identity until it changes. */
export interface Feed {
  now: number;
  base?: MapBase;
  alerts?: Alert[];
  expected?: Alert[];
  official?: OfficialPage;
  /** of the last 24 hours, the newest first */
  events?: EventItem[];
  /** the values are means of a day, and the board says so; at what hour an alert began is not known, so none is new */
  daily?: boolean;
}

/** What the board draws of it: the same rules for the present and for a day of the past. */
export function useBoard({ now, base, alerts: opened, expected: awaited, official: areas, events: told, daily = false }: Feed) {
  const minute = Math.floor(now / 60_000) * 60_000; // what is new is judged by the minute
  const municipalities = useMemo(
    () => new Map<number, Municipality>((base?.municipalities ?? []).map((m) => [m.entity_id, m])),
    [base],
  );
  const centres = useMemo(
    () => new Map([...municipalities].map(([id, m]) => [id, centreOf(m.geometry)])),
    [municipalities],
  );
  const municipalityAt = useMemo(
    () => (lon: number, lat: number) => [...municipalities.values()].find((m) => within(lon, lat, m.geometry)),
    [municipalities],
  );

  const alerts = useMemo(
    () =>
      (opened ?? [])
        .filter((a) => a.level !== 'info')
        .sort(byUrgency)
        .map((alert): LiveAlert => ({
          alert,
          urgent: isUrgent(alert),
          fresh: !daily && Date.parse(alert.opened_at) > minute - NEW,
        })),
    [opened, daily, minute],
  );

  /** thresholds that the forecasts expect to be passed, the soonest first; they have not happened */
  const expected = useMemo(
    () =>
      (awaited ?? [])
        .filter((a) => a.expected)
        .sort((a, b) => Date.parse(a.expected!.from) - Date.parse(b.expected!.from))
        .map((alert): LiveAlert => ({ alert, urgent: false, fresh: Date.parse(alert.opened_at) > minute - NEW })),
    [awaited, minute],
  );

  const official = useMemo(() => officialOf(areas, minute), [areas, minute]);

  const events = useMemo(
    () =>
      (told ?? []).flatMap((event): LiveEvent[] => {
        const kind = kindOf(event);
        if (!kind) return [];
        // an incident known by its municipality only stands in the middle of it
        const at =
          event.lon != null && event.lat != null
            ? ([event.lon, event.lat] as const)
            : centres.get(event.entity_id ?? 0);
        if (!at || !inBox(at[0], at[1])) return [];
        const over = event.attrs.open === false || (event.t_end != null && Date.parse(event.t_end) < minute);
        const known = Math.max(Date.parse(event.t_start), Date.parse(event.first_seen));
        return [{ event, kind, lon: at[0], lat: at[1], over, fresh: !over && known > minute - NEW }];
      }),
    [told, centres, minute],
  );

  /** municipality -> its interventions of the last 24 hours, by its size */
  const loads = useMemo(() => loadOf(events, municipalities, minute), [events, municipalities, minute]);

  const strong = useMemo(
    () => strengths(centres, official, [...alerts, ...expected].map((a) => a.alert), municipalityAt),
    [centres, official, alerts, expected, municipalityAt],
  );
  // the extent shown first, and those that what goes on stands for
  const wanted = useMemo(
    () =>
      RISKS.flatMap((risk) =>
        [...new Set([START[risk], ...[...strong[risk].values()].map((s) => EXTENT[risk][s])])].map((degree) => ({ risk, degree })),
      ),
    [strong],
  );
  const exposures = useExposures(wanted);
  const { risks, nowAtRisk } = useMemo(() => {
    const rowsOf: RowsOf = (risk, degree) =>
      exposures.items[wanted.findIndex((x) => x.risk === risk && x.degree === degree)];
    return { risks: mostAtRisk(rowsOf), nowAtRisk: risksNow(rowsOf, strong) };
  }, [exposures.items, wanted, strong]);

  return {
    base,
    daily,
    now,
    alerts,
    expected,
    official,
    events,
    loads,
    /** the standing risks, whatever goes on */
    risks,
    /** those that something going on makes matter */
    nowAtRisk,
    centres,
    municipalities,
    municipalityAt,
    failed: exposures.isError,
  };
}
/** What `BoardPicture` takes. Whatever the board shows besides comes in here, so that the demonstration can leave it out. */
export type BoardData = ReturnType<typeof useBoard> & {
  /** power cuts, for who may see them (D-167) */
  power?: ReturnType<typeof useCuts>;
  /** fog and other dangerous weather on the roads */
  road?: RoadPoint[];
  /** there were more events than were read: how many the board has */
  onlyNewest?: number;
};

/** The present: asked for here and nowhere else. Of these municipalities only, when they are given. */
export function useLive(lang: string, municipality?: Within) {
  const base = useMapBase();
  const alertQuery = useAlerts(['hazard'], lang, true, municipality);
  const expectedQuery = useExpected(lang, municipality);
  const now = useNow();
  // by the quarter of an hour: the question stays the same for a while, and so does its answer in the cache
  const quarter = Math.floor(now / (HOUR / 4)) * (HOUR / 4);
  const eventQuery = useBoardEvents(SHOWN_TYPES, new Date(quarter - 24 * HOUR).toISOString(), municipality);
  const officialQuery = useOfficialWarnings(new Date(quarter).toISOString(), municipality);
  const board = useBoard({
    now,
    base: base.data,
    alerts: alertQuery.data?.items,
    expected: expectedQuery.data?.items,
    official: officialQuery.data,
    events: eventQuery.data?.items,
  });
  const power = useCuts({ centres: board.centres, municipality });
  const road = useRoadWeather(true, municipality);
  const queries = [base, alertQuery, eventQuery, officialQuery, expectedQuery];
  return {
    ...board,
    power,
    road: road.points,
    onlyNewest: eventQuery.data?.next ? eventQuery.data.items.length : undefined,
    credits: [alertQuery, officialQuery, expectedQuery, eventQuery].flatMap((q) => q.data?.attribution ?? []),
    loading: alertQuery.isPending || eventQuery.isPending || officialQuery.isPending || expectedQuery.isPending,
    failed: board.failed || power.failed || road.failed || queries.some((q) => q.isError),
  };
}
