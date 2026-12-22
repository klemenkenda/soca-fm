// The area of a lake that comes and goes, as it is now: calculated by us from the level of its gauge, so it is always
// shown with its range, its time and how it was got (D-143).
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import { ageSeconds, formatAge, formatArea, formatTime } from '../format';
import { useNow } from '../hooks';
import css from '../pages/page.module.css';

const FRESH = 6 * 3600; // seconds: an older level says nothing about now
const PARTS = ['area', 'area_low', 'area_high'] as const;

export function WaterToday({ data }: { data: Schemas['EntityDetail'] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  if (data.attrs.water_today !== true) return null;
  // the calculated series at the times of the gauge; those by the day have a period
  const [area, low, high] = PARTS.map(
    (part) => data.series.find((s) => s.variable === part && s.kind === 'derived' && !s.period_s)?.latest,
  );
  const size = (km2: number) => formatArea(Math.round(km2 * 10) * 1e5, lang);
  const largest = data.attrs.largest_seen_m2;
  const age = area ? ageSeconds(area.ts, now) : Infinity;
  const month = new Date(now).getMonth() + 1;
  return (
    <>
      <dt>{t('entity.waterKind')}</dt>
      <dd>{t('entityMap.kind.intermittent')}</dd>
      <dt>{t('waterToday.now')}</dt>
      <dd>
        {area?.value != null && low?.value != null && high?.value != null && age < FRESH ? (
          <>
            {t('waterToday.range', { area: size(area.value), low: size(low.value), high: size(high.value) })}
            {', '}
            {formatTime(area.ts, lang)}. {t('waterToday.how')}
            {month >= 5 && month <= 9 && <span className={css.sub}>{t('waterToday.summer')}</span>}
          </>
        ) : area && age >= FRESH ? (
          t('waterToday.old', { age: formatAge(age, lang) })
        ) : (
          t('waterToday.none')
        )}
        <span className={css.sub}>{t('waterToday.gap')}</span>
      </dd>
      {typeof largest === 'number' && (
        <>
          <dt>{t('waterToday.largest')}</dt>
          <dd>{t('waterToday.largestBy', { area: size(largest / 1e6) })}</dd>
        </>
      )}
    </>
  );
}
