// What the pages ask of the API. One interval per query key; hidden tabs do not poll.
import {
  MutationCache,
  QueryCache,
  QueryClient,
  queryOptions,
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { onlyWorst } from '../components/alerts/worst';
import { api, ApiError, unwrap, type Schemas } from './client';
import { retry, retryDelay } from './refused';
import type { paths } from './schema';

export type Me = Schemas['Me'];
export type Role = NonNullable<Me['role']>;

type Unauthorised = () => void;

/** The store of answers. `onUnauthorised` is called when any request is answered with 401. */
export function createQueryClient(onUnauthorised: Unauthorised): QueryClient {
  const seen = (error: unknown) => {
    if (error instanceof ApiError && error.status === 401) onUnauthorised();
  };
  return new QueryClient({
    queryCache: new QueryCache({ onError: seen }),
    mutationCache: new MutationCache({ onError: seen }),
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        refetchIntervalInBackground: false,
        retry,
        retryDelay,
      },
    },
  });
}

export function useMe(more: { refetchInterval?: number } = {}) {
  return useQuery({
    ...more,
    queryKey: ['me'],
    queryFn: () => unwrap(api.GET('/api/v1/auth/me')),
    staleTime: 60_000,
  });
}

export function useProviders() {
  return useQuery({
    queryKey: ['providers'],
    queryFn: () => unwrap(api.GET('/api/v1/auth/providers')),
    staleTime: 300_000,
  });
}

export function useLogout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/auth/logout')),
    // Everything that was fetched belonged to the person who left.
    onSuccess: () => client.resetQueries(),
  });
}

export function useReady() {
  return useQuery({
    queryKey: ['ready'],
    queryFn: () => unwrap(api.GET('/api/v1/ready')),
    refetchInterval: 30_000,
  });
}

export type Status = Schemas['Status'];
export type StatusPart = Schemas['StatusPart'];
export type State = StatusPart['state'];

/** How often the pages of operations ask again (milliseconds); the pages say it beside their tabs. */
export const EVERY = { status: 30_000, jobs: 30_000, machines: 30_000, ingest: 30_000, flow: 300_000, history: 60_000, missing: 300_000 } as const;

/** Every part of the system, every live feed and every source, each with its state. */
export function useStatus(enabled = true) {
  return useQuery({
    queryKey: ['status'],
    queryFn: () => unwrap(api.GET('/api/v1/status')),
    enabled,
    refetchInterval: EVERY.status,
  });
}

export type ForecastGroup = Schemas['ForecastGroup'];
export type ForecastCurve = Schemas['ForecastCurve'];

/** What is forecast, by group, with the accuracy of its model. */
export function useForecastGroups(enabled = true) {
  return useQuery({
    queryKey: ['forecasts'],
    queryFn: () => unwrap(api.GET('/api/v1/forecasts')),
    enabled,
    staleTime: 300_000,
  });
}

/** Entity ids of municipalities: only what lies in them. Whoever sees a source in their own area only gets nothing of it
 * without naming the area, so a page about a part of the country always gives this. Undefined: the whole country. */
export type Within = number[] | undefined;

/** Of a municipality each intervention once: the live list and the yearly report both have it. */
const onceIn = (municipality?: Within) => (municipality ? true : undefined);

/** Two weeks per series of a group, for the small charts. */
export function useForecastCurves(group: string, municipality?: Within) {
  return useQuery({
    queryKey: ['forecast-curves', group, municipality],
    queryFn: () => unwrap(api.GET('/api/v1/forecasts/{group}/curves', { params: { path: { group }, query: { municipality } } })),
    staleTime: 300_000,
    refetchInterval: 600_000,
  });
}

/** Apart from its hook, for a page that asks for several groups at once. */
export const forecastSeriesQuery = (group: string, lang: string, municipality?: Within) =>
  queryOptions({
    queryKey: ['forecast-series', group, lang, municipality],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/forecasts/{group}/series', { params: { path: { group }, query: { municipality, lang: lang === 'sl' ? 'sl' : 'en' } } }),
      ),
    staleTime: 300_000,
    refetchInterval: 600_000,
  });

export function useForecastSeries(group: string, municipality?: Within) {
  return useQuery(forecastSeriesQuery(group, useTranslation().i18n.language, municipality));
}

