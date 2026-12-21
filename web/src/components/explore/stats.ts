// What a series says as a whole, worked out in the browser from the values the API gives.

export interface Summary {
  n: number;
  missing: number;
  mean: number;
  sd: number;
  min: number;
  minAt: string;
  max: number;
  maxAt: string;
  q: { p5: number; p25: number; p50: number; p75: number; p95: number };
}

const at = (sorted: number[], p: number) => {
  if (sorted.length === 0) return NaN;
  const i = (sorted.length - 1) * p;
  const lo = Math.floor(i);
  const hi = Math.ceil(i);
  return sorted[lo]! + (sorted[hi]! - sorted[lo]!) * (i - lo);
};

export function summarise(ts: string[], values: (number | null)[]): Summary | null {
  const present: number[] = [];
  let min = Infinity;
  let max = -Infinity;
  let minAt = '';
  let maxAt = '';
  values.forEach((v, i) => {
    if (v == null || !Number.isFinite(v)) return;
    present.push(v);
    if (v < min) [min, minAt] = [v, ts[i]!];
    if (v > max) [max, maxAt] = [v, ts[i]!];
  });
  if (present.length === 0) return null;
  const mean = present.reduce((a, b) => a + b, 0) / present.length;
  const sd = Math.sqrt(present.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, present.length - 1));
  const sorted = [...present].sort((a, b) => a - b);
  return {
    n: present.length,
    missing: values.length - present.length,
    mean,
    sd,
    min,
    minAt,
    max,
    maxAt,
    q: {
      p5: at(sorted, 0.05),
      p25: at(sorted, 0.25),
      p50: at(sorted, 0.5),
      p75: at(sorted, 0.75),
      p95: at(sorted, 0.95),
    },
  };
}

export interface Bin {
  from: number;
  to: number;
  n: number;
}

/** Bins of a round width over the values between the 0.5th and the 99.5th percentile; the rest is
 * counted in the first and the last bin, so one stray value does not squeeze the others. */
export function histogram(values: (number | null)[], bins = 24): Bin[] {
  const v = values.filter((x): x is number => x != null && Number.isFinite(x)).sort((a, b) => a - b);
  if (v.length === 0) return [];
  const lo = at(v, 0.005);
  const hi = at(v, 0.995);
  if (hi <= lo) return [{ from: lo, to: lo, n: v.length }];
  const raw = (hi - lo) / bins;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const width = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((w) => w >= raw)!;
  const start = Math.floor(lo / width) * width;
  const count = Math.max(1, Math.ceil((hi - start) / width));
  const out: Bin[] = Array.from({ length: count }, (_, i) => ({
    from: start + i * width,
    to: start + (i + 1) * width,
    n: 0,
  }));
  for (const x of v) out[Math.min(count - 1, Math.max(0, Math.floor((x - start) / width)))]!.n++;
  return out;
}

export interface Profile {
  key: number;
  n: number;
  mean: number;
  p10: number;
  p90: number;
}

/** Values grouped by a part of their local time (the hour of the day, the month of the year). */
export function profile(ts: string[], values: (number | null)[], part: 'hour' | 'month', zone: string): Profile[] {
  const format = new Intl.DateTimeFormat(
    'en-GB',
    part === 'hour' ? { hour: 'numeric', hourCycle: 'h23', timeZone: zone } : { month: 'numeric', timeZone: zone },
  );
  const groups = new Map<number, number[]>();
  values.forEach((v, i) => {
    if (v == null || !Number.isFinite(v)) return;
    const key = Number(format.format(new Date(ts[i]!)));
    const g = groups.get(key) ?? [];
    g.push(v);
    groups.set(key, g);
  });
  return [...groups.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([key, g]) => {
      const sorted = g.sort((a, b) => a - b);
      return {
        key,
        n: g.length,
        mean: g.reduce((a, b) => a + b, 0) / g.length,
        p10: at(sorted, 0.1),
        p90: at(sorted, 0.9),
      };
    });
}

/** Of each year, the share of its days that have a value (from daily values). */
export function completeness(ts: string[], values: (number | null)[]): { year: number; share: number; days: number }[] {
  const days = new Map<number, Set<string>>();
  values.forEach((v, i) => {
    const year = Number(ts[i]!.slice(0, 4));
    const set = days.get(year) ?? new Set<string>();
    if (v != null) set.add(ts[i]!.slice(0, 10));
    days.set(year, set);
  });
  return [...days.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([year, set]) => {
      const length = (Date.UTC(year + 1, 0, 1) - Date.UTC(year, 0, 1)) / 86400_000;
      return { year, share: set.size / length, days: set.size };
    });
}
