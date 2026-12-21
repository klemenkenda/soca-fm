// R² as it is shown: below zero the forecast was worse than the mean, by how much says little.
import type { TFunction } from 'i18next';

import { formatNumber } from '../format';

export function r2Text(value: number | null | undefined, lang: string, t: TFunction): string {
  if (value == null) return '–';
  return value < 0 ? t('forecast.belowZero') : formatNumber(value, lang, 2);
}