export function useSources(lang: string) {
  return useQuery({
    queryKey: ['sources', lang],
    queryFn: () => unwrap(api.GET('/api/v1/sources', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
    staleTime: 300_000,
  });
}

/** How many values and events came on each of the last days, the oldest first. */
export function useGrowth() {
  return useQuery({
    queryKey: ['growth'],
    queryFn: () => unwrap(api.GET('/api/v1/growth')),
    refetchInterval: 600_000,
    staleTime: 300_000,
  });
}

// ---------------------------------------------------------------- registry and data (plan 15 step B)

export type Series = Schemas['Series'];
export type SeriesData = Schemas['SeriesData'];

export function useQuantities(lang: string) {
  return useQuery({
    queryKey: ['quantities', lang],
    queryFn: () => unwrap(api.GET('/api/v1/quantities', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
    staleTime: 3_600_000,
    select: (page) => new Map(page.items.map((quantity) => [quantity.code, quantity])),
  });
}

export function useSource(name: string, lang: string) {
  return useQuery({
    queryKey: ['source', name, lang],
    queryFn: () =>
      unwrap(api.GET('/api/v1/sources/{name}', { params: { path: { name }, query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
    staleTime: 300_000,
  });
}

export type SeriesFilter = { source?: string; q?: string; domain?: string; quantity?: string; variable?: string };

/** Series by source, domain, quantity, variable or words, a page at a time. */
export function useSeriesList(filter: SeriesFilter, enabled = true) {
  return useInfiniteQuery({
    queryKey: ['series', filter],
    queryFn: ({ pageParam }) =>
      unwrap(api.GET('/api/v1/series', { params: { query: { ...filter, limit: 50, cursor: pageParam } } })),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next ?? undefined,
    enabled,
    staleTime: 300_000,
  });
}

export type Catalogue = Schemas['Catalogue'];
export type CatalogueGroup = Schemas['CatalogueGroup'];
export type CatalogueVariable = Schemas['CatalogueVariable'];

/** The catalogue's paths (domain, quantity, source) and, for a source, its variables. */
export function useCatalogue(filter: { q?: string; source?: string; quantity?: string }) {
  return useQuery({
    queryKey: ['catalogue', filter],
    queryFn: () => unwrap(api.GET('/api/v1/catalogue', { params: { query: filter } })),
    staleTime: 300_000,
    placeholderData: (before) => before, // the graph stays while the next selection loads
  });
}

/** The address of a Parquet download of what a filter selects (for those who may download). */
export function downloadUrl(filter: SeriesFilter & { series?: number[] }): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filter)) {
    if (Array.isArray(value)) value.forEach((v) => params.append(key, String(v)));
    else if (value) params.set(key, value);
  }
  return `/api/v1/download?${params.toString()}`;
}

export function useEntitySearch(q: string, lang: string, municipalities?: number[]) {
  return useQuery({
    queryKey: ['entities', q, lang, municipalities ?? null],
    // asked without `format`, the answer is the JSON page, never GeoJSON; `match`: exact names first
    queryFn: () =>
      unwrap(api.GET('/api/v1/entities', { params: { query: { q, limit: 50, order: 'match', municipality: municipalities } } })) as Promise<Schemas['EntityPage']>,
    enabled: q.length >= 2,
    staleTime: 300_000,
  });
}

/** Every type of entity, with how many there are and how many have a place. */
export function useEntityTypes(lang: string, municipalities?: number[]) {
  return useQuery({
    queryKey: ['entity-types', lang, municipalities ?? null],
    queryFn: () =>
      unwrap(api.GET('/api/v1/entities/types', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en', municipality: municipalities } } })),
    staleTime: 300_000,
  });
}

export function useEntity(id: number, lang: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ['entity', id, lang],
    queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}', { params: { path: { entity_id: id } } })),
    refetchInterval: 60_000,
  });
}

/** The area now of a lake that comes and goes (`water_today` among its attributes). */
export function useWaterNow(id: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ['water', id],
    queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}/water', { params: { path: { entity_id: id } } })),
    refetchInterval: 60_000,
  });
}

export function useSeries(id: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ['series', id],
    queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}', { params: { path: { series_id: id } } })),
    refetchInterval: 60_000,
  });
}

/** Several series with their latest values, in one call. */
export function useLatestOf(ids: number[]) {
  return useQuery({
    queryKey: ['series-latest', ids],
    queryFn: () => unwrap(api.GET('/api/v1/series/latest', { params: { query: { id: ids } } })),
    refetchInterval: 60_000,
    placeholderData: (before) => before, // in the editor another number joins them
  });
}

