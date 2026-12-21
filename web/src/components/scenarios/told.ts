// Numbers of a scenario as they may be told: residents to two digits, small counts as "fewer than".
import type { TFunction } from 'i18next';

import { formatNumber, formatUnit } from '../../format';

/** Residents are an estimate: two significant digits (docs/SCENARIOS.md §3). */
export function rounded(value: number, unit: string): number {
  if (unit !== 'persons' || Math.abs(value) < 100) return value;
  const step = 10 ** (Math.floor(Math.log10(Math.abs(value))) - 1);
  return Math.round(value / step) * step;
}

const LENGTHS = new Set(['km', 'km2', 'm2']);

/** The unit where it is not in the name already: "km", but not "buildings". */
export const unitOf = (unit: string) => (LENGTHS.has(unit) ? formatUnit(unit) : '');

export function told(
  total: { value?: number | null; below?: number | null } | undefined,
  unit: string,
  lang: string,
  t: TFunction,
): string {
  if (total?.value == null) return total?.below != null ? t('scenario.fewer', { n: total.below }) : t('state.noData');
  return formatNumber(rounded(total.value, unit), lang, LENGTHS.has(unit) ? 1 : 0);
}
