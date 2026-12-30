// What a battery at the grid earns (D-200). The answer holds a year for each kWh of battery; the years and the money are worked out here.
import { useQuery } from '@tanstack/react-query';
import { useSyncExternalStore } from 'react';

import { api, unwrap, type Schemas } from '../../api/client';
import type { SolarInputs } from './solar';

export type Battery = Schemas['Battery'];
export type Case = Schemas['BatteryCase'];
export type Day = Schemas['BatteryDay'];
export type Grid = Case['grid'];

/** The cases of the first year, and those of the years from which a higher least agreed power holds. An answer stored
 * before has only the first. */
export interface Steps<C> {
  cases: C[];
  first_year?: number | null;
  later?: { year: number; cases: C[] }[];
}
/** The cases that hold in a year of the battery, from 1. */
export const casesIn = <C>({ cases, first_year, later = [] }: Steps<C>, year: number): C[] =>
  (first_year == null ? undefined : later.filter((l) => l.year <= first_year + year - 1).at(-1)?.cases) ?? cases;

const HOUR = 3_600_000;
/** The act on the network charge. */
export const RULES = 'https://www.agen-rs.si/documents/10926/554036/Sprejeti-akt_20251006/893bdb24-a92b-4596-a044-df93eb81b186';
/** Its amendment (Uradni list 753/2026), with the least agreed power from 2027 on. */
export const AMENDED = 'https://pisrs.si/pregledPredpisa?id=ANJP313';
export const useBattery = () => useQuery({ queryKey: ['battery'], queryFn: () => unwrap(api.GET('/api/v1/battery')), staleTime: HOUR });
export const useBatteryDays = (hours: number, grid: Grid) =>
  useQuery({
    queryKey: ['battery-days', hours, grid],
    queryFn: () => unwrap(api.GET('/api/v1/battery/days', { params: { query: { hours: String(hours) as '1' | '2' | '4', grid } } })),
    staleTime: HOUR,
  });

/** What the reader may set, with the codes of the answer's defaults, in the order of the page. */
export const CODES = ['size', 'battery_price', 'connection', 'subsidy', 'lifetime', 'maintenance', 'fixed_costs', 'fees', 'capacity_loss', 'future_income'] as const;
export type Code = (typeof CODES)[number];
export type Inputs = Record<Code, number>;
/** A field takes more than its slider reaches; below 250 kWh the agreed power no longer grows with the battery. */
export const FIELD: Record<Code, readonly [number, number]> = {
  size: [250, 5000], battery_price: [0, 3000], connection: [0, 1000], subsidy: [0, 100], lifetime: [1, 25],
  maintenance: [0, 20], fixed_costs: [0, 100_000], fees: [0, 100], capacity_loss: [0, 10], future_income: [70, 100],
}; // prettier-ignore

/** A written quote: sums for the whole battery. What is empty stays as the sliders have it. */
export const QUOTE = ['total', 'connection', 'maintenance', 'share', 'warranty'] as const;
export type Quote = Partial<Record<(typeof QUOTE)[number], number>>;
/** Of the fees, what is reckoned for trading, in EUR/MWh: a share of the income in a quote takes its place. */
export const TRADING = 5;

export interface Choice {
  hours: number;
  grid: Grid;
  own: Partial<Inputs>;
  quote: Quote;
  /** With solar panels, which have starting values of their own (D-230). */
  solar: boolean;
  sun: Partial<SolarInputs>;
}
export const START: Choice = { hours: 2, grid: 'lv', own: {}, quote: {}, solar: false, sun: {} };

let choice = START;
const readers = new Set<() => void>();
export function choose(part: Partial<Choice>) {
  choice = { ...choice, ...part };
  readers.forEach((tell) => tell());
}
const listen = (tell: () => void) => {
  readers.add(tell);
  return () => void readers.delete(tell);
};
/** The parts of the page answer for the same battery. */
export const useChoice = () => useSyncExternalStore(listen, () => choice);

export interface Settings extends Inputs {
  /** Of the income of trading, in %, by the quote. */
  share: number;
}

/** The defaults, over them what the reader set, and over that the quote. */
export function settings(defaults: Battery['defaults'], { own, quote }: Pick<Choice, 'own' | 'quote'>): Settings {
  const s = { ...Object.fromEntries(defaults.map((d) => [d.code, d.value])), ...own } as Inputs;
  if (quote.total !== undefined) s.battery_price = quote.total / s.size;
  if (quote.connection !== undefined) s.connection = quote.connection / s.size;
  const each = s.battery_price + s.connection;
  if (quote.maintenance !== undefined && each > 0) s.maintenance = (100 * quote.maintenance) / (each * s.size);
  if (quote.share !== undefined) s.fees = Math.max(0, s.fees - TRADING);
  if (quote.warranty !== undefined) s.lifetime = Math.min(25, Math.max(1, Math.round(quote.warranty)));
  return { ...s, share: quote.share ?? 0 };
}

