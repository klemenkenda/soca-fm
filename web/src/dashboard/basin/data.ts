// Temperature inversions over Ljubljana (D-189). Everything is public: ARSO, EEA, and our own forecast of the dust.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';

export type Winters = Schemas['BasinWinters'];
export type WinterDays = Schemas['BasinDays'];
export type Hours = Schemas['BasinWinter'];
export type Usual = NonNullable<Winters['usual']>;

const SOME = { staleTime: 300_000 };
export const useWinters = () => useQuery({ queryKey: ['basin', 'winters'], queryFn: () => unwrap(api.GET('/api/v1/basin/winters')), ...SOME });
export const useHours = (year: number) => useQuery({ queryKey: ['basin', 'winter', year], queryFn: () => unwrap(api.GET('/api/v1/basin/winter', { params: { query: { year } } })), ...SOME });
export const useAhead = (series: number | null) =>
  useQuery({ queryKey: ['basin', 'ahead', series], enabled: series !== null, queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/forecast', { params: { path: { series_id: series! } } })), ...SOME });

export const [HOUR, DAY] = [3_600_000, 86_400_000];
/** No wind to speak of, and no rain: our own limits, said on the page. */
export const [CALM, DRY] = [1.2, 1];

export interface Day {
  /** Noon UTC of the day, for its date. */
  date: number;
  city: number | null;
  mountain: number | null;
  wind: number | null;
  rain: number | null;
  pm10: number | null;
}
export const daysOf = (w: WinterDays): Day[] =>
  w.city.map((city, i) => ({ date: Date.parse(w.first) + i * DAY + DAY / 2, city: city ?? null, mountain: w.mountain[i] ?? null, wind: w.wind[i] ?? null, rain: w.rain[i] ?? null, pm10: w.pm10[i] ?? null }));

/** The winters of which something can be compared: both temperatures, for some days at least. */
export const usable = (winters: readonly WinterDays[]) => winters.filter((w) => daysOf(w).some((d) => inverted(d) !== null));

/** Warmer on Krvavec than in the city, as the mean of the day; null when one of the two is not known. */
export const inverted = (d: Pick<Day, 'city' | 'mountain'>) => (d.city === null || d.mountain === null ? null : d.mountain > d.city);

export interface Group {
  n: number;
  mean: number | null;
}
export function dustOf(days: readonly Day[]): Group {
  const some = days.flatMap((d) => d.pm10 ?? []);
  return { n: some.length, mean: some.length ? some.reduce((a, b) => a + b, 0) / some.length : null };
}
export const compare = (days: readonly Day[]) => ({ with: dustOf(days.filter((d) => inverted(d) === true)), without: dustOf(days.filter((d) => inverted(d) === false)) });

/** Like with like: the same wind and rain, with an inversion and without. */
export function kinds(days: readonly Day[]) {
  const known = days.filter((d) => d.wind !== null && d.rain !== null && inverted(d) !== null);
  const of = (dry: boolean, calm: boolean) => compare(known.filter((d) => d.rain! < DRY === dry && d.wind! < CALM === calm));
  return { calm: of(true, true), wind: of(true, false), rain: compare(known.filter((d) => d.rain! >= DRY)) };
}

/** The mean dust by how much warmer it is on Krvavec, in steps of `step` degrees; only steps with enough days. */
export function byDifference(days: readonly Day[], step = 3, fewest = 5): ({ from: number } & Group)[] {
  const steps = new Map<number, Day[]>();
  for (const d of days) {
    if (d.city === null || d.mountain === null || d.pm10 === null) continue;
    const from = Math.floor((d.mountain - d.city) / step) * step;
    steps.set(from, [...(steps.get(from) ?? []), d]);
  }
  return [...steps].map(([from, of]) => ({ from, ...dustOf(of) })).filter((s) => s.n >= fewest).sort((a, b) => a.from - b.from);
}

/** The day the page opens on: the one with the greatest difference among those with dust, in the newest winter that has one. */
export function example(winters: readonly WinterDays[]): { year: number; day: number } | null {
  for (const w of [...winters].reverse()) {
    let best: { day: number; v: number } | null = null;
    daysOf(w).forEach((d, day) => {
      if (!inverted(d) || d.pm10 === null) return;
      const v = d.mountain! - d.city!;
      if (!best || v > best.v) best = { day, v };
    });
    if (best) return { year: w.year, day: (best as { day: number }).day };
  }
  return null;
}
