// The sources in the order their first data came (D-174), and what the visitor chose, shared by the line and the table.
import { useQuery } from '@tanstack/react-query';
import { useMemo, useSyncExternalStore } from 'react';

import { api, unwrap, type Schemas } from '../../api/client';
import { familyOf, FAMILIES, type Family } from '../../components/catalogue/fields';

type Arrival = Schemas['Arrival'];
export interface Came extends Arrival {
  at: number;
  family: Family;
}

export function useArrivals(lang: string) {
  return useQuery({
    queryKey: ['arrivals', lang],
    queryFn: () => unwrap(api.GET('/api/v1/arrivals')),
    staleTime: 60_000,
    refetchInterval: 300_000, // a new source comes by itself
  });
}

/** Which part of the line is asked for; null: the whole story, which grows. */
type Part = { from: number; to: number } | null;
export type Uses = 'forecasts' | 'dashboards';
export interface Chosen {
  source: string | null;
  families: Family[]; // none: all
  uses: Uses[]; // each narrows further
  part: Part;
}
const START: Chosen = { source: null, families: [], uses: [], part: null };
let chosen = START;
const listeners = new Set<() => void>();
export function choose(some: Partial<Chosen> | null): void {
  chosen = some ? { ...chosen, ...some } : START;
  listeners.forEach((l) => l());
}
export const show = (part: Part) => choose({ part });
/** Chooses a source; when it lies outside the part shown, the line moves to it. */
export function pick(source: string, at: number): void {
  const p = chosen.part;
  const half = p ? (p.to - p.from) / 2 : 0;
  choose({ source, part: p && (at < p.from || at >= p.to) ? { from: at - half, to: at + half } : p });
}
export const useChosen = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => chosen,
  );
export const toggled = <T,>(list: T[], one: T): T[] => (list.includes(one) ? list.filter((x) => x !== one) : [...list, one]);

export const fits = (s: Arrival, c: Chosen): boolean =>
  (c.families.length === 0 || c.families.includes(familyOf(s.domain))) && c.uses.every((u) => (s[u] ?? []).length > 0);

/** Those whose time is known, the oldest first, and those without. */
export function useCame(items: Arrival[]) {
  return useMemo(() => {
    const came: Came[] = items
      .filter((i) => i.added_at)
      .map((i) => ({ ...i, at: Date.parse(i.added_at!), family: familyOf(i.domain) }))
      .sort((a, b) => a.at - b.at);
    const families = FAMILIES.map((f) => [f, items.filter((i) => familyOf(i.domain) === f).length] as const).filter(([, n]) => n > 0);
    return { came, families };
  }, [items]);
}
