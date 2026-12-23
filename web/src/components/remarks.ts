// Values that are a limit and no measurement (D-199): "<2" is stored as 2, ">100" as 100, each with a remark.
// Never written or drawn as if the number had been measured.
import type { TFunction } from 'i18next';

import type { Schemas } from '../api/client';

export type Remark = NonNullable<Schemas['Latest']['remark']>;

/** The value in words. A remark that this page does not know yet is told as "not exact", never left out. */
export const told = (t: TFunction, value: string, remark: string | null | undefined): string =>
  remark ? t([`remark.${remark}`, 'remark.not_exact'], { value }) : value;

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
