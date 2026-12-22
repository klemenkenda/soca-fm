// The area of a lake that comes and goes, as it is now: calculated by us from the level of its gauge, so it is always
// shown with its range, its time and how it was got; without an area it says why (D-143).
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import type { Schemas } from '../api/client';
import { useWaterNow } from '../api/queries';
import { ageSeconds, formatAge, formatArea, formatDay, formatNumber, formatTime } from '../format';
import { useNow } from '../hooks';
import css from '../pages/page.module.css';

type Detail = Schemas['EntityDetail'];

/** Rounded to 0.1 km²: the range says that more digits would mean nothing. */
const size = (m2: number, lang: string) => formatArea(Math.round(m2 / 1e5) * 1e5, lang);

/** The area with its range and time, or why there is none. */
function useWords(data: Detail) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  const has = data.attrs.water_today === true;
  const water = useWaterNow(data.entity_id, has).data;
  if (!has || !water) return { has, water, known: false, text: '' };
  const known = water.area_m2 != null && water.low_m2 != null && water.high_m2 != null && water.ts != null;
  const text = known
    ? `${t('waterToday.range', { area: size(water.area_m2!, lang), low: size(water.low_m2!, lang), high: size(water.high_m2!, lang) })}, ${formatTime(water.ts!, lang)}. ${t('waterToday.how')}`
    : t(`waterToday.why.${water.why_not ?? 'no_level'}`, {
        age: water.ts ? formatAge(ageSeconds(water.ts, now), lang) : '',
        level: water.level_cm == null ? '' : formatNumber(water.level_cm, lang, 0),
        top: water.top_cm,
      });
  return { has, water, known, text };
}

/** On the map, beside the outline: what is drawn, and that it is calculated. */
export function WaterOnMap({ data }: { data: Detail }) {
  const { t } = useTranslation();
  const { water, known, text } = useWords(data);
  if (!water) return null;
  return (
    <section>
      <h3>{t('waterToday.now')}</h3>
      <p>{text}</p>
      <p>
        {water.outline
          ? t('waterToday.drawn')
          : known
            ? t('waterToday.notDrawn', { from: water.outline_from_cm })
            : t('waterToday.onlyLargest')}
      </p>
      <p className={css.sub}>{t('waterToday.credit')}</p>
    </section>
  );
}

export function WaterToday({ data }: { data: Detail }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { has, water, known, text } = useWords(data);
  if (!has) return null;
  const month = new Date(water?.ts ?? 0).getMonth() + 1;
  return (
    <>
      <dt>{t('entity.waterKind')}</dt>
      <dd>{t('entityMap.kind.intermittent')}</dd>
      {water && (
        <>
          <dt>{t('waterToday.now')}</dt>
          <dd>
            <p>
              {text} <Link to={`/objects?entity=${data.entity_id}`}>{t('waterToday.onMap')}</Link>
            </p>
            {known && <p className={css.sub}>{t('waterToday.other')}</p>}
            {known && month >= 5 && month <= 9 && <p className={css.sub}>{t('waterToday.summer')}</p>}
            <details>
              <summary>{t('waterToday.more')}</summary>
              {known && (
                <p className={css.sub}>
                  {t('waterToday.fitted', {
                    n: water.images.n,
                    first: formatDay(water.images.first, lang),
                    last: formatDay(water.images.last, lang),
                  })}
                </p>
              )}
              <p className={css.sub}>{t('waterToday.gap', { top: water.top_cm })}</p>
            </details>
          </dd>
          <dt>{t('waterToday.largest')}</dt>
          <dd>{t('waterToday.largestBy', { area: size(water.largest_m2, lang) })}</dd>
        </>
      )}
    </>
  );
}