export function useSeriesData(id: number, start: string, end: string) {
  return useQuery({
    queryKey: ['series-data', id, start, end],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/series/{series_id}/data', {
          params: { path: { series_id: id }, query: { start, end, resolution: 'auto', max_points: 1500 } },
        }),
      ) as Promise<SeriesData>,
    staleTime: 60_000,
    placeholderData: (before) => before, // the old curve stays while another range loads
  });
}

/** All that a chart of the last `days` of a series shows, in one call. */
export function useSeriesChart(id: number, days: number, lang: string, maxPoints = 1500) {
  return useQuery({
    queryKey: ['series-chart', id, days, lang, maxPoints],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/series/{series_id}/chart', {
          params: { path: { series_id: id }, query: { days, max_points: maxPoints, lang: lang === 'sl' ? 'sl' : 'en' } },
        }),
      ),
    refetchInterval: 60_000,
    // the old curve stays while another range loads, but never under the name of another series
    placeholderData: (before) => (before?.series.series_id === id ? before : undefined),
  });
}

// ---------------------------------------------------------------- operations (operators only)
export function useOpsJobs() {
  return useQuery({
    queryKey: ['ops-jobs'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/jobs')),
    refetchInterval: EVERY.jobs,
  });
}

export type OpsMachines = Schemas['OpsMachines'];
export type OpsMachine = Schemas['OpsMachine'];

export function useOpsMachines() {
  return useQuery({
    queryKey: ['ops-machines'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/machines')),
    refetchInterval: EVERY.machines,
  });
}

export function useOpsIngest() {
  return useQuery({
    queryKey: ['ops-ingest'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/ingest', { params: { query: { limit: 30 } } })),
    refetchInterval: EVERY.ingest,
  });
}

export type HistoryDownload = Schemas['HistoryDownload'];

/** The downloads of history: the parts are counted every half hour, what each one does now every minute. */
export function useOpsHistory() {
  return useQuery({
    queryKey: ['ops-history'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/history')),
    refetchInterval: EVERY.history,
  });
}

export type OpsMissing = Schemas['OpsMissing'];
export type OpsMissingRow = Schemas['OpsMissingRow'];
export type OpsMissingCell = Schemas['OpsMissingCell'];
export type MissingSpan = OpsMissing['span'];
export type MissingUnit = OpsMissing['unit'];

export type SilentStation = Schemas['OpsSilentStation'];
/** Official live stations without a value for more than a day. */
export function useOpsSilent() {
  return useQuery({
    queryKey: ['ops-silent'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/silent-stations')),
    refetchInterval: EVERY.missing,
  });
}

/** What came of what was due, by source; counted each hour. */
export function useOpsMissing(span: MissingSpan) {
  return useQuery({
    queryKey: ['ops-missing', span],
    queryFn: () => unwrap(api.GET('/api/v1/ops/missing', { params: { query: { span } } })),
    refetchInterval: EVERY.missing,
    placeholderData: (before) => before,
  });
}

/** The places of a source with something missing between two days (the second one not included). */
export function useOpsMissingOf(source: string, feed: string, unit: MissingUnit, since: string, until: string) {
  return useQuery({
    queryKey: ['ops-missing-of', source, feed, unit, since, until],
    queryFn: () =>
      unwrap(api.GET('/api/v1/ops/missing/{source}', { params: { path: { source }, query: { feed, unit, since, until } } })),
    staleTime: 300_000,
  });
}

/** The last 24 hours by source; without a source all of them, with one its places. */
export function useOpsMissingHours() {
  return useQuery({
    queryKey: ['ops-missing-hours'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/missing-hours')),
    refetchInterval: EVERY.missing,
  });
}

export function useOpsMissingHoursOf(source: string, feed: string) {
  return useQuery({
    queryKey: ['ops-missing-hours', source, feed],
    queryFn: () => unwrap(api.GET('/api/v1/ops/missing-hours/{source}', { params: { path: { source }, query: { feed } } })),
    refetchInterval: EVERY.missing,
  });
}

/** The series of a place with something missing in the last 31 days. */
export function useOpsMissingAt(place: number) {
  return useQuery({
    queryKey: ['ops-missing-at', place],
    queryFn: () => unwrap(api.GET('/api/v1/ops/missing-at/{entity_id}', { params: { path: { entity_id: place } } })),
    staleTime: 300_000,
  });
}

export function useOpsFlow() {
  return useQuery({
    queryKey: ['ops-flow'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/flow')),
    refetchInterval: EVERY.flow,
  });
}

export function useOpsLog(name: string | undefined) {
  return useQuery({
    queryKey: ['ops-log', name],
    queryFn: () =>
      unwrap(api.GET('/api/v1/ops/jobs/{name}/log', { params: { path: { name: name! }, query: { lines: 80 } } })),
    enabled: !!name,
    refetchInterval: 15_000,
  });
}

// ---------------------------------------------------------------- the overview
export type MapBase = Schemas['MapBase'];
export type LatestItem = Schemas['LatestItem'];
export type EventSummary = Schemas['EventSummary'];
export type EventItem = Schemas['Event'];

/** Outlines of the country, its municipalities and its larger rivers: they hardly ever change. */
export function useMapBase() {
  return useQuery({
    queryKey: ['map-base'],
    queryFn: () => unwrap(api.GET('/api/v1/map/base')),
    staleTime: Infinity,
    gcTime: Infinity,
  });
}

export function useMapRoads() {
  return useQuery({
    queryKey: ['map-roads'],
    queryFn: () => unwrap(api.GET('/api/v1/map/roads')),
    staleTime: Infinity,
    gcTime: Infinity,
  });
}

/** The electricity grid, asked for only when its map is chosen. */
export function useMapGrid(on: boolean) {
  return useQuery({
    queryKey: ['map-grid'],
    queryFn: () => unwrap(api.GET('/api/v1/map/grid')),
    enabled: on,
    staleTime: Infinity,
  });
}

/** The supply areas of drinking water with their approximate places, asked for only when their layer is on. */
export function useWaterAreas(on: boolean) {
  return useQuery({
    queryKey: ['map-water-areas'],
    queryFn: () => unwrap(api.GET('/api/v1/map/water-areas')),
    enabled: on,
    staleTime: Infinity,
  });
}

/** The newest value of a quantity at every place that measures it. */
export function useLatest(quantity: string | undefined) {
  return useQuery({
    queryKey: ['latest', quantity],
    queryFn: () => unwrap(api.GET('/api/v1/latest', { params: { query: { quantity: quantity! } } })),
    enabled: !!quantity,
    refetchInterval: 120_000,
    placeholderData: (before, query) => (query?.queryKey[1] === quantity ? before : undefined),
  });
}

/** Counts of events by type and hour and by type and grid cell, over the last days. */
export function useEventSummary(days: number, municipality?: Within) {
  return useQuery({
    queryKey: ['event-summary', days, municipality],
    queryFn: () => unwrap(api.GET('/api/v1/events/summary', { params: { query: { days, municipality, once: onceIn(municipality) } } })),
    refetchInterval: 300_000,
  });
}

/** The vocabulary of event types in the reader's language, by code. */
export function useEventTypes(lang: string) {
  return useQuery({
    queryKey: ['event-types', lang],
    queryFn: () =>
      unwrap(api.GET('/api/v1/events/types', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
    staleTime: 3_600_000,
    select: (page) => new Map(page.items.map((type) => [type.code, type])),
  });
}

const PAGE = 1000; // what the API gives at once as JSON
const PAGES = 10; // the busiest day so far, 4 August 2023, had 5,793 interventions alone

/** The events of some types that began in a time, one by one, newest first; `least` severity for each group of types.
 * `more`: there were still others, and the oldest are missing. Nothing is asked before `start` is known. */
export function useEventsBetween(groups: { types: string[]; least?: number }[], start: string | undefined, end: string, municipality?: Within) {
  return useQueries({
    queries: groups.map(({ types, least }) => ({
      queryKey: ['events-between', types.join(), least, start, end, municipality],
      enabled: start !== undefined,
      queryFn: async () => {
        const items: Schemas['Event'][] = [];
        const attribution: Schemas['EventPage']['attribution'] = [];
        let cursor: string | undefined;
        for (let page = 0; page < PAGES; page++) {
          const got = (await unwrap(
            api.GET('/api/v1/events', { params: { query: { type: types, start, end, municipality, once: onceIn(municipality), min_severity: least, limit: PAGE, cursor } } }),
          )) as Schemas['EventPage'];
          items.push(...got.items);
          attribution.push(...got.attribution);
          cursor = got.next ?? undefined;
          if (!cursor) break;
        }
        return { items, attribution, more: cursor !== undefined };
      },
      refetchInterval: 120_000,
      placeholderData: <T,>(before: T | undefined) => before,
    })),
    combine: (answers) => ({
      items: answers.flatMap((a) => a.data?.items ?? []),
      attribution: answers.flatMap((a) => a.data?.attribution ?? []),
      more: answers.some((a) => a.data?.more),
      isPending: answers.some((a) => a.isPending),
      isError: answers.some((a) => a.isError),
    }),
  });
}

/** The earthquakes since a time, each with its place and magnitude. */
export function useQuakes(start: string, enabled = true) {
  return useQuery({
    queryKey: ['quakes', start],
    queryFn: () =>
      unwrap(api.GET('/api/v1/events', { params: { query: { type: ['earthquake'], start, limit: 500 } } })) as Promise<Schemas['EventPage']>,
    enabled,
    refetchInterval: 300_000,
  });
}

export type MapSites = Schemas['MapSites'];
export type MapSite = Schemas['MapSite'];

/** Every place with series the caller may see, for the map page. */
export function useMapSites(municipalities?: number[]) {
  return useQuery({
    queryKey: ['map-sites', municipalities ?? null],
    queryFn: () => unwrap(api.GET('/api/v1/map/sites', { params: { query: { municipality: municipalities } } })),
    staleTime: 300_000,
  });
}

export type SeriesRule = Schemas['SeriesRule'];
export type ForecastRun = Schemas['ForecastRun'];

/** The warning and alarm lines of a series, from the alert rules. */
export function useThresholds(id: number, lang: string) {
  return useQuery({
    queryKey: ['series-rules', id, lang],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/series/{series_id}/rules', {
          params: { path: { series_id: id }, query: { lang: lang === 'sl' ? 'sl' : 'en' } },
        }),
      ),
    staleTime: 3_600_000,
  });
}

/** The newest forecast of a series by the model shown for it, and that model's evaluation. */
export function useForecast(id: number, enabled = true) {
  return useQuery({
    queryKey: ['series-forecast', id],
    queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/forecast', { params: { path: { series_id: id } } })),
    enabled,
    staleTime: 600_000,
  });
}

export type Alert = Schemas['Alert'];
type AlertClass = 'hazard' | 'values' | 'data' | 'system';

/** Thresholds that the forecasts expect to be passed, the soonest first. They have not happened. */
export function useExpected(lang: string, municipality?: Within) {
  return useQuery({
    queryKey: ['expected', lang, municipality],
    queryFn: () =>
      unwrap(api.GET('/api/v1/forecasts/warnings', { params: { query: { municipality, lang: lang === 'sl' ? 'sl' : 'en' } } })),
    refetchInterval: 300_000,
    staleTime: 120_000,
  });
}

const standing = (page: Schemas['AlertPage']) => ({ ...page, items: onlyWorst(page.items) });

/** The open alerts of the given classes (all but hazard: operators only), alarms and newest first. Of those for a hazard
 * at one series only the most serious. */
export function useAlerts(classes: AlertClass[], lang: string, enabled = true, municipality?: Within) {
  return useQuery({
    queryKey: ['alerts', classes.join(','), lang, municipality],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/alerts', {
          params: { query: { state: 'open', class: classes, municipality, limit: 500, lang: lang === 'sl' ? 'sl' : 'en' } },
        }),
      ),
    select: standing,
    enabled,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

/** Values of a series for looking at it as a whole: the finest resolution that stays under the limit. */
export function useSeriesSample(id: number, start: string, end: string, maxPoints: number, enabled = true) {
  return useQuery({
    queryKey: ['series-sample', id, start, end, maxPoints],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/series/{series_id}/data', {
          params: { path: { series_id: id }, query: { start, end, resolution: 'auto', max_points: maxPoints } },
        }),
      ) as Promise<SeriesData>,
    enabled,
    staleTime: 300_000,
  });
}

export type AlertFilter = {
  state: 'open' | 'closed' | 'all';
  classes: AlertClass[];
  min_level?: 'warning' | 'alarm';
  /** entity ids: only what lies there */
  municipality?: number[];
};

/** Alerts by state, class and level, the newest first, a page at a time. */
export function useAlertList(filter: AlertFilter, lang: string, enabled = true) {
  return useInfiniteQuery({
    enabled,
    queryKey: ['alert-list', filter, lang],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET('/api/v1/alerts', {
          params: {
            query: {
              state: filter.state,
              class: filter.classes,
              min_level: filter.min_level,
              municipality: filter.municipality,
              limit: 100,
              cursor: pageParam,
              lang: lang === 'sl' ? 'sl' : 'en',
            },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next ?? undefined,
    refetchInterval: 120_000,
  });
}

/** The open hazard alerts as one item per quantity and region; asked for only where it is shown. */
export function useAlertAreas(minLevel: AlertFilter['min_level'], lang: string, enabled: boolean) {
  return useQuery({
    queryKey: ['alert-areas', minLevel, lang],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/alerts/areas', {
          params: { query: { by: 'region', min_level: minLevel, lang: lang === 'sl' ? 'sl' : 'en' } },
        }),
      ),
    enabled,
    refetchInterval: 120_000,
  });
}

export type MissingPlace = Schemas['MissingPlace'];
export type MissingSource = Schemas['MissingSource'];

/** The open alerts on missing data, one line per station or source; for operators. */
export function useMissing(lang: string, enabled = true) {
  return useQuery({
    queryKey: ['alerts-missing', lang],
    queryFn: () =>
      unwrap(api.GET('/api/v1/alerts/missing', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
    enabled,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

/** An operator's acknowledgement of open alerts, one or a group, with a note of what was seen or done. */
export function useAcknowledge() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ ids, note }: { ids: number[]; note: string }) => {
      if (ids.length === 1)
        await unwrap(api.POST('/api/v1/alerts/{alert_id}/ack', { params: { path: { alert_id: ids[0]! } }, body: { note } }));
      else await unwrap(api.POST('/api/v1/alerts/ack', { body: { alert_ids: ids, note } }));
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['alerts-missing'] });
      void client.invalidateQueries({ queryKey: ['alert-list'] });
      void client.invalidateQueries({ queryKey: ['alert-areas'] });
      void client.invalidateQueries({ queryKey: ['alerts'] });
    },
  });
}

// ---------------------------------------------------------------- dashboards (plan 15 part D)
export type DashboardSpec = Schemas['DashboardSpec'];
export type DashboardCard = Schemas['DashboardCard'];
export type DashboardWidget = DashboardSpec['widgets'][string];
export type DashboardChange = Schemas['DashboardChange'];

export function useDashboards(lang: string) {
  return useQuery({
    queryKey: ['dashboards', lang],
    queryFn: () => unwrap(api.GET('/api/v1/dashboards', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
  });
}

export function useDashboard(slug: string, lang: string, enabled = true) {
  return useQuery({
    queryKey: ['dashboard', slug, lang],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/dashboards/{slug}', {
          params: { path: { slug }, query: { lang: lang === 'sl' ? 'sl' : 'en' } },
        }),
      ),
    enabled,
    refetchInterval: 300_000, // a wall shows a new version by itself
  });
}

