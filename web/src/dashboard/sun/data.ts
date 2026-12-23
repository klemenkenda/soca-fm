// Sun, water and the price of electricity (D-156), all from Energy-Charts and public.
import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';

export type Day = Schemas['SunPriceDay'];
export type Year = Schemas['SunPriceYear'];
export type Change = Schemas['SunChange'];
export type Values = readonly (number | null)[];

export const useDay = (date: string) =>
  useQuery({
    queryKey: ['sun-price', 'day', date],
    queryFn: () => unwrap(api.GET('/api/v1/sun-price/day', { params: { query: { date } } })),
    placeholderData: keepPreviousData,
    staleTime: 300_000,
  });
const LONG = { staleTime: 3_600_000 };
export const useYears = () => useQuery({ queryKey: ['sun-price', 'years'], queryFn: () => unwrap(api.GET('/api/v1/sun-price/years')), ...LONG });
export const useSun = () => useQuery({ queryKey: ['sun-price', 'sun'], queryFn: () => unwrap(api.GET('/api/v1/sun-price/sun')), ...LONG });

/** Days worth a look, each for another reason (D-156). */
export const DAYS = [
  { date: '2026-05-01', key: 'holiday' },
  { date: '2026-06-12', key: 'water' },
  { date: '2026-06-05', key: 'dull' },
  { date: '2025-10-01', key: 'krsko' },
  { date: '2026-07-26', key: 'evening' },
] as const;
/** Since this day the source counts more solar plants. */
export const COUNTED = '2025-09-01';

const RAD = Math.PI / 180;
const NORTH = 46.1 * RAD;
/** Where the sun stands over the middle of Slovenia: the sine of its height (below 0 it is down), and how far it is on
 * its way from where it rises (0) to where it sets (1). */
export function sunAt(ms: number): { height: number; way: number } {
  const days = (ms - Date.UTC(2026, 0, 1)) / 86_400_000;
  const year = (2 * Math.PI) / 365.25;
  const tilt = -23.44 * Math.cos((days + 10) * year) * RAD;
  const late = 9.87 * Math.sin(2 * year * (days - 80)) - 7.53 * Math.cos(year * (days - 80)) - 1.5 * Math.sin(year * (days - 80)); // minutes
  const noon = 12 - 14.8 / 15 - late / 60; // UTC
  const turn = ((ms / 3_600_000) % 24) - noon;
  const half = Math.acos(-Math.tan(NORTH) * Math.tan(tilt)) / RAD / 15;
  return { height: Math.sin(NORTH) * Math.sin(tilt) + Math.cos(NORTH) * Math.cos(tilt) * Math.cos(turn * 15 * RAD), way: 0.5 + turn / (2 * half) };
}

/** MW from the counted plants when the sun stands overhead in a clear sky: from the best hours since September 2025. */
const CLEAR = 1120;
/** How much of the sky the picture covers with clouds, 0 to 1. Before September 2025 nothing can be said: a clear sky. */
export function cloudsOf(date: string, solar: number | null, height: number): number {
  if (date < COUNTED || solar === null || height < 0.12) return 0;
  return Math.min(1, Math.max(0, 1 - solar / (CLEAR * height)));
}

/** Round steps for an axis, some `most` of them at the most. */
export function steps(low: number, high: number, most = 5): number[] {
  const raw = Math.max(1e-9, (high - low) / most);
  const ten = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * ten).find((v) => v >= raw - 1e-9)!;
  const out = [];
  for (let v = Math.ceil(low / step - 1e-9) * step; v <= high + 1e-9; v += step) out.push(Math.round(v * 100) / 100 || 0);
  return out;
}

/** The cheapest hour about noon and the dearest in the evening, by the shape of a year. */
export function turns(price: Values): { noon: number; evening: number } | null {
  if (price.length !== 24 || price.some((v) => v === null)) return null;
  const pick = (from: number, to: number, better: (a: number, b: number) => boolean) => {
    let best = from;
    for (let h = from; h <= to; h++) if (better(price[h]!, price[best]!)) best = h;
    return best;
  };
  return { noon: pick(10, 16, (a, b) => a < b), evening: pick(17, 22, (a, b) => a > b) };
}

/** Another day, as 2026-12-22. */
export const shift = (date: string, days: number) => new Date(Date.parse(`${date}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
