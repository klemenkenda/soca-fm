// What is going on now: the one reading that the situation board and its dashboard share, so that they never disagree.
import { useMemo } from 'react';

import {
  useAlerts,
  useBoardEvents,
  useExpected,
  useExposure,
  useMapBase,
  useOfficialWarnings,
  type Alert,
  type EventItem,
  type ExposureItem,
  type MapBase,
} from '../../api/queries';
import { useNow } from '../../hooks';
import { glyphOf } from '../alerts/kinds';
import { START } from '../exposure/choice';
import { inBox } from '../overview/geo';
import { centreOf, kindOf, SHOWN_TYPES, within, type Kind, type Risk } from './marks';
import { officialOf } from './official';

const HOUR = 3_600_000;
/** What began, or was first told, less than this ago is new. */
const NEW = HOUR;
/** So many municipalities a risk, those with the most people. */
const EACH = 5;
export const RISKS: Risk[] = ['flood', 'landslide', 'wildfire'];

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
export interface StandingRisk {
  risk: Risk;
  row: ExposureItem;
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

export function useLive(lang: string) {
  const base = useMapBase();
  const alertQuery = useAlerts(['hazard'], lang);
  const expectedQuery = useExpected(lang);
  const now = useNow();
  // by the quarter of an hour: the question stays the same for a while, and so does its answer in the cache
  const quarter = Math.floor(now / (HOUR / 4)) * (HOUR / 4);
  const since = new Date(quarter - 24 * HOUR).toISOString();
  const minute = Math.floor(now / 60_000) * 60_000; // what is new is judged by the minute
  const eventQuery = useBoardEvents(SHOWN_TYPES, since);
  const officialQuery = useOfficialWarnings(new Date(quarter).toISOString());
  const flood = useExposure('flood', START.flood, 'municipality');
  const landslide = useExposure('landslide', START.landslide, 'municipality');
  const wildfire = useExposure('wildfire', START.wildfire, 'municipality');

  const municipalities = useMemo(
    () => new Map<number, Municipality>((base.data?.municipalities ?? []).map((m) => [m.entity_id, m])),
    [base.data],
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
      (alertQuery.data?.items ?? [])
        .filter((a) => a.level !== 'info')
        .sort(byUrgency)
        .map((alert): LiveAlert => ({
          alert,
          urgent: isUrgent(alert),
          fresh: Date.parse(alert.opened_at) > minute - NEW,
        })),
    [alertQuery.data, minute],
  );

  /** thresholds that the forecasts expect to be passed, the soonest first; they have not happened */
  const expected = useMemo(
    () =>
      (expectedQuery.data?.items ?? [])
        .filter((a) => a.expected)
        .sort((a, b) => Date.parse(a.expected!.from) - Date.parse(b.expected!.from))
        .map((alert): LiveAlert => ({ alert, urgent: false, fresh: Date.parse(alert.opened_at) > minute - NEW })),
    [expectedQuery.data, minute],
  );

  const official = useMemo(() => officialOf(officialQuery.data, minute), [officialQuery.data, minute]);

  const events = useMemo(
    () =>
      (eventQuery.data?.items ?? []).flatMap((event): LiveEvent[] => {
        const kind = kindOf(event);
        if (!kind) return [];
        // an incident known by its municipality only stands in the middle of it
        const at =
          event.lon != null && event.lat != null
            ? ([event.lon, event.lat] as const)
            : centres.get(event.entity_id ?? 0);
        if (!at || !inBox(at[0], at[1])) return [];
        const over = event.attrs.open === false || (event.t_end != null && Date.parse(event.t_end) < minute);
        const told = Math.max(Date.parse(event.t_start), Date.parse(event.first_seen));
        return [{ event, kind, lon: at[0], lat: at[1], over, fresh: !over && told > minute - NEW }];
      }),
    [eventQuery.data, centres, minute],
  );

  const risks = useMemo(() => {
    const rows = { flood: flood.data?.items, landslide: landslide.data?.items, wildfire: wildfire.data?.items };
    const ranked = RISKS.map((risk) =>
      (rows[risk] ?? [])
        .filter((r) => (r.people ?? 0) > 0)
        .sort((a, b) => b.people! - a.people!)
        .slice(0, EACH),
    );
    // in turn, one of each risk, so that none takes the room of the others
    return Array.from({ length: EACH }, (_, i) =>
      RISKS.flatMap((risk, k): StandingRisk[] => {
        const row = ranked[k]![i];
        return row ? [{ risk, row }] : [];
      }),
    ).flat();
  }, [flood.data, landslide.data, wildfire.data]);

  const queries = [base, alertQuery, eventQuery, officialQuery, expectedQuery, flood, landslide, wildfire];
  return {
    base: base.data,
    now,
    alerts,
    expected,
    official,
    events,
    risks,
    centres,
    municipalities,
    municipalityAt,
    credits: [alertQuery, officialQuery, expectedQuery, eventQuery].flatMap((q) => q.data?.attribution ?? []),
    loading: alertQuery.isPending || eventQuery.isPending || officialQuery.isPending || expectedQuery.isPending,
    failed: queries.some((q) => q.isError),
  };
}
