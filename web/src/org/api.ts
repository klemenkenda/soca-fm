// The answers of the API about an organisation. Whoever may not see it gets a 404, as for one that does not exist.
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { ApiError, type Schemas } from '../api/client';
import type { Me } from '../api/queries';
import i18n from '../i18n';
import type { Box, Geometry } from './context';

type Credit = Schemas['Credit'];

export interface OrgAnswer {
  slug: string;
  /** Its name in the reader's language. */
  title: string;
  municipality: { entity_id: number; name: string };
  neighbours: { entity_id: number; name: string }[];
  bbox: Box;
  /** With the neighbours. */
  bbox_around: Box;
  /** The outline of the municipality, finer than that of the map of the country. */
  border: Geometry;
  /** Those that the caller may open, in their order. */
  dashboards: string[];
  /** The pages it has, in their order. */
  modules: string[];
  emblem: { url: string; alt: string } | null;
}
export type SensorState = 'works' | 'partly' | 'late' | 'silent' | 'off';
export interface OrgSeries {
  series_id: number;
  source: string;
  quantity: string | null;
  quantity_name: string | null;
  variable: string | null;
  name: string | null;
  unit: string | null;
  state: Exclude<SensorState, 'partly'>;
  /** Why it is off: it rests in this season, sent nothing for 90 days, or comes without a rhythm. */
  reason: null | 'season' | 'ended' | 'irregular';
  last_ts: string | null;
  last_value: number | null;
  flag: string | null;
  interval_s: number | null;
  late_after_s: number | null;
  silent_after_s: number | null;
  silent_since: string | null;
  share_30d: number | null;
  alerts: { alert_id: number; rule: string; title: string; level: string; opened_at: string }[];
}
export interface OrgStation {
  entity_id: number;
  name: string;
  type: string;
  kind: string | null;
  lon: number | null;
  lat: number | null;
  municipality_id: number;
  state: SensorState;
  last_ts: string | null;
  /** Only of a silent one. */
  silent_since: string | null;
  sources: { name: string; title: string; publisher: string | null; restricted: boolean }[];
  series: OrgSeries[];
}
export interface OrgSensors {
  at: string;
  area: 'own' | 'around';
  totals: { stations: number } & Record<SensorState, number>;
  /** False for a caller who may not see the alerts of the sensors; they are empty then. */
  alerts_shown: boolean;
  stations: OrgStation[];
  attribution: Credit[];
}

/** The portals that the reader may open. */
export const orgsOf = (me: Me | undefined): { slug: string; title: string }[] => (me as (Me & { orgs?: { slug: string; title: string }[] }) | undefined)?.orgs ?? [];

async function ask<T>(path: string): Promise<T> {
  const response = await globalThis.fetch(new Request(new URL(`/api/v1/${path}`, window.location.origin), { headers: { 'Accept-Language': i18n.language } }));
  if (!response.ok) throw new ApiError(response.status);
  return (await response.json()) as T;
}

export function useOrgAnswer(slug: string) {
  const { i18n } = useTranslation();
  return useQuery({
    queryKey: ['org', slug, i18n.language],
    queryFn: () => ask<OrgAnswer>(`org/${encodeURIComponent(slug)}`),
    staleTime: 300_000,
    retry: (n, error) => !(error instanceof ApiError && error.status === 404) && n < 2,
  });
}

/** The stations of the municipality, or with those of its neighbours, and how each is doing. */
export function useOrgSensors(slug: string, area: OrgSensors['area']) {
  const { i18n } = useTranslation(); // the names of what is measured are in the reader's language
  return useQuery({
    queryKey: ['org-sensors', slug, area, i18n.language],
    queryFn: () => ask<OrgSensors>(`org/${encodeURIComponent(slug)}/sensors?area=${area}`),
    staleTime: 120_000,
    refetchInterval: 300_000,
  });
}

/** The newest values of a quantity in these municipalities. */
export function useLatestIn(quantity: string, municipalities: number[]) {
  const where = municipalities.map((id) => `&municipality=${id}`).join('');
  return useQuery({
    queryKey: ['latest-in', quantity, where],
    queryFn: () => ask<Schemas['LatestPage']>(`latest?quantity=${encodeURIComponent(quantity)}${where}`),
    refetchInterval: 120_000,
  });
}
