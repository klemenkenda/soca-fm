// What a forecast flow or level means at a gauge: whether it goes above ARSO's high-water levels, in words.
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { api, unwrap } from '../api/client';
import type { ForecastSeriesItem } from '../api/queries';
import { formatNumber, formatUnit } from '../format';
import css from './org.module.css';

/** Nothing where ARSO has no such levels for what is forecast: it has them for the flow or for the level of a gauge. */
export function HighWater({ item: s }: { item: ForecastSeriesItem }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const rules = useQuery({
    queryKey: ['series-rules', s.series_id, lang],
    queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/rules', { params: { path: { series_id: s.series_id }, query: { lang: lang === 'sl' ? ('sl' as const) : ('en' as const) } } })),
    enabled: s.quantity === 'discharge' || s.quantity === 'water_level',
    staleTime: 3_600_000,
  });
  const levels = (rules.data?.items ?? [])
    .filter((r) => r.rule.startsWith('high_water_'))
    .map((r) => r.value)
    .sort((a, b) => a - b);
  if (levels.length === 0 || s.highest == null) return null;
  const n = Math.min(3, levels.filter((v) => s.highest! >= v).length);
  const value = `${formatNumber(levels[Math.max(0, n - 1)]!, lang)} ${formatUnit(s.unit)}`;
  return (
    <span className={css.high} data-level={n || undefined}>
      {t(n > 0 ? `org.forecasts.above${n}` : 'org.forecasts.below', { value })}
    </span>
  );
}