export type Indicator = Schemas['Indicator'];

/** What every indicator means; a definition changes only with a new version of the code. */
export function useIndicators(lang: string) {
  return useQuery({
    queryKey: ['indicators', lang],
    queryFn: () => unwrap(api.GET('/api/v1/indicators', { params: { query: { lang: lang === 'sl' ? 'sl' : 'en' } } })),
    staleTime: Infinity,
  });
}

export function useIndicator(code: string, lang: string) {
  return useQuery({
    queryKey: ['indicator', code, lang],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/indicators/{code}', {
          params: { path: { code }, query: { lang: lang === 'sl' ? 'sl' : 'en' } },
        }),
      ),
    refetchInterval: 60_000,
  });
}

export function useDashboardVersions(slug: string, enabled: boolean) {
  return useQuery({
    queryKey: ['dashboard-versions', slug],
    queryFn: () => unwrap(api.GET('/api/v1/dashboards/{slug}/versions', { params: { path: { slug } } })),
    enabled,
  });
}

export function useSaveDashboard() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ slug, body }: { slug: string; body: DashboardChange }) =>
      unwrap(api.PUT('/api/v1/dashboards/{slug}', { params: { path: { slug } }, body })),
    onSuccess: (_, { slug }) =>
      Promise.all([
        client.invalidateQueries({ queryKey: ['dashboards'] }),
        client.invalidateQueries({ queryKey: ['dashboard', slug] }),
        client.invalidateQueries({ queryKey: ['dashboard-versions', slug] }),
      ]),
  });
}

