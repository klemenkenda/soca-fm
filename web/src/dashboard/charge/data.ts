// The time blocks of the network charge (D-191): the bill of a household, worked out here from the published tariffs.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';

export type Charge = Schemas['NetworkCharge'];
export type Kind = Schemas['ChargeDay']['kind'];
export type Code = Schemas['ChargeRules']['code'];

export const useCharge = () => useQuery({ queryKey: ['network-charge'], queryFn: () => unwrap(api.GET('/api/v1/network-charge')), staleTime: 3_600_000 });

export interface Home {
  /** kWh in a year without heating and car. */
  base: number;
  /** kWh in a year for a heat pump. */
  heat: number;
  sun: boolean;
  /** The hour at which a car begins to charge, or null. */
  car: number | null;
  /** The highest power without the car, in kW. */
  power: number;
  /** The power that was billed under the old rules, by the fuse, in kW. */
  fuse: number;
}

/** Invented homes (D-191); the power by the fuse as in the regulator's own examples of like size. */
export const HOMES = {
  flat: { base: 1800, heat: 0, sun: false, car: null, power: 2.5, fuse: 6 },
  house: { base: 4000, heat: 0, sun: false, car: null, power: 4.2, fuse: 7 },
  heat: { base: 4000, heat: 5000, sun: false, car: null, power: 6.7, fuse: 10 },
  car: { base: 4000, heat: 5000, sun: false, car: 17, power: 6.7, fuse: 10 },
  sun: { base: 4000, heat: 0, sun: true, car: null, power: 4.2, fuse: 7 },
} as const satisfies Record<string, Home>;

export const CAR = { kwh: 2500, kw: 7, hours: 3 };
const DAY = [...Array<number>(6).fill(0.6), ...Array<number>(3).fill(1.1), ...Array<number>(7).fill(0.9), ...Array<number>(6).fill(1.6), 1, 1];
const WHOLE = DAY.reduce((a, b) => a + b);
/** The share of the year's heating in each month. */
const HEATING = [0.21, 0.18, 0.13, 0.07, 0.02, 0.01, 0.01, 0.01, 0.02, 0.06, 0.12, 0.16];
/** How much less a home with sun on its roof takes from the grid: from 9 to 17 h in March to October, and from 9 to 15 h in winter. */
const LESS = { summer: 0.8, winter: 0.8 / 3 };

const charges = (home: Home, hour: number) => home.car !== null && (hour - home.car + 24) % 24 < CAR.hours;

/** kWh taken from the grid in an hour of a day in a month (0 to 11) of so many days. */
export function taken(home: Home, month: number, hour: number, days: number): number {
  const summer = month >= 2 && month <= 9;
  const less = !home.sun ? 0 : summer && hour >= 9 && hour < 17 ? LESS.summer : !summer && hour >= 9 && hour < 15 ? LESS.winter : 0;
  const own = ((home.base / 365) * DAY[hour]!) / WHOLE;
  const heat = (home.heat * HEATING[month]!) / days / 24;
  return own * (1 - less) + heat + (charges(home, hour) ? CAR.kwh / 365 / CAR.hours : 0);
}

const kindOf = (month: number, off: boolean): Kind => `${month < 2 || month > 9 ? 'winter' : 'summer'}_${off ? 'off' : 'work'}`;

/** The agreed power of blocks 1 to 5: it may never fall towards the higher number, so a car counts from the lowest block it touches. */
export function agreed(home: Home, hours: Record<Kind, number[]>): number[] {
  const touched = home.car === null ? 6 : Math.min(...Object.values(hours).flatMap((of) => of.filter((_, h) => charges(home, h))));
  return [1, 2, 3, 4, 5].map((b) => home.power + (b >= touched ? CAR.kw : 0));
}

export interface Bill {
  power: number;
  energy: number;
}

export function bill(charge: Charge, year: number, home: Home): Bill {
  const of = charge.billed.find((b) => b.year === year)!;
  const hours = charge.rules.find((r) => r.code === of.rules)!.hours as Record<Kind, number[]>;
  const power = agreed(home, hours);
  const sum = { power: 0, energy: 0 };
  of.months.forEach(({ work, off, prices }, m) => {
    const seen = new Set<number>();
    for (const [days, free] of [[work, false], [off, true]] as const)
      if (days > 0)
        hours[kindOf(m, free)].forEach((b, h) => {
          seen.add(b);
          sum.energy += days * taken(home, m, h, work + off) * prices[b - 1]!.kwh;
        });
    for (const b of seen) sum.power += power[b - 1]! * prices[b - 1]!.kw; // only the blocks that occur in the month
  });
  return sum;
}

/** The same home under the tariff of January to September 2024. */
export function before(charge: Charge, home: Home): Bill {
  const hours = charge.rules.find((r) => r.code === 'before')!.hours as Record<Kind, number[]>;
  const sum = { power: 12 * home.fuse * charge.before.kw, energy: 0 };
  charge.billed[0]!.months.forEach(({ work, off }, m) => {
    for (const [days, free] of [[work, false], [off, true]] as const)
      hours[kindOf(m, free)].forEach((b, h) => (sum.energy += days * taken(home, m, h, work + off) * (b === 1 ? charge.before.day : charge.before.night)));
  });
  return sum;
}

/** What one kW of agreed power in all blocks costs in a year. */
export const perKw = (charge: Charge, year: number) => bill(charge, year, { base: 0, heat: 0, sun: false, car: null, power: 1, fuse: 0 }).power;

const mean = (values: readonly (number | null)[]) => values.reduce<number>((a, v) => a + (v ?? 0), 0) / values.length;
/** The hours from `from` to before `to` against those from 0 to 5 h, in %. */
export const againstNight = (values: readonly (number | null)[], from: number, to: number) => (100 * mean(values.slice(from, to))) / mean(values.slice(0, 5));

/** In which of five steps the price of an hour lies, against the mean of its day. */
export function stepOf(price: number | null, of: readonly (number | null)[]): number {
  const share = (price ?? 0) / Math.max(1, mean(of));
  return [0.7, 0.9, 1.1, 1.3].filter((v) => share >= v).length;
}
