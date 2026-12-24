// The data proposed for training (D-207): what the server answers, and what the reader chose, shared by the parts.
import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { useSyncExternalStore } from 'react';

import { api, unwrap, type Schemas } from '../../api/client';

export type Plan = Schemas['TrainingData'];
export type Row = Schemas['TrainingSeries'];
export type Target = Schemas['TrainingTarget'];
export type Beside = Schemas['TrainingBeside'];
export type State = Row['state'];
export type Origin = Plan['origins'][number]['code'];
export const WEEK = 604_800;
export const TAKEN = ['whole', 'short', 'train'] as const satisfies readonly State[];
export const SORTS = ['usable', 'name', 'values', 'share'] as const;
/** The least usable lengths one can ask for, in years, above the floor under which nothing is of use. */
export const HOURLY = [1, 2, 3, 5, 10, 20];
export const DAILY = [2, 3, 5, 10, 20];
export const WEEKLY = [5, 10, 20, 30];
export const taken = (n: Record<(typeof TAKEN)[number], number>): number => TAKEN.reduce((sum, s) => sum + n[s], 0);

export interface Chosen {
  /** Measured, or from satellites: always one of them, as their counts are never one sum. */
  origin: Origin;
  /** Which division of time; null: the first of the server. */
  split: string | null;
  /** Least usable years of an hourly and of a daily series; null: the floor. */
  min_h: number | null;
  min_d: number | null;
  min_w: number | null;
  domain: string | null;
  quantity: string | null;
  step: number | null;
  licence: string | null;
  source: string | null;
  state: State | 'taken' | null; // null: all
  reason: string | null;
  q: string;
  sort: (typeof SORTS)[number];
  /** The first year of every strip; null: from the beginning, which makes the newest years narrow. */
  from: number | null;
}
const START: Chosen = { origin: 'measured', split: null, min_h: null, min_d: null, min_w: null, domain: null, quantity: null, step: null, licence: null, source: null, state: 'taken', reason: null, q: '', sort: 'usable', from: 2000 };
let chosen = START;
const listeners = new Set<() => void>();
export function choose(some: Partial<Chosen> | null): void {
  chosen = some ? { ...chosen, ...some } : START;
  listeners.forEach((l) => l());
}
/** The other origin has fields, sources and steps of its own; what was typed stays. */
export const turnTo = (origin: Origin, more: Partial<Chosen> = {}) => choose({ origin, domain: null, quantity: null, step: null, licence: null, source: null, reason: null, state: 'taken', ...more });
export const useChosen = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => chosen,
  );

/** The division of time and the least lengths: every count follows them. */
const basis = (c: Chosen) => ({ origin: c.origin, ...(c.split && { split: c.split }), ...(c.min_h != null && { min_h: c.min_h }), ...(c.min_d != null && { min_d: c.min_d }), ...(c.min_w != null && { min_w: c.min_w }) });
/** What the server is asked for; only what is set. */
export function asked(c: Chosen) {
  return {
    ...basis(c),
    ...(c.domain && { domain: c.domain as Row['domain'] }),
    ...(c.quantity && { quantity: c.quantity }),
    ...(c.step && { step: c.step }),
    ...(c.licence && { licence: c.licence }),
    ...(c.source && { source: c.source }),
    ...(c.state && { state: c.state }),
    ...(c.reason && { reason: c.reason }),
    ...(c.q.trim() && { q: c.q.trim() }),
  };
}
export const fileOf = (name: 'list.csv' | 'card.md', c: Chosen, inside: boolean, lang: string): string =>
  `/api/v1/training-data/${name}?${new URLSearchParams({ ...Object.fromEntries(Object.entries(asked(c)).map(([k, v]) => [k, String(v)])), ...(inside && { inside: 'true' }), lang })}`;

const HOUR = 3_600_000;
export function usePlan() {
  const query = basis(useChosen());
  return useQuery({
    queryKey: ['training', query],
    queryFn: () => unwrap(api.GET('/api/v1/training-data', { params: { query } })),
    placeholderData: keepPreviousData, // the page stays while the counts for another length come
    staleTime: HOUR,
  });
}
/** None of the chosen origin may be passed on. */
export const allInside = (plan: Plan): boolean => plan.domains.some((d) => d.licences.length) && plan.domains.every((d) => d.licences.every((l) => l.code === 'inside'));
export const splitOf = (plan: Plan) => plan.splits.find((s) => s.id === plan.split) ?? plan.splits[0]!;

