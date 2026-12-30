// How the traffic is now, in a sentence or three: for the card of this dashboard and for the head of its page.
import { useTranslation } from 'react-i18next';

import { formatNumber, formatTime } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import type { Now } from '../board';
import { busyOf, freeBikes, slowestOf, useTraffic } from './data';
import './words';

const HOUR = 3_600_000;
export const endOf = (ts: string) => new Date(Date.parse(ts) + HOUR).toISOString();

export function useNow(): Now {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { data, isError } = useTraffic(useOrg().slug, 'own');
  if (!data) return { state: isError ? 'failed' : 'loading' };
  const counters = data.counters.filter((c) => c.own);
  const bikes = freeBikes(data);
  if (counters.length === 0 && bikes === null) return { state: 'none' };
  const said: string[] = [];
  const slow = slowestOf(data);
  const seen = counters.flatMap((c) => c.directions.flatMap((d) => (d.now ? [d.now] : [])));
  if (slow) {
    const { counter, direction } = slow;
    const towards = direction.name && `, ${t('orgTraffic.towards', { name: direction.name })}`;
    said.push(t('orgTraffic.now.slow', { place: placeName(counter.name, t), direction: towards, speed: direction.now?.speed, usual: direction.now?.usual_speed }));
  } else if (seen.some((n) => n.speed != null)) said.push(t('orgTraffic.now.free'));
  else if (counters.length > 0 && seen.length === 0) said.push(t('orgTraffic.now.old'));
  const busy = busyOf(data);
  if (busy) {
    const how = busy.more >= 10 ? 'more' : busy.more <= -10 ? 'less' : 'same';
    said.push(t(`orgTraffic.now.${how}`, { from: formatTime(busy.ts, lang), to: formatTime(endOf(busy.ts), lang), share: Math.abs(busy.more) }));
  }
  if (bikes !== null) said.push(t('orgTraffic.now.bikes', { count: bikes, n: formatNumber(bikes, lang, 0) }));
  const at = seen.map((n) => n.ts).sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1);
  if (said.length === 0) said.push(t('orgTraffic.now.old'));
  return { state: 'ok', tone: slow || (counters.length > 0 && seen.length === 0) ? 'warning' : 'ok', text: said.join(' '), at, credits: data.attribution };
}
