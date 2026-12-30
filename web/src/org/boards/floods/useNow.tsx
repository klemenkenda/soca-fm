// How the rivers are now, in a sentence: for the card of this dashboard and for the head of its page.
import { useQueries, useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { api, unwrap, type Schemas } from '../../../api/client';
import { forecastSeriesQuery } from '../../../api/queries';
import { formatNumber, formatSoon, formatUnit } from '../../../format';
import { useNow as useClock } from '../../../hooks';
import { useOrg } from '../../context';
import { isOld, newestOf, reached, useTravel, type Gauge } from './data';
import './words';

export interface Now {
  state: 'loading' | 'none' | 'failed' | 'ok';
  text?: ReactNode;
  tone?: 'ok' | 'warning' | 'critical';
  at?: string;
  credits?: Schemas['Credit'][];
}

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
  const upper = new Set(pairs.map((p) => p.from_gauge.entity_id));
  // the gauges in the municipality, the lowest last
  const gauges = [...new Map(pairs.map((p) => [p.to_gauge.entity_id, p.to_gauge])).values()].sort((a, b) => Number(!upper.has(a.entity_id)) - Number(!upper.has(b.entity_id)));
  const flows = gauges.flatMap((gauge: Gauge) => {
    const flow = newestOf(gauge, 'discharge');
    return flow ? [{ gauge, flow }] : [];
  });
  const rules = useQueries({
    queries: flows.map(({ flow }) => ({
      queryKey: ['series-rules', flow.series_id, lang],
      queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/rules', { params: { path: { series_id: flow.series_id }, query: { lang: lang === 'sl' ? ('sl' as const) : ('en' as const) } } })),
      staleTime: 3_600_000,
    })),
  });
  const ahead = useQuery({ ...forecastSeriesQuery('rivers', [own]), enabled: flows.length > 0 });

  if (travel.isPending) return { state: 'loading' };
  if (travel.isError) return { state: 'failed' };
  if (pairs.length === 0) return { state: 'none' };
  const credits = travel.data.attribution;
  const fresh = flows.map((f, i) => ({ ...f, rules: rules[i]!.data?.items })).filter((f) => !isOld(f.flow.ts, now));
  if (fresh.length === 0) return { state: 'ok', tone: 'warning', text: t('floods.now.silent'), credits };
  if (fresh.some((f) => !f.rules)) return rules.some((r) => r.isError) ? { state: 'failed' } : { state: 'loading' };

  const lowest = fresh.at(-1)!;
  const say = (f: (typeof fresh)[number]) => ({ place: f.gauge.name, flow: flowOf(f.flow.value, lang) });
  const high = fresh.map((f) => ({ f, level: reached(f.flow.value, f.rules!) })).sort((a, b) => (b.level ?? 0) - (a.level ?? 0))[0]!;
  const known = fresh.every((f) => reached(f.flow.value, f.rules!) !== null);
  const level = high.level ?? 0;
  const first = level > 0 ? t(`floods.now.above${Math.min(level, 3)}`, say(high.f)) : t(known ? 'floods.now.below' : 'floods.now.unknown', say(lowest));

  const course = ahead.data?.items.find((s) => s.series_id === lowest.flow.series_id);
  const rises = course?.highest != null && course.highest_at && Date.parse(course.highest_at) > now && course.highest > RISE * lowest.flow.value && course.highest - lowest.flow.value >= 1;
  const reaches = rises ? reached(course.highest!, lowest.rules!) : null;
  const then = rises && t(reaches ? 'floods.now.risesAbove' : 'floods.now.rises', { place: lowest.gauge.name, flow: flowOf(course.highest!, lang), time: formatSoon(course.highest_at!, lang) });
  return {
    state: 'ok',
    tone: level >= 3 ? 'critical' : level > 0 || reaches ? 'warning' : 'ok',
    text: then ? `${first} ${then}` : first,
    at: lowest.flow.ts,
    credits,
  };
}
