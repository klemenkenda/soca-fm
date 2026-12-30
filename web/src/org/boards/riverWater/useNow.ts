// How the water is now, in a sentence: for the card of this dashboard and for the head of its page.
import { useTranslation } from 'react-i18next';

import { formatNumber, formatUnit } from '../../../format';
import { useNow as useClock } from '../../../hooks';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import type { Now } from '../board';
import { isOld, isWhole, seriesOf, useProbe, type Quantity, type Values } from './data';
import './words';

/** As exact as the sensors are worth. */
export const DIGITS: Record<Quantity, number> = { water_temperature: 1, water_oxygen: 1, water_oxygen_saturation: 0, water_ph: 1, water_redox: 0 };
/** Decimals of a mean would promise more than a sensor that gives whole numbers knows. */
export const digitsOf = (quantity: Quantity, data: Values | undefined) => (data && isWhole(data) ? 0 : DIGITS[quantity]);
export const said = (value: number, unit: string | null | undefined, digits: number, lang: string) => `${formatNumber(value, lang, digits)} ${formatUnit(unit)}`.trim();

export function useNow(): Now {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useClock(60_000);
  const { places, found, entity } = useProbe(useOrg().municipality.entity_id, now);
  if (places.isError || entity.isError) return { state: 'failed' };
  if (!found) return { state: 'loading' };
  if (!found.probe) return { state: 'none' };
  if (!entity.data) return { state: 'loading' };
  const e = entity.data;
  const place = placeName(e.name, t);
  const fresh = (quantity: Quantity) => {
    const s = seriesOf(e, quantity);
    return s && !isOld(s.latest.ts, now) ? { ts: s.latest.ts, text: said(s.latest.value, s.unit, DIGITS[quantity], lang) } : null;
  };
  const [temperature, oxygen, saturation] = [fresh('water_temperature'), fresh('water_oxygen'), fresh('water_oxygen_saturation')];
  const credits = e.attribution;
  if (!oxygen) return { state: 'ok', tone: 'warning', text: t('riverWater.now.silent', { place }), at: found.probe.ts, credits };
  const parts = [
    temperature && t('riverWater.now.temperature', { value: temperature.text }),
    t('riverWater.now.oxygen', { value: oxygen.text }),
    saturation && t('riverWater.now.saturation', { value: saturation.text }),
  ].filter(Boolean);
  // whether that is good or bad is not ours to say: no colour of a state
  return { state: 'ok', text: `${place}: ${parts.join(', ')}.`, at: oxygen.ts, credits };
}