export interface EventFilter {
  /** entity ids: only what lies there */
  municipality?: number[];
  start?: string;
  bbox?: string;
  type?: string[];
}

/** The events that go on now, that come or that are over, page by page in the order of that phase. */
export function useEventPhase(phase: 'now' | 'coming' | 'over', filter: EventFilter) {
  return useInfiniteQuery({
    queryKey: ['events-phase', phase, filter],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET('/api/v1/events', { params: { query: { phase, limit: 100, ...filter, once: onceIn(filter.municipality), cursor: pageParam ?? undefined } } }),
      ) as Promise<Schemas['EventPage']>,
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next ?? null,
    refetchInterval: 120_000,
  });
}

// ---------------------------------------------------------------- the map's layers over the whole country
export type MapField = Schemas['MapField'];
export type LongPeriod = 'month' | 'year' | 'years3' | 'all';

const dataOf = <T>(results: { data: T | undefined }[]) => results.map((r) => r.data);

/** Events per cell over months and years, one answer for each type that is shown (undefined until it is there). */
export function useEventDensities(types: string[], period: LongPeriod | null, serious: ReadonlySet<string>, municipality?: Within) {
  return useQueries({
    queries: types.map((type) => {
      const min_severity = serious.has(type) ? 3 : undefined;
      return {
        queryKey: ['event-density', type, period, min_severity, municipality],
        queryFn: () =>
          unwrap(api.GET('/api/v1/events/density', { params: { query: { type, period: period!, min_severity, municipality, once: onceIn(municipality) } } })),
        enabled: period !== null,
        staleTime: 3600_000,
      };
    }),
    combine: dataOf<Schemas['EventDensity']>, // the same array until an answer changes
  });
}

