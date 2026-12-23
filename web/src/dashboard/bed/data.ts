// The sinking bed of the Mura (D-160): how high the water stands at two gauges when the river carries the same flow, year by year.
// The numbers are calculated by us from ARSO's daily means. They are no survey of the bed, and the page has to say so.
import { useSyncExternalStore } from 'react';
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import { Days } from '../through/days';

type Raw = Schemas['SeriesDays'];

const ZEROS = { paper: 'ARSO, hidrološki monitoring 2022', url: 'https://www.arso.gov.si/vode/publikacije%20in%20poro%C4%8Dila/HIDMON_Porocilo_2022.pdf' } as const;
/** The gauges, with the zero in m above the sea and the day it is valid from by `ZEROS`: before the first level of either. */
export const GAUGES = {
  petanjci: { code: '1070', name: 'Petanjci', zero: 193.65, since: '1955-12-25' },
  radgona: { code: '1060', name: 'Gornja Radgona', zero: 202.34, since: '1945-07-16' },
} as const;
export type Gauge = keyof typeof GAUGES;
export const SOURCES = {
  zeros: ZEROS,
  /** Surveyed cross-sections of the border section, 1970 to 2000: 50 cm lower on average, 120 cm at most. */
  study: { from: 1970, to: 2000, mean: 50, most: 120, url: 'https://www.wasserwirtschaft.steiermark.at/cms/dokumente/10005702_4570309/35008c92/Grundsatzkonzept.pdf' },
  /** ARSO's older tables give Petanjci another zero, in m. Nobody has explained it to us yet. */
  olderZero: { gauge: 'petanjci', zero: 193.763, url: 'https://www.arso.gov.si/vode/poro%c4%8dila%20in%20publikacije/vodna%20bilanca/08_Preglednice.pdf' },
  works: { day: '2026-11-18', url: 'https://www.gov.si/novice/2026-11-18-obnova-struge-reke-mure-pri-meleh-se-zacenja/' },
} as const;
/** Days that are left out, as [first, last]: until the middle of April 1956 the levels do not belong to the flows. */
const LEFT_OUT: Partial<Record<Gauge, readonly [string, string]>> = { petanjci: ['1956-01-01', '1956-04-15'] };

/** Flows the visitor may choose, in m³/s: low water, an ordinary day in spring, high water. */
export const FLOWS = [100, 200, 500] as const;
export type Flow = (typeof FLOWS)[number];
/** High water comes on so few days that hardly a year has a number of its own: only the two periods are compared. */
export const RARE: Flow = 500;
/** The two times of ten years that the whole page compares. 1957 is the first whole year at Petanjci. */
export const PERIODS = { then: [1957, 1966], now: [2015, 2024] } as const;
export type Period = keyof typeof PERIODS;
/** Days whose flow is this near to the chosen one tell the level at it. */
const NEAR = 0.1;
/** Fewer days than this tell nothing about a year. High water is rare, so there a year mostly has no number. */
export const LEAST = 8;

const key = (gauge: Gauge, what: string) => `arso:hydro:surface:${GAUGES[gauge].code}:${what}:daily`;
export const KEYS = (['petanjci', 'radgona'] as const).flatMap((g) => [key(g, 'water_level_cm'), key(g, 'discharge_m3s')]);

export function useMura() {
  return useQuery({
    queryKey: ['mura-days'],
    queryFn: async () => {
      const raw = await unwrap(api.GET('/api/v1/series/days', { params: { query: { key: KEYS } } }));
      return { petanjci: new Station(raw, 'petanjci'), radgona: new Station(raw, 'radgona'), attribution: raw.attribution };
    },
    staleTime: 3_600_000,
  });
}

export type Mura = NonNullable<ReturnType<typeof useMura>['data']>;

/** The level at a flow in one stretch of time, and from how many days it comes. */
export interface AtFlow {
  /** cm above the zero of the gauge */
  level: number;
  days: number;
}

export class Station extends Days {
  readonly gauge: Gauge;
  readonly entity: number | null;
  readonly flows: readonly (number | null | undefined)[];
  private readonly years = new Map<number, [flow: number, level: number][]>();

  constructor(raw: Raw, gauge: Gauge) {
    const of = (what: string) => raw.series.find((s) => s.key === key(gauge, what));
    const level = of('water_level_cm');
    super(raw.first, level?.values ?? []);
    this.gauge = gauge;
    this.entity = level?.entity_id ?? null;
    this.flows = of('discharge_m3s')?.values ?? [];
    const out = LEFT_OUT[gauge]?.map((d) => this.indexOf(d));
    this.values.forEach((v, i) => {
      const flow = this.flows[i];
      if (v == null || flow == null || flow <= 0 || (out && i >= out[0]! && i <= out[1]!)) return;
      const year = this.date(i).getUTCFullYear();
      if (!this.years.has(year)) this.years.set(year, []);
      this.years.get(year)!.push([flow, v]);
    });
  }
  get firstYear(): number {
    return Math.min(...this.years.keys());
  }
  get lastYear(): number {
    return Math.max(...this.years.keys());
  }
  /** The level at a flow in the years from `from` to `to`, null where too few days had about this flow. */
  atFlow(flow: number, from: number, to = from): AtFlow | null {
    const near: [number, number][] = [];
    for (let y = from; y <= to; y++) for (const [f, v] of this.years.get(y) ?? []) if (Math.abs(f - flow) <= flow * NEAR) near.push([Math.log(f / flow), v]);
    if (near.length < LEAST) return null;
    // within a tenth of the flow the level still changes by some cm, and the days of a year need not lie evenly about it:
    // a straight line through them is read at the flow itself
    const mean = (k: 0 | 1) => near.reduce((sum, p) => sum + p[k], 0) / near.length;
    const [x, y] = [mean(0), mean(1)];
    const spread = near.reduce((sum, p) => sum + (p[0] - x) ** 2, 0);
    const slope = spread > 1e-4 * near.length ? near.reduce((sum, p) => sum + (p[0] - x) * (p[1] - y), 0) / spread : 0;
    return { level: y - Math.max(0, slope) * x, days: near.length };
  }
  /** The level at a flow in every year from the first to the last, null in the holes. */
  byYear(flow: number): { year: number; at: AtFlow | null }[] {
    return Array.from({ length: this.lastYear - this.firstYear + 1 }, (_, k) => this.firstYear + k).map((year) => ({ year, at: this.atFlow(flow, year) }));
  }
  /** The level at a flow in one of the two periods. */
  inPeriod(flow: number, period: Period): AtFlow | null {
    const [from, to] = PERIODS[period];
    return this.atFlow(flow, from, to);
  }
  /** By how many cm the water at a flow stands lower in the second period than in the first, null if either is not known.
   * Of the rounded levels, so that whoever subtracts the numbers on the page finds the same. */
  sunk(flow: number): number | null {
    const [a, b] = [this.inPeriod(flow, 'then'), this.inPeriod(flow, 'now')];
    return a && b ? Math.round(a.level) - Math.round(b.level) : null;
  }
}

/** What the visitor chose, for all pictures of the page: a flow, and a year or one of the two periods. */
export interface Chosen {
  flow: Flow;
  time: number | Period;
}
const START: Chosen = { flow: 100, time: 'now' };
let chosen = START;
const listeners = new Set<() => void>();
export function choose(some: Partial<Chosen> | null): void {
  const next = some ? { ...chosen, ...some } : START;
  chosen = next.flow === RARE && typeof next.time === 'number' ? { ...next, time: 'now' } : next;
  listeners.forEach((l) => l());
}
export const useChosen = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => chosen,
  );
