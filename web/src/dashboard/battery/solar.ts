// A battery with solar panels (D-230). The answer holds a year for each kWh of battery, by the ratio of the panels to it;
// the years and the money are worked out here, for the panels alone, the battery alone, and both on two connections or one.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import { CODES, casesIn, rateOf, useChoice, type Choice, type Grid } from './data';

export type Solar = Schemas['BatterySolar'];
type Case = Schemas['SolarCase'];

export const SOLAR_CODES = [...CODES, 'solar_size', 'solar_price', 'solar_connection', 'solar_maintenance', 'solar_lifetime', 'solar_loss', 'solar_future_income'] as const;
export type SolarCode = (typeof SOLAR_CODES)[number];
export type SolarInputs = Record<SolarCode, number>;

export const useSolar = (wanted = true) =>
  useQuery({ queryKey: ['battery-solar'], queryFn: () => unwrap(api.GET('/api/v1/battery/solar')), staleTime: 3_600_000, enabled: wanted });

/** The answer with panels, once the reader has asked for them and it is there. Until then the parts stay as without. */
export function useSun(): Solar | null {
  const { solar } = useChoice();
  const { data } = useSolar(solar);
  return solar && data?.whole_year && data.cases.length > 0 ? data : null;
}

export const solarSettings = (defaults: Solar['defaults'], own: Partial<SolarInputs>) => ({ ...Object.fromEntries(defaults.map((d) => [d.code, d.value])), ...own }) as SolarInputs;

/** Alone, or together on two connections (`own`) or on one. */
export const STEPS = ['solar', 'battery', 'own', 'one'] as const;
export type Step = (typeof STEPS)[number];

export interface Sum {
  investment: number;
  /** What is left of each year; the battery that takes the place of the first is paid in its year. */
  nets: number[];
  /** What the last battery is still worth at the end. */
  rest: number;
  /** All the money since the purchase, at the end of each year. */
  sums: number[];
  payback: number | null;
  left: number;
  rate: number | null;
}

type Column = 'bought' | 'sold' | 'network_energy' | 'network_power' | 'charged_kwh';

/** The straight line between the two cases around a ratio. Above the last the further panels only sell by themselves. */
function at(row: Case[], ratio: number, key: Column, sold: number): number {
  const last = row.at(-1)!;
  if (ratio >= last.solar) return last[key] + (key === 'sold' ? (ratio - last.solar) * sold : 0);
  const i = Math.max(1, row.findIndex((c) => c.solar > ratio));
  const [a, b] = [row[i - 1]!, row[i]!];
  return a[key] + ((ratio - a.solar) / (b.solar - a.solar)) * (b[key] - a[key]);
}

function told(investment: number, nets: number[], rest: number): Sum {
  let sum = -investment;
  let payback: number | null = investment <= 0 ? 0 : null;
  const sums = nets.map((net, y) => {
    if (payback === null && sum + net >= 0) payback = y - sum / net;
    return (sum += net);
  });
  return { investment, nets, rest, sums, payback, left: sum + rest, rate: rateOf(investment, nets.map((n, y) => (y === nets.length - 1 ? n + rest : n))) };
}

/** The money of any two sizes, each step apart. Without panels all is the battery alone. */
export function reckon(answer: Solar, { hours, grid }: Pick<Choice, 'hours' | 'grid'>, s: SolarInputs) {
  const rows = new Map<string, Case[]>();
  const rowOf = (g: Grid, year: number) => {
    const key = `${g} ${year}`;
    const row = (cases: Case[]) => cases.filter((c) => c.hours === hours && c.grid === g).sort((a, b) => a.solar - b.solar);
    let found = rows.get(key);
    if (!found) {
      found = row(casesIn(answer, year));
      if (found.length === 0) found = row(answer.cases); // without the network charge no year differs
      rows.set(key, found);
    }
    return found;
  };
  const n = Math.max(1, Math.round(s.solar_lifetime));
  const life = Math.max(1, Math.round(s.lifetime));
  const { sold } = answer.panels;
  const each = s.battery_price + s.connection;

  /** `kwh` of battery and `kw` of panels behind one connection; either may be 0. */
  const one = (kwh: number, kw: number, connection = 0): Sum => {
    const bought = kwh * each + kw * (s.solar_price + connection);
    const upkeep = (kwh * each * s.maintenance + kw * s.solar_price * s.solar_maintenance) / 100 + s.fixed_costs;
    const nets = Array.from({ length: n }, (_, y) => {
      const panels = kw * (1 - s.solar_loss / 100) ** y;
      let net = (panels * sold * s.solar_future_income) / 100 - upkeep;
      if (kwh > 0) {
        const holds = kwh * (1 - s.capacity_loss / 100) ** (y % life);
        const ratio = panels / holds;
        const row = rowOf(grid === 'mv_free' && y >= 3 ? 'mv' : grid, y + 1);
        const v = (key: Column) => at(row, ratio, key, sold);
        net += ((v('sold') - v('bought') - ratio * sold) * holds * s.future_income) / 100;
        net -= v('network_energy') * holds + v('network_power') * kwh + (v('charged_kwh') * holds * s.fees) / 1000;
        if (y > 0 && y % life === 0) net -= kwh * s.battery_price;
      }
      return net;
    });
    const used = n % life;
    // the subsidy is for the purchase, not for the battery that follows
    return told(bought * (1 - s.subsidy / 100), nets, used > 0 ? kwh * s.battery_price * (1 - used / life) : 0);
  };
  const steps = (kwh: number, kw: number): Record<Step, Sum> => {
    const [solar, battery] = [one(0, kw, s.solar_connection), one(kwh, 0)];
    const own = told(solar.investment + battery.investment, solar.nets.map((v, y) => v + battery.nets[y]!), solar.rest + battery.rest);
    return { solar, battery, own, one: one(kwh, kw) };
  };
  return { one, steps };
}
export type Reckoned = ReturnType<typeof reckon>;

export const [LEAST_KWH, MOST_KWH] = [250, 5000];
export interface Mix {
  kwh: number;
  kw: number;
  sum: Sum;
}
/** The mix that leaves most for the same money, from no panels to as many as the money buys. */
export function sameMoney({ one }: Reckoned, s: SolarInputs): Mix | null {
  const each = s.battery_price + s.connection;
  const money = s.size * each + s.solar_size * s.solar_price;
  if (each <= 0 || s.solar_price <= 0) return null;
  let best: Mix | null = null;
  for (let i = 0; i <= 60; i++) {
    const kwh = (money * (1 - i / 60)) / each;
    if (kwh > MOST_KWH || (kwh < LEAST_KWH && i < 60)) continue; // the last one is panels alone
    const kw = (money * i) / 60 / s.solar_price;
    const sum = one(kwh, kw);
    if (!best || sum.left > best.sum.left) best = { kwh, kw, sum };
  }
  return best;
}

/** Round sizes for the map, and among them the chosen one in its place. */
export const axis = (round: readonly number[], chosen: number) => [...new Set([...round, chosen])].sort((a, b) => a - b);