export function useMapFields() {
  return useQuery({
    queryKey: ['map-fields'],
    queryFn: () => unwrap(api.GET('/api/v1/map/fields')),
    staleTime: 3600_000,
  });
}

export type ForecastModel = Schemas['ForecastModel'];
export type ForecastSeriesItem = Schemas['ForecastSeriesItem'];

export function useForecastModel(model: string) {
  return useQuery({
    queryKey: ['forecast-model', model],
    queryFn: () => unwrap(api.GET('/api/v1/forecasts/models/{model}', { params: { path: { model } } })),
    staleTime: 300_000,
  });
}

export type MapTraffic = Schemas['MapTraffic'];

/** Traffic now: counted speeds against the usual ones, and reported jams. Empty for who may not see them. */
export function useMapTraffic() {
  return useQuery({
    queryKey: ['map-traffic'],
    queryFn: () => unwrap(api.GET('/api/v1/map/traffic')),
    staleTime: 240_000,
    refetchInterval: 300_000,
  });
}

export function useMapField(id: string | null, period: string | undefined) {
  return useQuery({
    queryKey: ['map-field', id, period],
    queryFn: () => unwrap(api.GET('/api/v1/map/fields/{id}', { params: { path: { id: id! }, query: { period } } })),
    enabled: id !== null,
    staleTime: 300_000,
    refetchInterval: 600_000,
  });
}