/** Which slider a field of the quote speaks for: moving the slider ends the field. */
export const SPEAKS_FOR: Partial<Record<Code, keyof Quote>> = { battery_price: 'total', connection: 'connection', maintenance: 'maintenance', fees: 'share', lifetime: 'warranty' };

/** The quote without one of its fields. */
export const without = (quote: Quote, key: keyof Quote): Quote => Object.fromEntries(Object.entries(quote).filter(([k]) => k !== key));

export interface Year {
  trade: number;
  networkEnergy: number;
  networkPower: number;
  fees: number;
  fixed: number;
  net: number;
  /** All the money since the purchase. */
  sum: number;
}
export interface Result {
  investment: number;
  years: Year[];
  /** Years until the money is back, or null. */
  payback: number | null;
  /** Average profit of a year, after the investment is paid. */
  profit: number;
  /** The internal rate in %, or null where there is none. */
  rate: number | null;
}

const pick = (cases: Case[], hours: number, grid: Grid, strategy: Case['strategy']) => cases.find((c) => c.hours === hours && c.grid === grid && c.strategy === strategy);
/** The case of a year: without the network charge are only the first three. */
export function caseOf(cases: Case[], hours: number, grid: Grid, year = 1, strategy: Case['strategy'] = 'published') {
  return pick(cases, hours, grid === 'mv_free' && year > 3 ? 'mv' : grid, strategy);
}

export function result(battery: Steps<Case>, { hours, grid }: Pick<Choice, 'hours' | 'grid'>, s: Settings, income = s.future_income): Result {
  const whole = s.size * (s.battery_price + s.connection);
  const investment = whole * (1 - s.subsidy / 100);
  const fixed = (whole * s.maintenance) / 100 + s.fixed_costs;
  const years: Year[] = [];
  let sum = -investment;
  let payback: number | null = investment <= 0 ? 0 : null;
  for (let y = 1; y <= Math.round(s.lifetime); y++) {
    // a later step has no cases without the network charge, as nothing changes in them
    const c = (caseOf(casesIn(battery, y), hours, grid, y) ?? caseOf(battery.cases, hours, grid, y))!;
    const kwh = s.size * (1 - s.capacity_loss / 100) ** (y - 1);
    const trade = ((c.sold - c.bought) * kwh * income) / 100;
    const networkEnergy = c.network_energy * kwh;
    const networkPower = c.network_power * s.size; // the power stays when the battery holds less
    const fees = (c.charged_kwh * kwh * s.fees) / 1000 + (Math.max(0, trade) * s.share) / 100;
    const net = trade - networkEnergy - networkPower - fees - fixed;
    if (payback === null && sum + net >= 0) payback = y - 1 - sum / net;
    sum += net;
    years.push({ trade, networkEnergy, networkPower, fees, fixed, net, sum });
  }
  return { investment, years, payback, profit: sum / years.length, rate: rateOf(investment, years.map((y) => y.net)) };
}

/** How near a plan comes to the best one, in %: by what is left after the network charge and the fees, since that is what
 *  both plans aim at. The income alone may be higher in the worse plan. */
export function reached(made: Case, best: Case, fee: number): number {
  const left = (c: Case) => c.sold - c.bought - c.network_energy - c.network_power - (c.charged_kwh * fee) / 1000;
  return (100 * left(made)) / left(best);
}

/** The rate at which the years are worth the investment, in %, by halving. */
export function rateOf(investment: number, nets: number[]): number | null {
  const worth = (r: number) => nets.reduce((a, net, i) => a + net / (1 + r) ** (i + 1), -investment);
  let [low, high] = [-0.9, 10];
  if (investment <= 0 || worth(low) <= 0 || worth(high) >= 0) return null;
  for (let i = 0; i < 60; i++) {
    const middle = (low + high) / 2;
    if (worth(middle) > 0) low = middle;
    else high = middle;
  }
  return low * 100;
}

/** The dearest battery, in EUR/kWh with its installation, that still pays itself back; null if none does. */
export function dearest(battery: Steps<Case>, choice: Pick<Choice, 'hours' | 'grid'>, s: Settings): number | null {
  const end = (battery_price: number) => result(battery, choice, { ...s, battery_price }).years.at(-1)!.sum;
  const free = end(0);
  const each = free - end(1); // the end of the money is a straight line of the price
  return free > 0 && each > 0 ? free / each : null;
}

/** How full the battery is at the start of each hour and at the end of the day, 0 to 1. `power` is a share of its power.
 *  Every plan ends the day empty, but the means of whole hours do not quite add up: what goes in is balanced with what comes out. */
export function levels(power: readonly (number | null)[], hours: number, roundTrip: number): number[] {
  const way = Math.sqrt(roundTrip);
  const sum = (sign: 1 | -1) => power.reduce<number>((a, p) => a + Math.max(0, sign * (p ?? 0)), 0);
  const into = sum(-1) > 0 ? sum(1) / way / sum(-1) : way;
  const out = [0];
  for (const p of power) out.push(Math.min(1, Math.max(0, out.at(-1)! - ((p ?? 0) / hours) * ((p ?? 0) > 0 ? 1 / way : into))));
  return out;
}
