// What used flats and houses were sold for, by municipality and calendar year (D-161). The API gives medians of at least five
// sales; nothing is worked out from them here but what an amount buys at that price. Flats and houses are never put together.
import { useQuery } from '@tanstack/react-query';
import { useSyncExternalStore } from 'react';

import { api, unwrap, type Schemas } from '../../api/client';

export type Kind = 'flat' | 'house';
export type Years = Schemas['PropertyYears'];
export type Property = Schemas['Property'];
export type Sold = Years['flat_sales'][number];

export function useProperty() {
  return useQuery({
    queryKey: ['property'],
    queryFn: () => unwrap(api.GET('/api/v1/property')),
    staleTime: 3_600_000,
  });
}

export const pricesOf = (y: Years, kind: Kind) => (kind === 'flat' ? y.flat_price : y.house_price);
export const salesOf = (y: Years, kind: Kind) => (kind === 'flat' ? y.flat_sales : y.house_sales);

/** The same edges in every year, so that a colour means the same price: EUR per m² of a flat, EUR of a house. */
export const EDGES: Record<Kind, readonly number[]> = {
  flat: [1000, 1500, 2000, 3000, 4000],
  house: [50_000, 100_000, 150_000, 200_000, 300_000],
};
/** Square metres that an amount buys. */
export const AREAS = [20, 40, 60, 80, 120] as const;
export const classOf = (v: number, edges: readonly number[]) => edges.filter((e) => v >= e).length;

/** m² of a used flat for this amount at the median price. */
export const areaFor = (amount: number, price: number) => amount / price;

/** A price from 5 to 9 sales: the next sale may move it much, so it is called rough wherever it stands. */
export const ROUGH = 10;
export const isRough = (s: Sold | undefined) => typeof s === 'number' && s > 0 && s < ROUGH;

/** Why a place has no price in a year: too few sales, none at all, or something else, which must never be called "none sold". */
export const whyNone = (price: number | null | undefined, sales: Sold | undefined) =>
  price != null ? null : sales === '<5' ? 'few' : sales === 0 ? 'none' : 'unknown';

/** GURS changed how sales are reported in the second half of 2013 and the first half of 2015. */
export const CHANGED = [2013, 2015] as const;

export interface Choice {
  kind: Kind;
  /** a municipality; null: the whole country */
  place: number | null;
  /** null: the newest */
  year: number | null;
  /** what is to be spent, in EUR; null: the map shows prices */
  amount: number | null;
}
const FIRST: Choice = { kind: 'flat', place: null, year: null, amount: null };
let chosen = FIRST;
const listeners = new Set<() => void>();
/** Shared by the pictures of the page: what is chosen on the map is chosen in the table and the history too. */
export function choose(part: Partial<Choice>) {
  chosen = { ...chosen, ...part };
  listeners.forEach((l) => l());
}
export const forget = () => choose(FIRST);
export const useChoice = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    () => chosen,
  );

/** The place of the chosen year in the lists. */
export const indexOf = (p: Property, year: number | null) => {
  const i = year === null ? -1 : p.years.indexOf(year);
  return i < 0 ? p.years.length - 1 : i;
};