// ---------------------------------------------------------------- exposure and the board (plan 16)

export type ExposureItem = Schemas['ExposureItem'];
export type ExposedBuilding = Schemas['ExposedBuilding'];
type ExposureQuery = NonNullable<paths['/api/v1/exposure']['get']['parameters']['query']>;
type BuildingsQuery = paths['/api/v1/exposure/buildings']['get']['parameters']['query'];

/** What lies in a hazard: by municipality, or by kind in the country or one municipality. Counted after an import. */
type Hazard = NonNullable<ExposureQuery['hazard']>;
type Extent = NonNullable<ExposureQuery['scenario']>;
const exposureOf = (
  hazard: Hazard,
  scenario: Extent,
  by: NonNullable<ExposureQuery['by']>,
  municipality: number | null = null,
) => ({
  queryKey: ['exposure', hazard, scenario, by, municipality],
  queryFn: () =>
    unwrap(
      api.GET('/api/v1/exposure', {
        params: { query: { hazard, scenario, by, municipality: municipality === null ? undefined : [municipality] } },
      }),
    ),
  staleTime: 3_600_000,
  refetchInterval: 3_600_000,
});

export function useExposure(
  hazard: Hazard,
  scenario: Extent,
  by: NonNullable<ExposureQuery['by']>,
  municipality: number | null = null,
  enabled = true,
) {
  return useQuery({ ...exposureOf(hazard, scenario, by, municipality), enabled });
}

