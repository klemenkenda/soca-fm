// How it is to park and to take a bicycle now, for the card of this dashboard and for the head of its page.
import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import type { Now } from '../board';
import { bikesOf, byFullness, isTight, sortOut, useCity } from './data';
import './words';

const NAMED = 4; // so many full car parks have their names in the sentence

export function useNow(): Now {
  const { t, i18n } = useTranslation();
  const { data, isError } = useCity(useOrg().slug, 'own');
  if (!data) return { state: isError ? 'failed' : 'loading' };
  const [parks, bikes] = [data.parks.filter((p) => p.own), data.bikes.filter((b) => b.own)];
  if (parks.length === 0 && bikes.length === 0) return { state: 'none' };
  const n = (v: number) => formatNumber(v, i18n.language, 0);
  const said: string[] = [];
  const counted = parks.filter((p) => p.free != null);
  if (counted.length > 0) said.push(t('cityTraffic.now.parks', { n: n(counted.reduce((a, p) => a + p.free!, 0)), all: counted.length }));
  const tight = byFullness(parks.filter(isTight));
  if (tight.length > 0) said.push(t('cityTraffic.now.tight', { names: tight.slice(0, NAMED).map((p) => placeName(p.name, t)).join(', ') + (tight.length > NAMED ? ` +${tight.length - NAMED}` : '') })); // prettier-ignore
  const { empty, full, known } = sortOut(bikes);
  if (known > 0) said.push(t('cityTraffic.now.bikes', { empty: empty.length, full: full.length, all: known }));
  const times = [...counted.map((p) => p.ts), ...bikes.flatMap((b) => (bikesOf(b) === null ? [] : [b.values.bikes_available!.ts]))];
  const at = times.sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1);
  if (said.length === 0) return { state: 'ok', tone: 'warning', text: t('cityTraffic.now.old'), credits: data.attribution };
  return { state: 'ok', tone: 'ok', text: said.join(' '), at, credits: data.attribution };
}
