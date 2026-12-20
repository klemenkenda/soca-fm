// What the pages ask of the API. One interval per query key; hidden tabs do not poll.
import { QueryCache, QueryClient, MutationCache, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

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