const together = (all: { data?: Schemas['Exposure']; isError: boolean }[]) => ({
  items: all.map((x) => x.data?.items),
  isError: all.some((x) => x.isError),
});

/** The municipalities at several extents of the hazards, in the order asked. */
export function useExposures(wanted: { risk: Hazard; degree: Extent }[]) {
  return useQueries({ queries: wanted.map((x) => exposureOf(x.risk, x.degree, 'municipality')), combine: together });
}

/** The days of the past that the board can play for this caller; none for whoever may not see interventions. */
export function useDemoDays() {
  return useQuery({ queryKey: ['demo-days'], queryFn: () => unwrap(api.GET('/api/v1/demo/days')), staleTime: Infinity });
}

export function useDemoDay(day: string) {
  return useQuery({
    queryKey: ['demo-days', day],
    queryFn: () => unwrap(api.GET('/api/v1/demo/days/{day}', { params: { path: { day } } })),
    staleTime: Infinity,
  });
}

/** Every single building of a municipality in a hazard. The API gives them to admins only. */
export function useExposedBuildings(
  hazard: NonNullable<BuildingsQuery['hazard']>,
  scenario: NonNullable<BuildingsQuery['scenario']>,
  municipality: number | null,
  admin: boolean,
) {
  return useQuery({
    queryKey: ['exposed-buildings', hazard, scenario, municipality],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/exposure/buildings', {
          params: { query: { hazard, scenario, municipality: municipality!, limit: 20_000 } },
        }),
      ),
    enabled: admin && municipality !== null,
    staleTime: 3_600_000,
  });
}

/** Events as GeoJSON: with their outline. */
export interface OfficialPage {
  features: { id: number; geometry: { [key: string]: unknown } | null; properties: Omit<EventItem, 'event_id'> }[];
  attribution: Schemas['Credit'][];
}

/** ARSO's official warnings in force or announced at a time, with the outline of each area. */
export function useOfficialWarnings(at: string, municipality?: Within) {
  return useQuery({
    queryKey: ['official-warnings', at, municipality],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/events', {
          params: { query: { type: ['official_warning'], ends_after: at, municipality, format: 'geojson', limit: 1000 } },
        }),
      ) as unknown as Promise<OfficialPage>,
    refetchInterval: 60_000,
    placeholderData: (before) => before,
  });
}

/** Power cuts that go on now and those announced, the nearest first. Only for who may see them (`useCuts`). */
export function usePowerCuts(on: boolean, municipality?: Within) {
  return useQuery({
    queryKey: ['power-cuts', municipality],
    queryFn: async () => {
      const of = (phase: 'now' | 'coming') =>
        unwrap(api.GET('/api/v1/events', { params: { query: { type: ['power_cut'], phase, municipality, limit: 1000 } } })) as Promise<
          Schemas['EventPage']
        >;
      const [now, coming] = await Promise.all([of('now'), of('coming')]);
      return [...now.items, ...coming.items];
    },
    enabled: on,
    refetchInterval: 60_000,
    placeholderData: (before) => before,
  });
}

/** What of one type goes on now. */
export function useEventsNow(type: string, on: boolean, municipality?: Within) {
  return useQuery({
    queryKey: ['events-now', type, municipality],
    queryFn: () =>
      unwrap(api.GET('/api/v1/events', { params: { query: { type: [type], phase: 'now', municipality, limit: 500 } } })) as Promise<Schemas['EventPage']>,
    enabled: on,
    refetchInterval: 60_000,
  });
}

/** The events of some types since a time, for the board: all of them, page by page. One page is enough on nearly every
 * day; on 4 August 2023 it would have held only the last hours. */
export function useBoardEvents(types: string[], start: string, municipality?: Within) {
  return useQuery({
    queryKey: ['board-events', types.join(), start, municipality],
    queryFn: async () => {
      const page = (cursor?: string) =>
        unwrap(api.GET('/api/v1/events', { params: { query: { type: types, start, municipality, once: onceIn(municipality), limit: PAGE, cursor } } })) as Promise<
          Schemas['EventPage']
        >;
      const first = await page();
      const items = [...first.items];
      let next = first.next;
      for (let i = 1; next && i < PAGES; i++) {
        const more = await page(next);
        items.push(...more.items);
        next = more.next;
      }
      return { ...first, items, next };
    },
    refetchInterval: 60_000,
    placeholderData: (before) => before, // the next quarter of an hour must not empty the board
  });
}