/** Where another division of time would give the most more series with all three parts; null when none does. */
export function costOf(plan: Plan) {
  let most: { domain: Row['domain']; step_s: number; series: number; whole: number; better: number; split: Plan['splits'][number] } | null = null;
  for (const d of plan.domains)
    for (const s of d.steps)
      for (const split of plan.splits) {
        const [whole, better] = [s.whole[plan.split] ?? 0, s.whole[split.id] ?? 0];
        if (better - whole > (most ? most.better - most.whole : 0)) most = { domain: d.domain, step_s: s.step_s, series: s.series, whole, better, split };
      }
  return most;
}

export function useRows(c: Chosen, lang: string) {
  const query = { ...asked(c), sort: c.sort };
  return useInfiniteQuery({
    queryKey: ['training-series', query, lang],
    queryFn: ({ pageParam }) => unwrap(api.GET('/api/v1/training-data/series', { params: { query: { ...query, limit: 25, cursor: pageParam } } })),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    placeholderData: keepPreviousData,
    staleTime: HOUR,
  });
}

/** Targets with what stands beside them; all of them are taken, so a choice of those left out does not count here. */
export function useTargets(c: Chosen, lang: string) {
  const query = asked({ ...c, state: c.state === 'left' ? 'taken' : c.state, reason: null });
  return useInfiniteQuery({
    queryKey: ['training-context', query, lang],
    queryFn: ({ pageParam }) => unwrap(api.GET('/api/v1/training-data/context', { params: { query: { ...query, limit: 5, cursor: pageParam } } })),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    placeholderData: keepPreviousData,
    staleTime: HOUR,
  });
}

/** How full a year is, in few steps, so that neighbours alike become one piece. */
export type Level = 'full' | 'most' | 'some' | 'few' | 'none' | 'off';
export function levelOf(share: number | null | undefined): Level {
  if (share == null) return 'off';
  return share >= 95 ? 'full' : share >= 75 ? 'most' : share >= 40 ? 'some' : share > 0 ? 'few' : 'none';
}
export interface Piece {
  at: number;
  n: number;
  level: Level;
}
export function piecesOf(years: readonly (number | null)[]): Piece[] {
  const out: Piece[] = [];
  years.forEach((share, at) => {
    const level = levelOf(share);
    const last = out.at(-1);
    if (last?.level === level) last.n += 1;
    else out.push({ at, n: 1, level });
  });
  return out.filter((p) => p.level !== 'off');
}

/** A day as a year with its part: 2024-07-02 is about 2024.5. */
export function yearOf(day: string): number {
  const at = Date.parse(day.slice(0, 10));
  const year = Number(day.slice(0, 4));
  return year + (at - Date.UTC(year, 0, 1)) / (Date.UTC(year + 1, 0, 1) - Date.UTC(year, 0, 1));
}

const lengthOf = (parts: readonly (readonly [string, string])[]): number => parts.reduce((sum, [a, b]) => sum + yearOf(b) - yearOf(a), 0);

/** The time that all of them have, which may be in pieces, and which one begins last and which ends first. */
export function common<T extends Pick<Row, 'stretches'>>(rows: readonly T[]): { pieces: [string, string][]; years: number; late: T; early: T } | null {
  if (!rows.length || rows.some((r) => !r.stretches.length)) return null;
  const pieces = rows.map((r) => r.stretches as [string, string][]).reduce((had, more) =>
    had.flatMap(([a, b]) => more.map(([c, d]): [string, string] => [a > c ? a : c, b < d ? b : d]).filter(([x, y]) => x < y)),
  );
  if (!pieces.length) return null;
  const late = rows.reduce((a, b) => (b.stretches[0]![0]! > a.stretches[0]![0]! ? b : a));
  const early = rows.reduce((a, b) => (b.stretches.at(-1)![1]! < a.stretches.at(-1)![1]! ? b : a));
  return { pieces, years: lengthOf(pieces), late, early };
}
