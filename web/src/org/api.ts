// The answers of the API about an organisation. Whoever may not see it gets a 404, as for one that does not exist.
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { api, ApiError, unwrap, type Schemas } from '../api/client';

// the client gives a box as a list of numbers, not as four
export type OrgAnswer = Omit<Schemas['Org'], 'bbox' | 'bbox_around'> & { bbox: number[]; bbox_around: number[] };
export type OrgSensors = Schemas['OrgSensors'];
export type OrgStation = OrgSensors['stations'][number];
export type OrgSeries = OrgStation['series'][number];
export type OrgSource = Schemas['OrgSource'];
export type SensorState = OrgStation['state'];

export function useOrgAnswer(slug: string) {
  const { i18n } = useTranslation();
  return useQuery({
    queryKey: ['org', slug, i18n.language],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}', { params: { path: { slug } } })),
    staleTime: 300_000,
    retry: (n, error) => !(error instanceof ApiError && error.status === 404) && n < 2,
  });
}

/** The stations of the municipality, or with those of its neighbours, and how each is doing. */
export function useOrgSensors(slug: string, area: OrgSensors['area']) {
  const { i18n } = useTranslation(); // the names of what is measured are in the reader's language
  return useQuery({
    queryKey: ['org-sensors', slug, area, i18n.language],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/sensors', { params: { path: { slug }, query: { area } } })),
    staleTime: 120_000,
    refetchInterval: 300_000,
  });
}

/** The sources that have something there, or that the portal's pages draw from. */
export function useOrgSources(slug: string) {
  const { i18n } = useTranslation();
  return useQuery({
    queryKey: ['org-sources', slug, i18n.language],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/sources', { params: { path: { slug } } })),
    staleTime: 300_000,
  });
}

/** The newest values of a quantity in these municipalities. */
export function useLatestIn(quantity: string, municipality: number[]) {
  return useQuery({
    queryKey: ['latest-in', quantity, ...municipality],
    queryFn: () => unwrap(api.GET('/api/v1/latest', { params: { query: { quantity, municipality } } })),
    refetchInterval: 120_000,
  });
}
