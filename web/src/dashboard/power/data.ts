// The electricity of one day (D-176). ELES and ENTSO-E state no open licence: who has no grant gets `allowed: false`.
import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';

export type Day = Schemas['PowerDay'];
export type Lines = Schemas['PowerLines'];
export type Values = readonly (number | null)[];
export const COUNTRIES = ['AT', 'HU', 'HR', 'IT'] as const;
export type Country = (typeof COUNTRIES)[number];

export const useDay = (date?: string) =>
  useQuery({
    queryKey: ['power-grid', 'day', date ?? ''],
    queryFn: () => unwrap(api.GET('/api/v1/power-grid/day', { params: { query: date ? { date } : {} } })),
    placeholderData: keepPreviousData,
    staleTime: 300_000,
  });
export const useLines = (date: string) =>
  useQuery({
    queryKey: ['power-grid', 'lines', date],
    queryFn: () => unwrap(api.GET('/api/v1/power-grid/lines', { params: { query: { date } } })),
    placeholderData: keepPreviousData,
    staleTime: 3_600_000,
  });

/** What the band shows, from the bottom up. Each colour is one kind everywhere on the page; tested apart for colour-blind eyes. */
export const GROUPS = [
  { key: 'nuclear', of: ['nuclear'], colour: '#8558d8' },
  { key: 'coal', of: ['coal'], colour: '#bb4672' },
  { key: 'gas', of: ['gas'], colour: '#e07a2c' },
  { key: 'hydro', of: ['hydro'], colour: '#2f86d9' },
  { key: 'pumped', of: ['pumped_storage'], colour: '#12a594' },
  { key: 'solar', of: ['solar'], colour: '#c98a00' },
  { key: 'other', of: ['oil', 'wind', 'biomass', 'waste', 'other_renewable', 'other_nonrenewable'], colour: '#8a98a4' },
] as const;

/** The value of a list at a step; null where there is none. */
export const at = (values: Values | undefined, i: number): number | null => values?.[i] ?? null;

/** What one group of kinds gives at a step. Kinds without a value count as nothing only while another of the group has one. */
export function given(day: Day, of: readonly string[], i: number): number | null {
  const some = of.map((k) => at(day.kinds[k], i)).filter((v): v is number => v !== null);
  return some.length ? some.reduce((a, b) => a + b, 0) : null;
}

export interface Balance {
  made: number | null;
  use: number | null;
  /** Above 0 out of Slovenia. */
  out: number | null;
  /** Measured on all four borders, or calculated: production less consumption and pumping. */
  how: 'measured' | 'calculated' | null;
}
/** Production, use and exchange at a step. */
export function balance(day: Day, i: number): Balance {
  const made = given(day, Object.keys(day.kinds), i);
  const use = at(day.use, i);
  const borders = COUNTRIES.map((c) => at(day.borders[c], i));
  if (borders.every((v): v is number => v !== null)) return { made, use, out: borders.reduce((a, b) => a + b, 0), how: 'measured' };
  const pumping = at(day.pumping, i);
  if (made === null || use === null || pumping === null) return { made, use, out: null, how: null };
  return { made, use, out: made - use - pumping, how: 'calculated' };
}

/** The last step with any value of production. */
export const lastStep = (day: Day): number => Math.max(-1, ...Object.values(day.kinds).map((v) => v.findLastIndex((x) => x !== null)));
/** Another day, as 2026-12-22. */
export const shift = (date: string, days: number) => new Date(Date.parse(`${date}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
