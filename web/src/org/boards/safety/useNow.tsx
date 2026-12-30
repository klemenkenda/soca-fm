// What goes on now, in a sentence or three: for the card of this dashboard and for the head of its page.
import { useTranslation } from 'react-i18next';

import { dateFormat } from '../../../format';
import { useOrg } from '../../context';
import { useCutsGap } from '../../useCutsGap';
import type { Now } from '../board';
import { inOne, useSafety, useWatched, watchedAs, type Watched } from './data';
import './words';

export function useNow(): Now {
  const { t, i18n } = useTranslation();
  const { slug, municipality } = useOrg();
  const gap = useCutsGap([municipality.entity_id]);
  const { data, isError } = useSafety(slug, 'own');
  const now = useWatched('now', [municipality.entity_id]);
  const coming = useWatched('coming', [municipality.entity_id]);
  if (isError || now.isError || coming.isError) return { state: 'failed' };
  if (!data || !now.items || !coming.items) return { state: 'loading' };
  if (!data.interventions && !data.accidents && !data.earthquakes && now.items.length + coming.items.length === 0) return { state: 'none' };
  const ahead = inOne(now.items, coming.items);
  const count = (kind: Watched) => ahead.now.filter((e) => watchedAs(e.type) === kind).length;
  const said = (['warnings', 'cuts', 'calls'] as const).flatMap((kind) => (count(kind) > 0 ? [t(`orgSafety.now.${kind}`, { count: count(kind) })] : []));
  // who may not see the interventions or the cuts is told of neither
  if (said.length === 0) said.push(t(data.interventions && data.since.power_cuts ? (gap.whole ? 'orgSafety.now.calmButCuts' : 'orgSafety.now.calm') : 'orgSafety.now.quiet'));
  if (gap.text) said.push(gap.text);
  if (ahead.coming.length > 0) said.push(t('orgSafety.now.coming', { count: ahead.coming.length }));
  const month = data.interventions?.months.at(-1);
  if (month) said.push(t('orgSafety.now.month', { month: dateFormat(i18n.language, { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(Date.parse(month.month)), n: month.n, usual: month.usual }));
  const credits = [...data.attribution, ...now.credits, ...coming.credits].filter((c, i, all) => all.findIndex((x) => x.source === c.source) === i);
  return { state: 'ok', tone: count('warnings') + count('cuts') > 0 ? 'warning' : 'ok', text: said.join(' '), credits };
}
