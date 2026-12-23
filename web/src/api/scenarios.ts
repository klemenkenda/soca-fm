// What-if scenarios: saved assumptions, their runs and results (docs/SCENARIOS.md).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from './client';
import { retryRefused } from './refused';

export type Scenario = Schemas['Scenario'];
export type ScenarioSpec = Schemas['ScenarioNew']['spec'];
/** What lies inside a flood area or an outline: the type that has pages of its own so far. */
export type ExposureSpec = Extract<ScenarioSpec, { footprint: unknown }>;
export const isExposure = (spec: ScenarioSpec): spec is ExposureSpec => 'footprint' in spec;
export type ScenarioRun = Schemas['ScenarioRun'];
export type ScenarioRunItem = Schemas['ScenarioRunItem'];
export type ScenarioTotal = Schemas['ScenarioTotal'];
export type ScenarioResults = Schemas['ScenarioResults'];
export type ResultRow = Schemas['ScenarioResultRow'];
export type RoadBreaks = Schemas['RoadBreaks'];
export type RoadBreak = Schemas['RoadBreak'];

const POLL_MS = 2_000;

export const underWay = (status: string | null | undefined) => status === 'queued' || status === 'running';

const langOf = (lang: string) => (lang === 'sl' ? 'sl' : 'en');

/** The names of the types and of their indicators, in the language asked for. */
export function useScenarioTypes(lang: string) {
  return useQuery({
    queryKey: ['scenario-types', lang],
    queryFn: () => unwrap(api.GET('/api/v1/scenario-types', { params: { query: { lang: langOf(lang) } } })),
    staleTime: Infinity,
    select: (kinds) => ({
      kinds: new Map(kinds.items.map((k) => [k.code, k])),
      indicators: new Map(kinds.items.flatMap((k) => k.indicators).map((i) => [i.code, i])),
    }),
  });
}

/** The name of a section of a road, by its number. */
export function useRoadName(section: string) {
  return useQuery({
    queryKey: ['scenario-roads', section],
    queryFn: () => unwrap(api.GET('/api/v1/scenario-roads', { params: { query: { q: section } } })),
    staleTime: Infinity,
    select: (roads) => roads.items.find((r) => r.section === section)?.name,
  });
}

/** The state roads on which one break does the most. "Not found" for those who may not see it, and before the first list. */
export function useRoadBreaks(reading: RoadBreaks['reading'], facility: RoadBreaks['facility']) {
  return useQuery({
    queryKey: ['scenario-breaks', reading, facility],
    queryFn: () => unwrap(api.GET('/api/v1/scenario-breaks', { params: { query: { reading, facility } } })),
    staleTime: 3_600_000, // computed once a day at the most
    placeholderData: (before) => before, // the map stays while the next view loads
    refetchOnWindowFocus: false,
  });
}

export function useScenarios() {
  return useQuery({
    queryKey: ['scenarios'],
    queryFn: () => unwrap(api.GET('/api/v1/scenarios', { params: { query: { limit: 200 } } })),
    refetchInterval: (query) =>
      query.state.data?.items.some((s) => underWay(s.last_run_status)) ? 5 * POLL_MS : false,
  });
}

export function useScenario(id: number, enabled = true) {
  return useQuery({
    queryKey: ['scenario', id],
    queryFn: () =>
      // the client loosens the pairs of coordinates to lists; the cast gives them back
      unwrap(
        api.GET('/api/v1/scenarios/{scenario_id}', { params: { path: { scenario_id: id } } }),
      ) as Promise<Scenario>,
    enabled,
    // while a run is under way its state is asked for here, together with the list of runs
    refetchInterval: (query) => (query.state.data?.runs.some((r) => underWay(r.status)) ? POLL_MS : false),
  });
}

/** A finished run does not change any more. */
export function useScenarioResults(run: number | undefined, lang: string) {
  return useQuery({
    queryKey: ['scenario-results', run, lang],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/scenario-runs/{run_id}/results', {
          params: { path: { run_id: run! }, query: { lang: langOf(lang) } },
        }),
      ) as Promise<ScenarioResults>,
    enabled: run !== undefined,
    staleTime: Infinity,
  });
}

export interface ResultShape {
  geometry: { type: string; coordinates: unknown };
  properties: { indicator: string; entity_id: number | null };
}

/** The places of the facilities and the outline. The server logs every fetch as an export: once per run is enough. */
export function useScenarioShapes(run: number | undefined) {
  return useQuery({
    queryKey: ['scenario-shapes', run],
    queryFn: async () => {
      const found = await unwrap(
        api.GET('/api/v1/scenario-runs/{run_id}/results', {
          params: { path: { run_id: run! }, query: { format: 'geojson' } },
        }),
      );
      return (found as unknown as { features: ResultShape[] }).features;
    },
    enabled: run !== undefined,
    staleTime: Infinity,
    gcTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: retryRefused,
  });
}

export function useScenarioComparison(a: number, b: number) {
  return useQuery({
    queryKey: ['scenario-compare', a, b],
    queryFn: () =>
      unwrap(api.GET('/api/v1/scenario-runs/compare', { params: { query: { a, b } } })) as Promise<
        Schemas['ScenarioComparison']
      >,
    enabled: a > 0 && b > 0,
    staleTime: Infinity,
  });
}

const start = (id: number) =>
  unwrap(api.POST('/api/v1/scenarios/{scenario_id}/runs', { params: { path: { scenario_id: id } } }));

export function useSaveScenario() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas['ScenarioNew']) => unwrap(api.POST('/api/v1/scenarios', { body })),
    onSuccess: () => client.invalidateQueries({ queryKey: ['scenarios'] }),
  });
}

export function useRunScenario() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: start,
    onSettled: (_run, _error, id) =>
      Promise.all([
        client.invalidateQueries({ queryKey: ['scenario', id] }),
        client.invalidateQueries({ queryKey: ['scenarios'] }),
      ]),
  });
}
