import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { locale } from '../../../format';

/** Centimetres from the surface, negative below it, as metres down to the water: always to the centimetre, "4.70". */
export function useMetres() {
  const { i18n } = useTranslation();
  return useMemo(() => {
    const metres = new Intl.NumberFormat(locale(i18n.language), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return (cm: number) => metres.format(-cm / 100);
  }, [i18n.language]);
}
