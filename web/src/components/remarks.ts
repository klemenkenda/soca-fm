// Values that are a limit and no measurement (D-199): "<2" is stored as 2, ">100" as 100, each with a remark.
// Never written or drawn as if the number had been measured.
import type { TFunction } from 'i18next';

import type { Schemas } from '../api/client';
import { seriesLabel } from '../format';

export type Remark = NonNullable<Schemas['Latest']['remark']>;

/** The value in words. A remark that this page does not know yet is told as "not exact", never left out. */
export const told = (t: TFunction, value: string, remark: string | null | undefined): string =>
  remark ? t([`remark.${remark}`, 'remark.not_exact'], { value }) : value;

/** Samples of rivers: those that came by way of the EEA, and ARSO's own files. */
const RIVERS = ['river_quality', 'arso_river_quality'];

/** A series of single samples, taken now and then: its newest value is "the last sample", not how it is now.
 * Of drinking water these are the highest values of a day; its yearly counts are not samples. */
export const sampled = (series: { source: string; statistic: string }): boolean =>
  RIVERS.includes(series.source) || (series.source === 'drinking_water' && series.statistic === 'max');

/** A place with nothing but such samples: on a map it must not look like a station of now. */
export const samplesOnly = (groups: { source: string }[]): boolean =>
  groups.length > 0 && groups.every((g) => RIVERS.includes(g.source) || g.source === 'drinking_water');

/** The registry has the names of series in English only; those of the rivers say in which form a substance is given. */
export const riverName = (t: TFunction, series: { source: string; variable?: string | null }): string =>
  RIVERS.includes(series.source) ? t(`riverQuality.${series.variable}`, { defaultValue: '' }) : '';

/** Quantities whose name leaves open what a value is of (a fuel price: of which fuel): there a series is always told by
 * its own name, also where the quantity would do for others. As `SAYS_LITTLE` in registry/series_names.py. */
export const saysLittle = (quantity: string | null | undefined): boolean => quantity === 'fuel_price' || quantity === 'reporting_stations';

/** As in registry/series_names.py; what is not here comes after them. */
const FUELS = ['95', '98', '100', 'dizel', 'dizel-premium', 'hvo', 'KOEL', 'avtoplin-lpg', 'cng', 'lng'];
const MONTH_MS = 30 * 86_400_000;

/** The prices of one place in the order of the fuels, those no longer sold last; any other list as it is. */
export function byFuel<T extends { quantity?: string | null; variable?: string | null; last_ts?: string | null }>(list: T[]): T[] {
  if (!list.every((s) => s.quantity === 'fuel_price')) return list;
  const at = (s: T) => (s.last_ts ? Date.parse(s.last_ts) : 0);
  const newest = Math.max(...list.map(at));
  const rank = (s: T) => {
    const i = FUELS.indexOf((s.variable ?? '').replace('price_', ''));
    return (i < 0 ? FUELS.length : i) + (newest - at(s) > MONTH_MS ? 100 : 0);
  };
  return [...list].sort((a, b) => rank(a) - rank(b));
}

/** Where one value of each thing is told: of a fuel that comes as read last and as a price for each day only the first
 * in the list. What is no fuel price stays. */
export const oneOfEachFuel = <T extends { quantity?: string | null; variable?: string | null }>(list: T[]): T[] =>
  list.filter((s, i) => s.quantity !== 'fuel_price' || list.findIndex((o) => o.quantity === 'fuel_price' && o.variable === s.variable) === i);

/** What a page calls a series, in its own language. The registry's name is in English, for some series also in
 * Slovenian. Where it is not, the quantity leads on a Slovenian page and the English name is given beside it, since it
 * tells apart two series of one quantity. */
export function listed(
  t: TFunction,
  lang: string,
  series: { source: string; variable?: string | null; name?: string | null; name_sl?: string | null },
  quantity: string | null | undefined,
  code: string,
): { name: string; english?: string } {
  const own = seriesLabel(series, quantity ?? code);
  if (lang === 'en') return { name: riverName(t, series) || own };
  const known = riverName(t, series) || series.name_sl;
  if (known) return { name: known };
  const name = quantity;
  const english = series.name?.trim();
  return { name: name || own, ...(name && english && english !== name ? { english } : {}) };
}

type Columns = Pick<Schemas['SeriesData'], 'value' | 'remarks'>;

export interface Limits {
  /** beside the values: the limit where there is one, else null */
  value: (number | null)[];
  word: (string | undefined)[];
  count: Record<string, number>;
}

/** The measured values, with a hole at each limit, and the limits; undefined when all is measured. */
export function apart(answer: Columns): { measured: (number | null)[]; limits?: Limits } {
  const remarks = Object.entries(answer.remarks ?? {}) as [string, number[]][];
  const limits: Limits = { value: answer.value.map(() => null), word: answer.value.map(() => undefined), count: {} };
  const measured = [...answer.value];
  for (const [word, at] of remarks)
    for (const i of at) {
      const v = answer.value[i];
      if (v == null) continue; // hidden: outside the possible range
      limits.value[i] = v;
      limits.word[i] = word;
      limits.count[word] = (limits.count[word] ?? 0) + 1;
      measured[i] = null;
    }
  return Object.keys(limits.count).length ? { measured, limits } : { measured: answer.value };
}
