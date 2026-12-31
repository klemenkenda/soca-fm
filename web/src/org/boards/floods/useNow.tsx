// How the rivers are now, in a sentence: for the card of this dashboard and for the head of its page.
import { useQueries, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { api, unwrap } from '../../../api/client';
import { forecastSeriesQuery } from '../../../api/queries';
import { formatNumber, formatSoon, formatUnit } from '../../../format';
import { useNow as useClock } from '../../../hooks';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import type { Now } from '../board';
import { atEnd, fromFile, isNow, newestOf, ownOf, reached, shareOf, useTravel, type Gauge } from './data';
import './words';

/** A flow as one says it: whole from 20 m³/s on, one digit below. */
export const flowOf = (value: number, lang: string) => `${formatNumber(value, lang, value >= 20 ? 0 : 1)} ${formatUnit('m3/s')}`;

/** A forecast that stays below this many times the flow of now is no rise worth a sentence. */
const RISE = 1.5;

export function useNow(): Now {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useClock(60_000);
  const own = useOrg().municipality.entity_id;
  const travel = useTravel(own);
  const pairs = travel.data?.items ?? [];
  const gauges = ownOf(pairs, travel.data?.gauges ?? []);
  const flows = gauges.flatMap((gauge: Gauge) => {
    const flow = newestOf(gauge, 'discharge');
    return flow && !fromFile(flow) ? [{ gauge, flow }] : [];
  });
  const rules = useQueries({
    queries: flows.map(({ flow }) => ({
      queryKey: ['series-rules', flow.series_id, lang],
      queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/rules', { params: { path: { series_id: flow.series_id }, query: { lang: lang === 'sl' ? ('sl' as const) : ('en' as const) } } })),
      staleTime: 3_600_000,
    })),
  });
  const ahead = useQuery({ ...forecastSeriesQuery('rivers', lang, [own]), enabled: flows.length > 0 });

  if (travel.isPending) return { state: 'loading' };
  if (travel.isError) return { state: 'failed' };
  if (gauges.length === 0) return { state: 'none' };
  const credits = travel.data.attribution;
  const height = flows.length === 0 ? gauges.flatMap((g) => newestOf(g, 'water_level') ?? []).find((v) => isNow(v, now)) : undefined;
  if (height) return { state: 'ok', tone: 'ok', text: t('floods.now.levelOnly'), at: height.ts, credits };
  if (gauges.some((g) => g.newest.length > 0) && gauges.every((g) => g.newest.every(fromFile))) return { state: 'ok', tone: 'ok', text: t('floods.now.filesOnly'), credits };
  const fresh = flows.map((f, i) => ({ ...f, rules: rules[i]!.data?.items })).filter((f) => isNow(f.flow, now));
  if (fresh.length === 0) return { state: 'ok', tone: 'warning', text: t('floods.now.silent'), credits };
  if (fresh.some((f) => !f.rules)) return rules.some((r) => r.isError) ? { state: 'failed' } : { state: 'loading' };

  const say = (f: (typeof fresh)[number]) => ({ place: placeName(f.gauge.name, t), flow: flowOf(f.flow.value, lang) });
  // by how near each is to its first high-water level; one without levels has no place in that order
  const ranked = fresh.flatMap((f) => {
    const share = shareOf(f.flow.value, f.rules!);
    return share === null ? [] : [{ ...f, share, level: reached(f.flow.value, f.rules!) ?? 0 }];
  });
  ranked.sort((a, b) => b.level - a.level || b.share - a.share);
  const top = ranked[0];
  const named = top ?? fresh[0]!;
  const level = top?.level ?? 0;
  const also = ranked.slice(1).filter((f) => f.level > 0);
  const low = !top ? 'floods.now.noLevels' : ranked.length === fresh.length ? 'floods.now.below' : 'floods.now.unknown';
  const first = t(level > 0 ? `floods.now.above${Math.min(level, 3)}` : low, say(named));
  const others = also.length > 0 && t('floods.now.also', { places: new Intl.ListFormat(lang, { type: 'conjunction' }).format(also.map((f) => placeName(f.gauge.name, t))) });

  // of the rises that are expected the one that comes nearest to the levels, or beyond them
  const rising = fresh.flatMap((f) => {
    const course = ahead.data?.items.find((s) => s.series_id === f.flow.series_id);
    if (course?.highest == null || !course.highest_at || Date.parse(course.highest_at) <= now) return [];
    if (course.highest <= RISE * f.flow.value || course.highest - f.flow.value < 1) return [];
    return [{ f, highest: course.highest, at: course.highest_at, last: course.last_at, share: shareOf(course.highest, f.rules!) ?? 0 }];
  });
  const rise = rising.sort((a, b) => b.share - a.share)[0];
  const reaches = rise && reached(rise.highest, rise.f.rules!);
  const then = rise && t(reaches ? 'floods.now.risesAbove' : 'floods.now.rises', { place: placeName(rise.f.gauge.name, t), flow: flowOf(rise.highest, lang), time: formatSoon(rise.at, lang) });
  const ends = rise?.last && atEnd(rise.at, rise.last);
  return {
    state: 'ok',
    tone: level >= 3 ? 'critical' : level > 0 || reaches ? 'warning' : 'ok',
    text: [first, others, then, ends && t('floods.ends')].filter(Boolean).join(' '),
    at: named.flow.ts,
    credits,
  };
}
