// Whether the groundwater is high or low for the time of the year, for the card of this dashboard and the head of its page.
import { useTranslation } from 'react-i18next';

import { useOrg } from '../../context';
import type { Now } from '../board';
import { classOf, useCityWater } from './data';
import './words';

export function useNow(): Now {
  const { t } = useTranslation();
  const { data, isError } = useCityWater(useOrg().slug, 'own');
  if (!data) return { state: isError ? 'failed' : 'loading' };
  const wells = data.wells.filter((w) => w.own);
  if (wells.length === 0) return { state: 'none' };
  const known = wells.map(classOf).filter((c) => c !== 'unknown');
  const n = (...of: string[]) => known.filter((c) => of.includes(c)).length;
  const text = known.length > 0 ? t('cityWater.now.usual', { low: n('lower', 'muchLower'), mid: n('usual'), high: n('higher', 'muchHigher'), all: known.length }) : t('cityWater.now.only', { n: wells.length });
  const at = wells.map((w) => w.ts).sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1); // prettier-ignore
  return { state: 'ok', tone: 'ok', text, at, credits: data.attribution };
}
