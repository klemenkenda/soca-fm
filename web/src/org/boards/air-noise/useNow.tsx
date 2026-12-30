// How the air is now, in a sentence: for the card of this dashboard and for the head of its page.
import { useTranslation } from 'react-i18next';

import { formatNumber, formatUnit } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import type { Now } from '../board';
import { highOzone, mostNo2, useAirNoise, whoOf, worstOf, type GasPlace } from './data';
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
  const worst = worstOf(data);
  const no2 = mostNo2(data.gases);
  const ozone = highOzone(data.gases);
  const much = no2 !== null && no2.value > no2.limit;
  const gas = (of: { place: GasPlace; value: number; limit: number }) => ({ place: placeName(of.place.name, t), value: dustOf(of.value, lang), limit: dustOf(of.limit, lang) });
  // too much of a gas is always said; little of it only where no dust is measured
  const gases = [
    no2 && (much || own.length === 0) && t(much ? 'airNoise.now.no2Above' : 'airNoise.now.no2Below', gas(no2)),
    ozone && t(`airNoise.now.ozone.${ozone.over}`, gas(ozone)),
  ].filter(Boolean);
  const bad = much || ozone !== null;
  if (own.length === 0) {
    const loud = data.noise.find((p) => p.own && p.night.some((n) => n.value != null));
    const last = loud?.night.findLast((n) => n.value != null);
    const noise = loud && last?.value != null && t('airNoise.now.noise', { place: placeName(loud.name, t), value: levelOf(last.value, lang) });
    if (!noise && gases.length === 0) return { state: 'none' };
    return { state: 'ok', tone: bad ? 'warning' : 'ok', text: [...gases, noise].filter(Boolean).join(' '), at: (ozone ?? no2)?.place.ts, credits };
  }
  if (!worst) return { state: 'ok', tone: 'warning', text: [t('airNoise.now.few'), ...gases].join(' '), credits };
  const { place, quantity, value } = worst;
  const above = worst.share > 1;
  const said = {
    place: placeName(place.name, t),
    value: dustOf(value, lang),
    what: quantity === 'pm10' ? 'PM10' : lang === 'sl' ? 'PM2,5' : 'PM2.5',
    limit: dustOf(whoOf(data, quantity), lang),
  };
  const parts = [t(above ? 'airNoise.now.above' : 'airNoise.now.below', said), above && data.inversion_now && t('airNoise.now.trapped'), !place.official && t('airNoise.now.sensor'), ...gases];
  return { state: 'ok', tone: above || bad ? 'warning' : 'ok', text: parts.filter(Boolean).join(' '), at: place[quantity]?.ts, credits };
}
