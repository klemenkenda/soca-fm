// What the pages ask of the API. One interval per query key; hidden tabs do not poll.
import {
  MutationCache,
  QueryCache,
  QueryClient,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';

import { api, ApiError, unwrap, type Schemas } from './client';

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
        // Asking again does not help when the API said no; it may when the network failed.
        retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
      },
    },
  });
}

export function useMe() {
  return useQuery({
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

export function useSources(lang: string) {
  return useQuery({
    queryKey: ['sources', lang],
    queryFn: () => unwrap(api.GET('/api/v1/sources')),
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

export function useSource(name: string) {
  return useQuery({
    queryKey: ['source', name],
    queryFn: () => unwrap(api.GET('/api/v1/sources/{name}', { params: { path: { name } } })),
    staleTime: 300_000,
  });
}

/** Series of a source or by part of the key, a page at a time. */
export function useSeriesList(filter: { source?: string; q?: string }, enabled = true) {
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

export function useEntitySearch(q: string, lang: string) {
  return useQuery({
    queryKey: ['entities', q, lang],
    // asked without `format`, the answer is the JSON page, never GeoJSON
    queryFn: () =>
      unwrap(api.GET('/api/v1/entities', { params: { query: { q, limit: 50 } } })) as Promise<Schemas['EntityPage']>,
    enabled: q.length >= 2,
    staleTime: 300_000,
  });
}

export function useEntity(id: number, lang: string) {
  return useQuery({
    queryKey: ['entity', id, lang],
    queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}', { params: { path: { entity_id: id } } })),
    refetchInterval: 60_000,
  });
}

export function useSeries(id: number) {
  return useQuery({
    queryKey: ['series', id],
    queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}', { params: { path: { series_id: id } } })),
    refetchInterval: 60_000,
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

/** The newest events in a box around a place: "lon,lat,lon,lat". */
export function useEventsNear(bbox: string | undefined) {
  return useQuery({
    queryKey: ['events-near', bbox],
    queryFn: () =>
      unwrap(api.GET('/api/v1/events', { params: { query: { bbox, limit: 10 } } })) as Promise<Schemas['EventPage']>,
    enabled: !!bbox,
    staleTime: 60_000,
  });
}

// ---------------------------------------------------------------- operations (operators only)
export function useOpsJobs() {
  return useQuery({ queryKey: ['ops-jobs'], queryFn: () => unwrap(api.GET('/api/v1/ops/jobs')), refetchInterval: 30_000 });
}

export type OpsMachines = Schemas['OpsMachines'];
export type OpsMachine = Schemas['OpsMachine'];

export function useOpsMachines() {
  return useQuery({ queryKey: ['ops-machines'], queryFn: () => unwrap(api.GET('/api/v1/ops/machines')), refetchInterval: 30_000 });
}

export function useOpsIngest() {
  return useQuery({
    queryKey: ['ops-ingest'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/ingest', { params: { query: { limit: 30 } } })),
    refetchInterval: 30_000,
  });
}

export function useOpsLog(name: string | undefined) {
  return useQuery({
    queryKey: ['ops-log', name],
    queryFn: () => unwrap(api.GET('/api/v1/ops/jobs/{name}/log', { params: { path: { name: name! }, query: { lines: 80 } } })),
    enabled: !!name,
    refetchInterval: 15_000,
  });
}
