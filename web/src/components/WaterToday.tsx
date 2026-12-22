// The area of a lake that comes and goes, as it is now: calculated by us from the level of its gauge, so it is always
// shown with its range, its time and how it was got; without an area it says why (D-143).
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import { useWaterNow } from '../api/queries';
import { ageSeconds, formatAge, formatArea, formatDay, formatNumber, formatTime } from '../format';
import { useNow } from '../hooks';
import css from '../pages/page.module.css';

export function WaterToday({ data }: { data: Schemas['EntityDetail'] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  const has = data.attrs.water_today === true;
  const water = useWaterNow(data.entity_id, has).data;
  if (!has) return null;
  const size = (m2: number) => formatArea(Math.round(m2 / 1e5) * 1e5, lang);
  const month = new Date(now).getMonth() + 1;
  const level = water?.level_cm == null ? '' : formatNumber(water.level_cm, lang, 0);
  return (
    <>
      <dt>{t('entity.waterKind')}</dt>
      <dd>{t('entityMap.kind.intermittent')}</dd>
      {water && (
        <>
          <dt>{t('waterToday.now')}</dt>
          <dd>
            {water.area_m2 != null && water.low_m2 != null && water.high_m2 != null && water.ts ? (
              <>
                {t('waterToday.range', { area: size(water.area_m2), low: size(water.low_m2), high: size(water.high_m2) })}
                {', '}
                {formatTime(water.ts, lang)}. {t('waterToday.how')}
                <span className={css.sub}>
                  {t('waterToday.fitted', {
                    n: water.images.n,
                    first: formatDay(water.images.first, lang),
                    last: formatDay(water.images.last, lang),
                  })}
                </span>
                <span className={css.sub}>{t('waterToday.other')}</span>
                {month >= 5 && month <= 9 && <span className={css.sub}>{t('waterToday.summer')}</span>}
              </>
            ) : (
              t(`waterToday.why.${water.why_not ?? 'no_level'}`, {
                age: water.ts ? formatAge(ageSeconds(water.ts, now), lang) : '',
                level,
                top: water.top_cm,
              })
            )}
            <span className={css.sub}>{t('waterToday.gap', { top: water.top_cm })}</span>
          </dd>
          <dt>{t('waterToday.largest')}</dt>
          <dd>{t('waterToday.largestBy', { area: size(water.largest_m2) })}</dd>
        </>
      )}
    </>
  );
}
