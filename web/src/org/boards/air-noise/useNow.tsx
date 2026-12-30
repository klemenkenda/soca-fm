// How the air is now, in a sentence: for the card of this dashboard and for the head of its page.
import { useTranslation } from 'react-i18next';

import { formatNumber, formatUnit } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import type { Now } from '../board';
import { useAirNoise, whoOf, worstOf } from './data';
import './words';

export const dustOf = (value: number, lang: string) => `${formatNumber(value, lang, value < 10 ? 1 : 0)} ${formatUnit('ug/m3')}`;
export const levelOf = (value: number, lang: string) => `${formatNumber(value, lang, 0)} dB(A)`;

export function useNow(): Now {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { data, isError } = useAirNoise(useOrg().slug, 'own');
  if (!data) return { state: isError ? 'failed' : 'loading' };
  const credits = data.attribution;
  const own = data.places.filter((p) => p.own);
  const loud = data.noise.find((p) => p.own && p.night.some((n) => n.value != null));
  if (own.length === 0) {
    const last = loud?.night.findLast((n) => n.value != null);
    if (!loud || last?.value == null) return { state: 'none' };
    return { state: 'ok', tone: 'ok', text: t('airNoise.now.noise', { place: placeName(loud.name, t), value: levelOf(last.value, lang) }), credits };
  }
  const worst = worstOf(data);
  if (!worst) return { state: 'ok', tone: 'warning', text: t('airNoise.now.few'), credits };
  const { place, quantity, value } = worst;
  const above = worst.share > 1;
  const said = {
    place: placeName(place.name, t),
    value: dustOf(value, lang),
    what: quantity === 'pm10' ? 'PM10' : lang === 'sl' ? 'PM2,5' : 'PM2.5',
    limit: dustOf(whoOf(data, quantity), lang),
  };
  const parts = [t(above ? 'airNoise.now.above' : 'airNoise.now.below', said), above && data.inversion_now && t('airNoise.now.trapped'), !place.official && t('airNoise.now.sensor')];
  return { state: 'ok', tone: above ? 'warning' : 'ok', text: parts.filter(Boolean).join(' '), at: place[quantity]?.ts, credits };
}
