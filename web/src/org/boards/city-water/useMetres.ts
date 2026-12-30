import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../../format';

/** Centimetres from the surface, negative below it, as metres down to the water: "4.05". */
export function useMetres() {
  const { i18n } = useTranslation();
  return useCallback((cm: number) => formatNumber(-cm / 100, i18n.language, 2), [i18n.language]);
}
